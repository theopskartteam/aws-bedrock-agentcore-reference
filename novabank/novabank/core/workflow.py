"""The loan workflow. Fixed steps, run by code, with an agent doing each step.

    intake (separate call)
       |
    documents  +  policy        <- run at the same time
       |
     credit                     <- needs verified income and the policy rules
       |
    compliance                  <- needs verified income
       |
    decision                    <- needs everything
       |
    guard (hard rules)  ->  human review queue

Why a fixed workflow and not an agent choosing the steps? The steps are known, so code is
cheaper, faster, easier to audit and cannot wander. Use an agent where the path is not known.
"""
import time
from concurrent.futures import ThreadPoolExecutor

from . import decision_rules as dr
from .telemetry import log

# What each agent must return. An answer without these is not usable, and a lender must stop, not guess.
REQUIRED = {"document": ["status"], "policy": ["min_score", "rate_table"],
            "credit": ["score", "monthly_payment", "dti_pct"], "compliance": ["flagged"],
            "decision": ["recommendation", "reasons"]}

ZERO_USAGE = {"modelCalls": 0, "toolCalls": 0, "toolDenied": 0, "inputTokens": 0, "outputTokens": 0}


class WorkflowError(Exception):
    """A step failed or returned something unusable. The application is handed to a human."""


def _add(total, usage):
    for k in total:
        total[k] += usage.get(k, 0)


def process_application(application, customer, application_id, agents, trace_id, faults=None):
    t_start = time.time()
    trace, usage, results, stages = [], dict(ZERO_USAGE), {}, []

    def call(role, payload):
        if faults:
            payload = {**payload, "faults": faults}  # simulated problems for the monitoring demos
        r = agents.invoke(role, payload, trace_id)
        trace.extend(r["trace"])
        _add(usage, r["usage"])
        missing = [k for k in REQUIRED[role] if k not in r["output"]]
        if missing:
            log("agent_incomplete", trace_id=trace_id, agent=role, missing=missing)
            raise WorkflowError(f"{role} agent returned an incomplete answer (missing {', '.join(missing)})")
        results[role] = r["output"]
        return r["output"]

    def clean_policy(raw, product):
        rules, filled, missing = dr.normalise_policy(raw, product)
        if missing:
            raise WorkflowError(f"policy agent answer is missing {', '.join(missing)} and there is no default for '{product}'")
        if filled:
            trace.append({"agent": "workflow", "kind": "guard", "step": 0, "ms": 0,
                          "detail": "policy answer had text or gaps; used the policy file values for: " + ", ".join(filled)})
            log("policy_defaulted", trace_id=trace_id, fields=filled)
        results["policy"] = rules
        return rules

    def stage(name, agent_names, fn):
        t0 = time.time()
        out = fn()
        stages.append({"stage": name, "agents": agent_names, "ms": int((time.time() - t0) * 1000)})
        return out

    cid = customer["id"]
    log("workflow_start", trace_id=trace_id, application_id=application_id, customer=cid)

    def docs_and_policy():
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(call, "document", {"customer_id": cid, "customer_name": customer.get("name")})
            f2 = pool.submit(call, "policy", {"product": application["product"]})
            return f1.result(), f2.result()

    document, rules = stage("documents + policy (parallel)", ["document", "policy"], docs_and_policy)
    rules = clean_policy(rules, application["product"])

    credit, compliance = {}, {}
    if document.get("status") == "OK":
        credit = stage("credit", ["credit"], lambda: call("credit", {
            "customer_id": cid, "amount": application["amount"], "term_months": application["term_months"],
            "verified_income": document["verified_income"], "rules": rules}))
        compliance = stage("compliance", ["compliance"], lambda: call("compliance", {
            "customer_id": cid, "stated_income": application["stated_income"],
            "verified_income": document["verified_income"]}))
    else:
        trace.append({"agent": "workflow", "kind": "skip", "step": 0, "ms": 0,
                      "detail": "documents have problems: credit and compliance skipped (saves cost)"})

    decision = stage("decision", ["decision"], lambda: call("decision", {
        "application_id": application_id, "customer_name": customer.get("name"), "application": application,
        "document": document, "policy": rules, "credit": credit, "compliance": compliance}))

    expected, _ = dr.recommend(application, document, rules, credit, compliance)
    final, overridden = dr.guard(decision["recommendation"], expected)
    if overridden:
        trace.append({"agent": "workflow", "kind": "guard", "step": 0, "ms": 0,
                      "detail": f"guard overrode agent: {decision['recommendation']} -> {final}"})
        log("guard_override", trace_id=trace_id, agent_said=decision["recommendation"], rules_say=final)
    reasons = decision["reasons"] if not overridden else dr.recommend(application, document, rules, credit, compliance)[1]

    log("workflow_end", trace_id=trace_id, application_id=application_id, recommendation=final)
    return {"trace_id": trace_id, "application_id": application_id, "recommendation": final, "reasons": reasons,
            "letter": decision.get("letter", ""), "guard_override": overridden, "results": results,
            "stages": stages, "trace": trace, "usage": usage,
            "elapsed_ms": int((time.time() - t_start) * 1000)}
