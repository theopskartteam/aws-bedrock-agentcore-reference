import io
import json

from novabank.core.tool_backends import GatewayToolBackend


class FakeSecrets:
    def get_secret_value(self, SecretId):
        return {"SecretString": json.dumps({"client_id": "cid", "client_secret": "sek",
                                            "token_url": "https://auth.example/oauth2/token", "scope": "novabank/invoke"})}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_token_mode_gets_a_token_once_and_sends_it_as_bearer(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=0):
        seen.append(req)
        if "oauth2/token" in req.full_url:
            return Resp(json.dumps({"access_token": "tok-1", "expires_in": 3600}).encode())
        text = json.dumps({"monthly_payment": 478.0})
        return Resp(json.dumps({"result": {"content": [{"text": text}]}}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setenv("NOVABANK_GATEWAY_SECRET_ID", "novabank/gateway")
    gw = GatewayToolBackend(url="https://gw.example/mcp", secrets_client=FakeSecrets())
    assert gw.call("calculate_payment", {"amount": 20000})["monthly_payment"] == 478.0
    gw.call("calculate_payment", {"amount": 1})
    token_calls = [r for r in seen if "oauth2/token" in r.full_url]
    tool_calls = [r for r in seen if "gw.example" in r.full_url]
    assert len(token_calls) == 1 and len(tool_calls) == 2  # token is reused
    assert tool_calls[0].get_header("Authorization") == "Bearer tok-1"
    assert b"novabank-tools___calculate_payment" in tool_calls[0].data
    assert b"client_secret=sek" in token_calls[0].data
    assert tool_calls[0].get_header("Mcp-protocol-version") == "2025-11-25"  # Gateway refuses a call without it


def test_gateway_error_becomes_an_exception(monkeypatch):
    monkeypatch.setenv("NOVABANK_GATEWAY_SECRET_ID", "x")
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=0: Resp(
        json.dumps({"access_token": "t", "result": {"isError": True, "content": [{"text": "boom"}]}}).encode()))
    gw = GatewayToolBackend(url="https://gw.example/mcp", secrets_client=FakeSecrets())
    try:
        gw.call("get_documents", {})
        assert False
    except RuntimeError as exc:
        assert "boom" in str(exc)


def test_gateway_http_error_keeps_the_gateways_explanation(monkeypatch):
    import urllib.error

    def refuse(req, timeout=0):
        if "oauth2/token" in req.full_url:
            return Resp(json.dumps({"access_token": "t", "expires_in": 3600}).encode())
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"message":"Unsupported protocol version"}'))

    monkeypatch.setenv("NOVABANK_GATEWAY_SECRET_ID", "x")
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    gw = GatewayToolBackend(url="https://gw.example/mcp", secrets_client=FakeSecrets())
    try:
        gw.call("get_documents", {})
        assert False
    except RuntimeError as exc:
        assert "HTTP 400" in str(exc) and "Unsupported protocol version" in str(exc)
