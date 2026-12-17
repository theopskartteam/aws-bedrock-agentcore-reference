"""The agent loop. This is all an 'agent' is:

    1. send the conversation and the list of tools to the model
    2. if the model asks for a tool, run it and add the result to the conversation
    3. repeat until the model gives a final answer, or we hit the step limit

Every step is recorded in a trace so we can show it, log it and measure it.
"""
import json
import re
import time

from . import authz
from .telemetry import log


class AgentError(Exception):
    pass


def extract_json(text: str) -> dict:
    """Models sometimes wrap JSON in prose or code fences. Pull the first JSON object out."""
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise AgentError("model did not return JSON. It said: " + text[:200].replace("\n", " "))
    try:
        return json.loads(m.group(0))
    except ValueError as exc:
        raise AgentError(f"model returned invalid JSON: {exc}")


def run_agent(role, system_prompt, user_text, llm, tool_backend, tool_specs, trace_id="", max_steps=6):
    """Returns {"output": dict, "trace": [steps], "usage": {...}}."""
    messages = [{"role": "user", "content": [{"text": user_text}]}]
    trace, usage = [], {"inputTokens": 0, "outputTokens": 0, "modelCalls": 0, "toolCalls": 0, "toolDenied": 0}
    failing_steps = 0  # consecutive steps where every tool call failed
    asked_again = False
    last_error = ""  # the reason of the latest tool failure, shown when the agent gives up

    for step in range(1, max_steps + 1):
        t0 = time.time()
        resp = llm.converse(system_prompt, messages, tool_specs)
        ms = int((time.time() - t0) * 1000)
        msg = resp["output"]["message"]
        messages.append(msg)
        u = resp.get("usage", {})
        usage["inputTokens"] += u.get("inputTokens", 0)
        usage["outputTokens"] += u.get("outputTokens", 0)
        usage["modelCalls"] += 1
        uses = [b["toolUse"] for b in msg["content"] if "toolUse" in b]
        trace.append({"agent": role, "kind": "model", "step": step, "ms": ms,
                      "detail": "asks for tool: " + ", ".join(t["name"] for t in uses) if uses else "gives final answer"})
        log("model_call", trace_id=trace_id, agent=role, step=step, tools=[t["name"] for t in uses],
            input_tokens=u.get("inputTokens"), output_tokens=u.get("outputTokens"))

        if not uses:
            text = "".join(b.get("text", "") for b in msg["content"])
            try:
                return {"output": extract_json(text), "trace": trace, "usage": usage}
            except AgentError:
                if asked_again:
                    raise
                asked_again = True  # models sometimes answer in prose once: ask one time for the JSON only
                trace.append({"agent": role, "kind": "retry", "step": step, "ms": 0,
                              "detail": "answer was not JSON, asking again for the JSON object only"})
                messages.append({"role": "user", "content": [{"text": "Reply again with ONLY the JSON object "
                                                                      "described in your instructions. No other text."}]})
                continue

        results = []
        for use in uses:
            name, args = use["name"], use.get("input", {})
            decision = authz.decide(role, name)
            t1 = time.time()
            if not decision["allowed"]:
                usage["toolDenied"] += 1
                result, status = {"error": "denied by policy", "reason": decision["reason"]}, "error"
                trace.append({"agent": role, "kind": "denied", "step": step, "ms": 0, "tool": name,
                              "detail": f"{name} DENIED - {decision['reason']}"})
                log("tool_denied", trace_id=trace_id, agent=role, tool=name, reason=decision["reason"])
            else:
                usage["toolCalls"] += 1
                try:
                    result, status = tool_backend.call(name, args), "success"
                except Exception as exc:  # a tool failure is data for the model, not a crash
                    result, status = {"error": str(exc)}, "error"
                    last_error = str(exc)[:300]
                trace.append({"agent": role, "kind": "tool", "step": step, "tool": name,
                              "ms": int((time.time() - t1) * 1000),
                              "detail": f"{name}({json.dumps(args)[:80]})"})
                log("tool_call", trace_id=trace_id, agent=role, tool=name, status=status,
                    **({"error": last_error} if status == "error" else {}))
            results.append({"toolResult": {"toolUseId": use["toolUseId"], "content": [{"json": result}],
                                           "status": status}})
        messages.append({"role": "user", "content": results})
        # A lender must not guess. One failed step is given back to the model to retry; two in a row stop the agent.
        real_failures = [r for r in results if r["toolResult"]["status"] == "error"
                         and r["toolResult"]["content"][0]["json"].get("error") != "denied by policy"]
        failing_steps = failing_steps + 1 if real_failures and len(real_failures) == len(results) else 0
        if failing_steps >= 2:
            raise AgentError(f"{role}: tools keep failing, stopping instead of guessing. Last error: {last_error}")

    raise AgentError(f"{role}: step limit ({max_steps}) reached without a final answer")
