"""The hard rules, in plain code. Used in two places:

  * the scripted 'decision' model, so the offline demo behaves sensibly
  * the workflow guard, which checks the REAL model's recommendation and overrides it
    if the model is ever more permissive than the rules allow.
Never trust a model's answer on money without a deterministic check.
"""

import re

APPROVE = "APPROVE_RECOMMENDED"
REFER = "REFER_TO_HUMAN"
DECLINE = "DECLINE_RECOMMENDED"
DOCS = "NEEDS_DOCUMENTS"


def recommend(app, document, rules, credit, compliance):
    """Returns (recommendation, reasons)."""
    if document.get("status") != "OK":
        return DOCS, list(document.get("issues") or ["documents could not be verified"])
    if not credit.get("found", True) or credit.get("score") is None:
        return REFER, ["customer record not found, a person must look at this"]

    reasons, decline = [], []
    amount, term = app["amount"], app["term_months"]

    if not credit.get("meets_min_score"):
        decline.append(f"credit score {credit.get('score')} is below the minimum {rules.get('min_score')}")
    if not (rules["amount_min"] <= amount <= rules["amount_max"]):
        decline.append(f"amount {amount:,.0f} is outside the allowed range "
                       f"{rules['amount_min']:,.0f} to {rules['amount_max']:,.0f}")
    if term not in rules["terms"]:
        decline.append(f"term {term} months is not offered (allowed: {rules['terms']})")
    price = app.get("vehicle_price")
    if rules.get("min_down_payment_pct") and price and amount > price * (1 - rules["min_down_payment_pct"] / 100):
        decline.append(f"down payment is below {rules['min_down_payment_pct']} percent of the vehicle price")
    if credit.get("dti_pct") is not None and credit["dti_pct"] > rules["max_dti"]:
        decline.append(f"debt-to-income {credit['dti_pct']} percent is above the {rules['max_dti']} percent limit")

    if compliance.get("flagged"):
        reasons += [f"fraud flag {f['rule']}: {f['reason']}" for f in compliance["flags"]]
        return REFER, reasons + decline
    if decline:
        return DECLINE, decline
    if amount > rules["human_review_above"]:
        return REFER, [f"amount above {rules['human_review_above']:,.0f} needs a human underwriter"]
    lo, hi = rules.get("borderline_score_range", (None, None))
    if lo is not None and lo <= credit["score"] <= hi:
        return REFER, [f"credit score {credit['score']} is in the {lo}-{hi} band that needs additional review"]
    return APPROVE, ["meets score, affordability and amount rules"]


def guard(agent_recommendation, expected):
    """Never let the model be more permissive than the rules. Referring to a human is always safe."""
    if agent_recommendation == expected or agent_recommendation == REFER:
        return agent_recommendation, False
    return expected, True


# ---- policy normalisation -------------------------------------------------------------------
# A real model copies the rules out of the policy text, and may answer "5,000", "6.9%", "24, 36 months" or "N/A".
# The rules below are numbers, so we turn the text into numbers, and for anything missing we use the same values
# as data/policies (a test keeps the two in step). We say so in the trace, so nothing is silent.
POLICY_DEFAULTS = {
    "personal": {"min_score": 640, "amount_min": 1000.0, "amount_max": 40000.0, "terms": [12, 24, 36, 48, 60],
                 "rate_table": [{"min_score": 720, "rate": 8.5}, {"min_score": 680, "rate": 11.0},
                                {"min_score": 640, "rate": 14.5}],
                 "max_dti": 40.0, "human_review_above": 25000.0, "borderline_score_range": [640, 679]},
    "vehicle": {"min_score": 620, "amount_min": 5000.0, "amount_max": 80000.0, "terms": [24, 36, 48, 60, 72],
                "rate_table": [{"min_score": 720, "rate": 6.9}, {"min_score": 660, "rate": 9.5},
                               {"min_score": 620, "rate": 12.9}],
                "max_dti": 43.0, "human_review_above": 50000.0, "min_down_payment_pct": 10},
}
_NUMBER_KEYS = ("min_score", "amount_min", "amount_max", "max_dti", "human_review_above")


def _number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"\d[\d,]*\.?\d*", v)
        if m:
            try:
                return float(m.group(0).replace(",", ""))
            except ValueError:
                return None
    return None


def _numbers(v):
    items = v if isinstance(v, list) else re.findall(r"\d+", v) if isinstance(v, str) else []
    out = [_number(x) for x in items]
    return [int(x) for x in out] if out and all(x is not None for x in out) else None


def normalise_policy(rules, product):
    """Returns (clean_rules, filled_from_defaults). clean_rules has real numbers for every field the checks use."""
    base = POLICY_DEFAULTS.get(product, {})
    out, filled = dict(rules or {}), []
    for k in _NUMBER_KEYS:
        n = _number(out.get(k))
        if n is None and k in base:
            n, _ = base[k], filled.append(k)
        out[k] = n
    terms = _numbers(out.get("terms"))
    if not terms and "terms" in base:
        terms, _ = base["terms"], filled.append("terms")
    out["terms"] = terms
    table = []
    for row in out.get("rate_table") or []:
        s, r = (_number(row.get("min_score")), _number(row.get("rate"))) if isinstance(row, dict) else (None, None)
        if s is None or r is None:
            table = []
            break
        table.append({"min_score": int(s), "rate": r})
    if not table and "rate_table" in base:
        table, _ = [dict(x) for x in base["rate_table"]], filled.append("rate_table")
    out["rate_table"] = sorted(table, key=lambda x: -x["min_score"])
    out["min_score"] = int(out["min_score"]) if out["min_score"] is not None else None
    for k in ("min_down_payment_pct",):
        n = _number(out.get(k))
        if n is None and k in base:
            n = base[k]
        if n is not None:
            out[k] = n
    rng = out.get("borderline_score_range")
    nums = _numbers(rng)
    if nums and len(nums) == 2:
        out["borderline_score_range"] = nums
    elif "borderline_score_range" in base:
        out["borderline_score_range"] = base["borderline_score_range"]
    else:
        out.pop("borderline_score_range", None)
    missing = [k for k in (*_NUMBER_KEYS, "terms", "rate_table") if not out.get(k) and out.get(k) != 0]
    return out, filled, missing
