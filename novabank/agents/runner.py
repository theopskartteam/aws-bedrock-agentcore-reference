"""Run one agent role. This is what every AgentCore Runtime executes."""
import importlib
import json
import time

from ..core import authz, config
from ..core.agent import run_agent
from ..core.guardrail import get_guardrail
from ..core.llm import get_llm
from ..core.telemetry import log
from ..core.tool_backends import get_tool_backend
from ..core.tools_impl import TOOL_SPECS


def load_spec(role):
    """Each agent keeps its own instructions in novabank/agents/<role>/spec.py, and its zip carries only that folder."""
    try:
        return importlib.import_module(f"novabank.agents.{role}.spec").SPEC
    except ModuleNotFoundError:
        raise ValueError(f"unknown role {role}") from None


def tool_specs_for(role):
    names = list(authz.ROLE_TOOLS[role])
    if role == "decision":
        names.append("approve_loan")  # visible but forbidden: the Policy demo
    return [TOOL_SPECS[n]["inputSchema"] and TOOL_SPECS[n] for n in names]


class SlowTools:
    """Fault 'slow_tool': every tool call takes 6 seconds, like a struggling dependency."""
    def __init__(self, inner, seconds=6):
        self.inner, self.seconds = inner, seconds

    def call(self, name, args):
        time.sleep(self.seconds)
        return self.inner.call(name, args)


class BrokenTools:
    """Fault 'tool_errors': every tool call fails, like an outage in the tools service."""
    def call(self, name, args):
        raise RuntimeError("tools service unavailable (simulated fault)")


class ChattyLLM:
    """Fault 'chatty_agent': the model makes 4 pointless extra tool round trips before answering.
    The extra tokens are simulated, which is what a cost spike looks like on the bill."""
    def __init__(self, inner, extra=4):
        self.inner, self.left = inner, extra

    def converse(self, system, messages, tool_specs, **kw):
        if self.left > 0:
            self.left -= 1
            use = {"toolUseId": f"chatty-{self.left}", "name": "calculate_payment",
                   "input": {"amount": 1000, "annual_rate_pct": 5, "term_months": 12}}
            return {"output": {"message": {"role": "assistant", "content": [{"toolUse": use}]}},
                    "usage": {"inputTokens": 1500, "outputTokens": 120}, "stopReason": "tool_use"}
        return self.inner.converse(system, messages, tool_specs, **kw)


def apply_faults(role, faults, llm, tools):
    if "slow_tool" in faults and role == "credit":
        tools = SlowTools(tools)
    if "tool_errors" in faults and role in ("credit", "compliance"):
        tools = BrokenTools()
    if "chatty_agent" in faults and role == "decision":
        llm = ChattyLLM(llm)
    return llm, tools


def run_role(role, payload, trace_id="", llm=None, tool_backend=None):
    spec = load_spec(role)
    payload = dict(payload)
    faults = payload.pop("faults", []) or []  # simulated problems for the monitoring demos
    guard = get_guardrail()
    if role == "intake":
        checked = guard.check_input(payload["message"])
        if checked["blocked"]:
            log("guardrail_blocked", trace_id=trace_id, agent=role, reason=checked["reason"])
            return {"output": {"status": "BLOCKED", "application": payload.get("known", {}), "missing": [],
                               "reply": "Sorry, I can't process that message."},
                    "trace": [{"agent": role, "kind": "guardrail", "step": 0, "ms": 0,
                               "detail": f"input blocked: {checked['reason']}"}],
                    "usage": {"modelCalls": 0, "toolCalls": 0, "toolDenied": 0, "inputTokens": 0, "outputTokens": 0}}
        payload = {**payload, "message": checked["text"]}
        if not payload.get("known"):
            payload.pop("known", None)  # an empty "known" confuses the model into asking everything again
    llm, tools = apply_faults(role, faults, llm or get_llm(role), tool_backend or get_tool_backend())
    result = run_agent(role, spec["prompt"], json.dumps(payload), llm, tools, tool_specs_for(role), trace_id)
    if role == "decision":
        out = guard.check_output(result["output"].get("letter", ""))
        result["output"]["letter"] = out["text"]
    return result
