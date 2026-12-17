"""One entry point for every agent runtime. A runtime hosts exactly one role and refuses requests for any other."""
import os
import traceback

from ..core.telemetry import log, new_trace_id
from .runner import run_role

ROLES_WITH_COORDINATOR = ["coordinator", "intake", "document", "policy", "credit", "compliance", "decision"]


def dispatch(role, payload, trace_id=""):
    trace_id = trace_id or new_trace_id()
    if role == "coordinator":
        from ..core.agent_clients import get_agent_client
        from ..core.workflow import process_application
        return process_application(payload["application"], payload["customer"], payload["application_id"],
                                   get_agent_client(), trace_id, payload.get("faults"))
    return run_role(role, payload, trace_id)


def handle(request, hosted_role=None):
    """request = {"role": optional, "payload": {...}, "trace_id": optional}. Never raises.
    hosted_role is the one role this runtime serves (the agent's own main.py passes it)."""
    expected = hosted_role or os.environ.get("AGENT_ROLE")
    role = request.get("role") or expected or ""
    try:
        if expected and role != expected:
            return {"error": f"this runtime hosts '{expected}', not '{role}'"}
        if role not in ROLES_WITH_COORDINATOR:
            return {"error": f"unknown role '{role}'"}
        return dispatch(role, request.get("payload", {}), request.get("trace_id", ""))
    except Exception as exc:  # return an error the caller can show, and log the stack
        log("agent_error", role=role, error=str(exc), stack=traceback.format_exc()[-800:])
        return {"error": f"{type(exc).__name__}: {exc}"}
