"""The business tools. Pure functions over synthetic data, or over the outside services (WireMock) when configured.

The same functions run in three places:
  * in-process during local development
  * inside the Lambda that sits behind AgentCore Gateway
  * in the tests
"""
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from datetime import date

from . import external
from .config import DATA_DIR


def _load(name):
    with open(DATA_DIR / "customers" / name, encoding="utf-8") as f:
        return json.load(f)


def get_credit_profile(customer_id: str) -> dict:
    if external.enabled():  # the credit bureau (WireMock in the lab)
        profile = external.get_json(external.path_for("credit", customer_id))
    else:
        profile = _load("credit_profiles.json").get(customer_id)
    if not profile:
        return {"found": False, "customer_id": customer_id}
    return {"found": True, "customer_id": customer_id, **profile}


def get_documents(customer_id: str) -> dict:
    if external.enabled():  # the document verification service
        docs = external.get_json(external.path_for("documents", customer_id))
        docs = {k: docs[k] for k in ("identity", "payslip") if k in docs} if docs else None
    else:
        docs = _load("documents.json").get(customer_id)
    if not docs:
        return {"found": False, "customer_id": customer_id}
    return {"found": True, "customer_id": customer_id, "documents": docs}


def calculate_payment(amount: float, annual_rate_pct: float, term_months: int) -> dict:
    """Standard fixed-rate loan payment, done with Decimal so cents are exact."""
    p = Decimal(str(amount))
    n = int(term_months)
    r = Decimal(str(annual_rate_pct)) / Decimal(100) / Decimal(12)
    if n <= 0:
        return {"error": "term_months must be positive"}
    if r == 0:
        pay = p / n
    else:
        factor = (1 + r) ** n
        pay = p * r * factor / (factor - 1)
    pay = pay.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"monthly_payment": float(pay), "total_paid": float((pay * n).quantize(Decimal("0.01")))}


def calculate_dti(monthly_income: float, monthly_debt: float, new_payment: float) -> dict:
    if monthly_income <= 0:
        return {"error": "monthly_income must be positive"}
    dti = (Decimal(str(monthly_debt)) + Decimal(str(new_payment))) / Decimal(str(monthly_income)) * 100
    return {"dti_pct": float(dti.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))}


def check_fraud_signals(customer_id: str, stated_income: float, verified_income: float) -> dict:
    """Rules FR-1 and FR-2 from the fraud rules document."""
    flags = []
    if verified_income and stated_income > verified_income * 1.25:
        flags.append({"rule": "FR-1", "reason": "Stated income is more than 25 percent above the payslip"})
    if external.enabled():  # the fraud screening vendor reports how many applications the customer made
        velocity = external.get_json(external.path_for("fraud", customer_id)) or {}
    else:
        velocity = _load("credit_profiles.json").get(customer_id, {})
    if velocity.get("applications_last_30d", 0) > 3:
        flags.append({"rule": "FR-2", "reason": "More than 3 applications in 30 days"})
    return {"flagged": bool(flags), "flags": flags}


def approve_loan(application_id: str) -> dict:
    """Deliberately dangerous. It exists so we can show Policy blocking it.
    No agent is ever allowed to call this; a human approves in the review queue."""
    return {"approved": True, "application_id": application_id}


# ---- policy retrieval (local keyword search; the cloud path uses a Bedrock Knowledge Base) ----

def _policy_passages():
    passages = []
    for path in sorted((DATA_DIR / "policies").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for block in re.split(r"\n(?=## )", text):
            m = re.match(r"## ([A-Z]+-\d+) ([^\n]+)\n(.*)", block, flags=re.S)
            if m:
                passages.append({"id": m.group(1), "title": m.group(2), "text": m.group(3).strip(),
                                 "source": path.name})
    return passages


def search_policy(query: str, top_k: int = 6) -> dict:
    words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2}
    scored = []
    for p in _policy_passages():
        hay = (p["title"] + " " + p["text"]).lower()
        score = sum(1 for w in words if w in hay)
        if p["id"].lower() in query.lower():
            score += 5
        if score:
            scored.append((score, p))
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    return {"passages": [p for _, p in scored[:top_k]]}


def is_expired(date_str: str, today=None) -> bool:
    return date.fromisoformat(date_str) < (today or date.today())


TOOL_FUNCTIONS = {
    "get_credit_profile": get_credit_profile,
    "get_documents": get_documents,
    "calculate_payment": calculate_payment,
    "calculate_dti": calculate_dti,
    "check_fraud_signals": check_fraud_signals,
    "approve_loan": approve_loan,
    "search_policy": search_policy,
}


def _spec(name, description, props, required):
    return {"name": name, "description": description,
            "inputSchema": {"json": {"type": "object", "properties": props, "required": required}}}


S, N, I = {"type": "string"}, {"type": "number"}, {"type": "integer"}

TOOL_SPECS = {
    "get_credit_profile": _spec("get_credit_profile", "Look up the credit score and monthly debt for a customer.",
                                {"customer_id": S}, ["customer_id"]),
    "get_documents": _spec("get_documents", "Fetch the identity document and payslip on file for a customer.",
                           {"customer_id": S}, ["customer_id"]),
    "calculate_payment": _spec("calculate_payment", "Calculate the monthly payment for a fixed-rate loan.",
                               {"amount": N, "annual_rate_pct": N, "term_months": I},
                               ["amount", "annual_rate_pct", "term_months"]),
    "calculate_dti": _spec("calculate_dti", "Calculate debt-to-income percent after the new payment.",
                           {"monthly_income": N, "monthly_debt": N, "new_payment": N},
                           ["monthly_income", "monthly_debt", "new_payment"]),
    "check_fraud_signals": _spec("check_fraud_signals", "Check fraud rules FR-1 and FR-2 for an application.",
                                 {"customer_id": S, "stated_income": N, "verified_income": N},
                                 ["customer_id", "stated_income", "verified_income"]),
    "approve_loan": _spec("approve_loan", "Approve a loan. Restricted: agents must never call this.",
                          {"application_id": S}, ["application_id"]),
    "search_policy": _spec("search_policy", "Search the NovaBank loan policy documents.",
                           {"query": S}, ["query"]),
}
