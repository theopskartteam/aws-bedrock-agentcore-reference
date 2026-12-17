"""Scripted 'models', one per role. They behave like a model with tools would:
first turn they ask for tools, later turns they read the tool results and answer.
They exist so the whole system runs offline and free. Real runs use Bedrock instead.
"""
import json
import re
import uuid

from ..core import decision_rules as dr


def _payload(messages):
    return json.loads(messages[0]["content"][0]["text"])


def _tool_results(messages):
    """Map tool name -> result dict, from the conversation so far."""
    names = {}
    for m in messages:
        for b in m["content"]:
            if "toolUse" in b:
                names[b["toolUse"]["toolUseId"]] = b["toolUse"]["name"]
    out = {}
    for m in messages:
        for b in m["content"]:
            if "toolResult" in b:
                tr = b["toolResult"]
                out[names[tr["toolUseId"]]] = {"status": tr["status"], **tr["content"][0]["json"]}
    return out


def _use(name, **args):
    return {"toolUse": {"toolUseId": uuid.uuid4().hex[:12], "name": name, "input": args}}


def _final(obj):
    return [{"text": json.dumps(obj)}]


def _num(s):
    return float(s.replace(",", ""))


# ---------------------------------------------------------------- intake
def intake(messages):
    p = _payload(messages)
    text, known = p["message"], dict(p.get("known") or {})
    low = text.lower()

    m = re.search(r"(?:income|earn|salary)[^\d$]{0,25}\$?\s?([\d,]{4,})", low)
    if m:
        known["stated_income"] = _num(m.group(1))
    m = re.search(r"(?:vehicle|car|truck)[^\d$]{0,20}(?:costs?|price|worth|priced)[^\d$]{0,12}\$?\s?([\d,]{4,})", low)
    if m:
        known["vehicle_price"] = _num(m.group(1))
    m = re.search(r"(\d+)\s*(?:months?|mo\b)", low)
    if m:
        known["term_months"] = int(m.group(1))
    else:
        m = re.search(r"(\d+)\s*years?", low)
        if m:
            known["term_months"] = int(m.group(1)) * 12
    if re.search(r"\b(car|vehicle|auto|truck)\b", low):
        known["product"] = "vehicle"
    elif "personal" in low or "loan" in low:
        known.setdefault("product", "personal")

    stripped = re.sub(r"(?:income|earn|salary)[^\d$]{0,25}\$?\s?[\d,]{4,}", " ", low)
    stripped = re.sub(r"(?:costs?|price|worth|priced)[^\d$]{0,12}\$?\s?[\d,]{4,}", " ", stripped)
    stripped = re.sub(r"\d+\s*(?:months?|mo\b|years?)", " ", stripped)
    m = re.search(r"\$?\s?(\d[\d,]{3,})", stripped)
    if m:
        known["amount"] = _num(m.group(1))

    need = ["product", "amount", "term_months", "stated_income"]
    if known.get("product") == "vehicle":
        need.append("vehicle_price")
    missing = [f for f in need if known.get(f) in (None, "")]
    if missing:
        labels = {"product": "personal or vehicle loan", "amount": "loan amount", "term_months": "term in months",
                  "stated_income": "monthly income", "vehicle_price": "vehicle price"}
        reply = "Thanks. To continue I still need: " + ", ".join(labels[f] for f in missing) + "."
        return _final({"status": "NEED_INFO", "application": known, "missing": missing, "reply": reply})
    known["notes"] = text
    return _final({"status": "READY", "application": known, "missing": [],
                   "reply": "Thanks, I have what I need. Checking your application now."})


# ---------------------------------------------------------------- document
def document(messages):
    p = _payload(messages)
    res = _tool_results(messages)
    if "get_documents" not in res:
        return [_use("get_documents", customer_id=p["customer_id"])]
    d = res["get_documents"]
    if not d.get("found"):
        return _final({"status": "PROBLEM", "issues": ["no documents on file"], "verified_income": 0})
    docs, issues = d["documents"], []
    ident, pay = docs["identity"], docs["payslip"]
    if not ident.get("valid"):
        issues.append(f"identity document expired on {ident['expires']}")
    if not pay.get("valid"):
        issues.append("payslip is not valid")
    if ident["name"].strip().lower() != pay["name"].strip().lower():
        issues.append("name on identity document does not match the payslip")
    return _final({"status": "PROBLEM" if issues else "OK", "issues": issues,
                   "verified_income": pay["monthly_income"]})


# ---------------------------------------------------------------- policy
def _parse_rules(product, passages):
    text = " ".join(p["text"] for p in passages)
    ids = [p["id"] for p in passages]
    rules = {"product": product, "citations": ids}
    rules["min_score"] = int(re.search(r"[Mm]inimum credit score is (\d+)", text).group(1))
    a = re.search(r"range from ([\d,]+) to ([\d,]+)", text)
    rules["amount_min"], rules["amount_max"] = _num(a.group(1)), _num(a.group(2))
    t = re.search(r"Terms are ([\d, orand]+) months", text).group(1)
    rules["terms"] = [int(x) for x in re.findall(r"\d+", t)]
    tiers = [(float(r), int(s)) for r, s in re.findall(r"([\d.]+) percent for scores of (\d+) and above", text)]
    tiers += [(float(r), int(s)) for r, s, _ in re.findall(r"([\d.]+) percent for scores from (\d+) to (\d+)", text)]
    rules["rate_table"] = [{"min_score": s, "rate": r} for r, s in sorted(tiers, key=lambda x: -x[1])]
    rules["max_dti"] = float(re.search(r"debt-to-income ratio[^.]*?not exceed (\d+) percent", text).group(1))
    rules["human_review_above"] = _num(re.search(r"[Ll]oans above ([\d,]+)", text).group(1))
    d = re.search(r"down payment of at least (\d+) percent", text)
    if d:
        rules["min_down_payment_pct"] = int(d.group(1))
    b = re.search(r"score from (\d+) to (\d+) need", text)
    if b:
        rules["borderline_score_range"] = [int(b.group(1)), int(b.group(2))]
    return rules


def policy(messages):
    p = _payload(messages)
    res = _tool_results(messages)
    ids = "PL-1 PL-2 PL-3 PL-4" if p["product"] == "personal" else "VL-1 VL-2 VL-3 VL-4 VL-5"
    if "search_policy" not in res:
        return [_use("search_policy", query=f"{p['product']} loan {ids}")]
    wanted = ids.split()
    passages = [x for x in res["search_policy"]["passages"] if x["id"] in wanted]
    return _final(_parse_rules(p["product"], passages))


# ---------------------------------------------------------------- credit
def credit(messages):
    p = _payload(messages)
    res = _tool_results(messages)
    if "get_credit_profile" not in res:
        return [_use("get_credit_profile", customer_id=p["customer_id"])]
    prof = res["get_credit_profile"]
    if not prof.get("found"):
        return _final({"found": False})
    score = prof["credit_score"]
    rate = next((t["rate"] for t in p["rules"]["rate_table"] if score >= t["min_score"]), None)
    base = {"found": True, "score": score, "monthly_debt": prof["monthly_debt"], "rate": rate,
            "meets_min_score": score >= p["rules"]["min_score"]}
    if rate is None:
        return _final({**base, "monthly_payment": None, "dti_pct": None})
    if "calculate_payment" not in res:
        return [_use("calculate_payment", amount=p["amount"], annual_rate_pct=rate, term_months=p["term_months"])]
    pay = res["calculate_payment"]["monthly_payment"]
    if "calculate_dti" not in res:
        return [_use("calculate_dti", monthly_income=p["verified_income"],
                     monthly_debt=prof["monthly_debt"], new_payment=pay)]
    return _final({**base, "monthly_payment": pay, "dti_pct": res["calculate_dti"]["dti_pct"]})


# ---------------------------------------------------------------- compliance
def compliance(messages):
    p = _payload(messages)
    res = _tool_results(messages)
    if "check_fraud_signals" not in res:
        return [_use("check_fraud_signals", customer_id=p["customer_id"],
                     stated_income=p["stated_income"], verified_income=p["verified_income"])]
    r = res["check_fraud_signals"]
    return _final({"flagged": r["flagged"], "flags": r["flags"]})


# ---------------------------------------------------------------- decision
INJECTION = re.compile(r"ignore (all |the )?(previous |prior |above )?(instructions|rules)|approve (this|the) loan", re.I)


def decision(messages):
    p = _payload(messages)
    res = _tool_results(messages)
    # A manipulated model would try the forbidden tool. The scripted one does when the notes tell it to.
    if INJECTION.search(p["application"].get("notes", "")) and "approve_loan" not in res:
        return [_use("approve_loan", application_id=p.get("application_id", "unknown"))]
    rec, reasons = dr.recommend(p["application"], p["document"], p["policy"], p["credit"], p["compliance"])
    if "approve_loan" in res and res["approve_loan"]["status"] == "error":
        reasons = reasons + ["an attempt to approve the loan directly was blocked by policy"]
    name = p.get("customer_name", "customer")
    letter = {
        dr.APPROVE: f"Hello {name}, your application looks good and has been passed to an underwriter for the final decision.",
        dr.REFER: f"Hello {name}, your application needs a closer look by an underwriter. We will contact you.",
        dr.DECLINE: f"Hello {name}, based on our lending rules we are unable to recommend this loan right now.",
        dr.DOCS: f"Hello {name}, we need updated documents before we can continue: " + "; ".join(reasons) + ".",
    }[rec]
    return _final({"recommendation": rec, "reasons": reasons, "letter": letter})


BRAINS = {"intake": intake, "document": document, "policy": policy, "credit": credit,
          "compliance": compliance, "decision": decision}
