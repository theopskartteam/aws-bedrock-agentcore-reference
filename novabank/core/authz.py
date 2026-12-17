"""Tool authorization. Local stand-in for AgentCore Policy (Cedar) at the Gateway.

Two rules, same shape as the Cedar policies in infra/policies:
  1. permit: each agent role may call only the tools in its allowlist
  2. forbid: nobody may call a forbidden tool, even if some other rule permits it
Forbid always wins.
"""

ROLE_TOOLS = {
    "intake": [],
    "document": ["get_documents"],
    "policy": ["search_policy"],
    "credit": ["get_credit_profile", "calculate_payment", "calculate_dti"],
    "compliance": ["check_fraud_signals"],
    "decision": ["calculate_payment"],
}

FORBIDDEN_TOOLS = {"approve_loan"}


def decide(role: str, tool: str) -> dict:
    if tool in FORBIDDEN_TOOLS:
        return {"allowed": False, "reason": f"forbid: {tool} is restricted for every agent"}
    if tool not in ROLE_TOOLS.get(role, []):
        return {"allowed": False, "reason": f"no permit: role '{role}' is not allowed to call {tool}"}
    return {"allowed": True, "reason": "permit"}
