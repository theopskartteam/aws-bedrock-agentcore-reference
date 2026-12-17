"""Where tool calls actually run.

  LocalToolBackend   : calls the Python functions directly (development and tests)
  GatewayToolBackend : calls AgentCore Gateway over MCP (JSON-RPC over HTTPS, signed with SigV4)
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import tools_impl

# The Gateway rejects a request that does not say which MCP version it speaks ("Unsupported protocol version").
# Its page lists the versions it supports; change this value with NOVABANK_MCP_VERSION if that list changes.
MCP_VERSION = os.environ.get("NOVABANK_MCP_VERSION", "2025-11-25")


class LocalToolBackend:
    def call(self, name, args):
        fn = tools_impl.TOOL_FUNCTIONS.get(name)
        if fn is None:
            raise KeyError(f"unknown tool {name}")
        return fn(**args)


class GatewayToolBackend:
    """Calls AgentCore Gateway over MCP (JSON-RPC over HTTPS). Two ways to prove who is calling:

      token mode (NOVABANK_GATEWAY_SECRET_ID set): the Gateway uses Cognito. We read the app client's
          id, secret and token address from Secrets Manager, trade them for a short-lived token, and
          send it as a Bearer token. No secret ever sits in an environment variable.
      IAM mode (otherwise): the Gateway uses AWS_IAM. We sign each request with the Runtime's role.

    NOVABANK_GATEWAY_URL is the Gateway endpoint. NOVABANK_GATEWAY_TARGET is the target name, which
    Gateway puts in front of every tool name as 'target___tool'."""

    def __init__(self, url=None, target=None, secrets_client=None):
        self.url = url or os.environ["NOVABANK_GATEWAY_URL"]
        self.target = target or os.environ.get("NOVABANK_GATEWAY_TARGET", "novabank-tools")
        self.secret_id = os.environ.get("NOVABANK_GATEWAY_SECRET_ID")
        self._secrets_client = secrets_client
        self._token, self._token_expires, self._id = None, 0.0, 0

    def _bearer_token(self):
        if self._token and time.time() < self._token_expires - 30:
            return self._token
        client = self._secrets_client
        if client is None:
            import boto3
            from .config import region
            client = boto3.client("secretsmanager", region_name=region())
        cfg = json.loads(client.get_secret_value(SecretId=self.secret_id)["SecretString"])
        form = {"grant_type": "client_credentials", "client_id": cfg["client_id"], "client_secret": cfg["client_secret"]}
        if cfg.get("scope"):
            form["scope"] = cfg["scope"]
        req = urllib.request.Request(cfg["token_url"], data=urllib.parse.urlencode(form).encode(), method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:  # nosec - address comes from our own secret
            out = json.loads(r.read())
        self._token, self._token_expires = out["access_token"], time.time() + int(out.get("expires_in", 300))
        return self._token

    def _headers(self, data):
        base = {"Content-Type": "application/json", "Accept": "application/json", "MCP-Protocol-Version": MCP_VERSION}
        if self.secret_id:
            return {**base, "Authorization": "Bearer " + self._bearer_token()}
        import boto3
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest
        from .config import region
        req = AWSRequest(method="POST", url=self.url, data=data, headers=base)
        SigV4Auth(boto3.Session().get_credentials(), "bedrock-agentcore", region()).add_auth(req)
        return dict(req.headers.items())

    def _post(self, body: dict) -> dict:
        data = json.dumps(body).encode()
        http = urllib.request.Request(self.url, data=data, headers=self._headers(data), method="POST")
        try:
            with urllib.request.urlopen(http, timeout=30) as r:  # nosec - fixed https gateway URL
                return json.loads(r.read())
        except urllib.error.HTTPError as exc:  # keep the Gateway's own explanation, it says what is wrong
            raise RuntimeError(f"gateway HTTP {exc.code}: {exc.read()[:300].decode('utf-8', 'replace')}") from exc

    def call(self, name, args):
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": "tools/call",
                "params": {"name": f"{self.target}___{name}", "arguments": args}}
        resp = self._post(body)
        if "error" in resp:
            raise RuntimeError(resp["error"].get("message", "gateway error"))
        result = resp["result"]
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = {"text": text}
        if result.get("isError"):
            raise RuntimeError(parsed.get("error") or text)
        return parsed


def get_tool_backend():
    from .config import tool_mode
    return GatewayToolBackend() if tool_mode() == "gateway" else LocalToolBackend()
