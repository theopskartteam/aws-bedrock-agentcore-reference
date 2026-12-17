"""How one agent calls another. Same call, three transports:

  InProcessAgentClient : direct function call (tests, quick local runs)
  HttpAgentClient      : local servers, one per agent (shows the real network hops)
  RuntimeAgentClient   : AgentCore Runtime, signed with the caller's IAM identity
"""
import json
import os
import urllib.request
import uuid


class InProcessAgentClient:
    def invoke(self, role, payload, trace_id=""):
        from ..agents.dispatch import dispatch
        return dispatch(role, payload, trace_id)


class HttpAgentClient:
    def __init__(self, urls):
        self.urls = urls  # role -> base url, e.g. http://127.0.0.1:9101

    def invoke(self, role, payload, trace_id=""):
        body = json.dumps({"role": role, "payload": payload, "trace_id": trace_id}).encode()
        req = urllib.request.Request(self.urls[role].rstrip("/") + "/invocations", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec - local URLs from our own config
            out = json.loads(r.read())
        if "error" in out:
            raise RuntimeError(f"{role}: {out['error']}")
        return out


class RuntimeAgentClient:
    """Each role is its own AgentCore Runtime. Needs NOVABANK_RUNTIME_ARNS = {"role": "arn:..."}"""

    def __init__(self, arns, client=None):
        if client is None:
            import boto3
            from .config import region
            client = boto3.client("bedrock-agentcore", region_name=region())
        self.client, self.arns = client, arns

    def invoke(self, role, payload, trace_id=""):
        if role not in self.arns:
            raise RuntimeError(f"no runtime is set up for '{role}'. Check NOVABANK_RUNTIME_ARNS has a '{role}' entry")
        body = json.dumps({"role": role, "payload": payload, "trace_id": trace_id}).encode()
        # Runtime session ids must be at least 33 characters.
        r = self.client.invoke_agent_runtime(agentRuntimeArn=self.arns[role],
                                             runtimeSessionId=uuid.uuid4().hex + uuid.uuid4().hex[:12],
                                             contentType="application/json", accept="application/json",
                                             payload=body)
        out = json.loads(r["response"].read())
        if "error" in out:
            raise RuntimeError(f"{role}: {out['error']}")
        return out


def get_agent_client():
    if os.environ.get("NOVABANK_RUNTIME_ARNS"):
        return RuntimeAgentClient(json.loads(os.environ["NOVABANK_RUNTIME_ARNS"]))
    if os.environ.get("NOVABANK_AGENT_URLS"):
        return HttpAgentClient(json.loads(os.environ["NOVABANK_AGENT_URLS"]))
    return InProcessAgentClient()
