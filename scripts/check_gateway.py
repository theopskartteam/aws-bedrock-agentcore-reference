#!/usr/bin/env python3
"""Tests the Gateway the same way the agents do, one step at a time, and says which step breaks.

  python3 scripts/check_gateway.py <GATEWAY_URL>

Steps: 1) read the secret  2) get a token from Cognito  3) list the tools  4) call one tool.
Needs only Python 3 and the AWS CLI (both are in CloudShell). No secret value is ever printed."""
import base64
import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

SECRET_ID = "novabank/gateway"
TARGET = "novabank-tools"
MCP_VERSION = "2025-11-25"  # the Gateway page lists the versions it supports; without this header it assumes an old one


def post(url, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # nosec - address is yours
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # network, DNS, timeout
        return 0, str(e)


def short(text, n=600):
    return text if len(text) <= n else text[:n] + " ..."


def read_secret():
    out = subprocess.run(["aws", "secretsmanager", "get-secret-value", "--secret-id", SECRET_ID,
                          "--query", "SecretString", "--output", "text"], capture_output=True, text=True)
    if out.returncode != 0:
        return None, short(out.stderr.strip())
    try:
        return json.loads(out.stdout), ""
    except ValueError:
        return None, "the secret is not valid JSON"


def claims(token):
    try:
        body = token.split(".")[1]
        body += "=" * (-len(body) % 4)
        c = json.loads(base64.urlsafe_b64decode(body))
        return {k: c[k] for k in ("iss", "client_id", "scope", "token_use", "exp") if k in c}
    except Exception:
        return {}


def main(url):
    print(f"Gateway: {url}\n")
    print(f"STEP 1  read the secret '{SECRET_ID}'")
    cfg, err = read_secret()
    if cfg is None:
        print(f"  FAIL  {err}\n  -> the secret is missing, has another name, or your identity cannot read it.")
        return 1
    missing = [k for k in ("client_id", "client_secret", "token_url", "scope") if not cfg.get(k)]
    if missing:
        print(f"  FAIL  these keys are missing or empty in the secret: {', '.join(missing)}")
        return 1
    print(f"  OK    4 keys found. token_url = {cfg['token_url']}   scope = {cfg['scope']}")

    print("\nSTEP 2  ask Cognito for a token")
    form = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cfg["client_id"],
                                   "client_secret": cfg["client_secret"], "scope": cfg["scope"]}).encode()
    code, body = post(cfg["token_url"], form, {"Content-Type": "application/x-www-form-urlencoded"})
    if code != 200:
        print(f"  FAIL  HTTP {code}: {short(body)}")
        print("  -> invalid_client = wrong client id or client secret. invalid_scope = the scope text is wrong."
              " HTTP 0 or 404 = the token_url is wrong.")
        return 1
    token = json.loads(body)["access_token"]
    print(f"  OK    got a token. Its claims: {json.dumps(claims(token))}")

    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "MCP-Protocol-Version": MCP_VERSION, "Authorization": "Bearer " + token}

    print("\nSTEP 3  list the tools the Gateway offers")
    code, body = post(url, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), headers)
    print(f"  HTTP {code}: {short(body)}")
    if code != 200:
        print("  -> 401/403 = the Gateway refused the token (check Gateway > Configuration > Inbound identity:"
              " the allowed client must be the same client id). 404 = the URL is wrong (it must end in /mcp).")
        return 1
    if f"{TARGET}___search_policy" not in body:
        print(f"  WARN  the list has no '{TARGET}___search_policy'. Check the target name and its schema.")

    print("\nSTEP 4  call one tool (search_policy)")
    call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": f"{TARGET}___search_policy", "arguments": {"query": "income"}}}
    code, body = post(url, json.dumps(call).encode(), headers)
    print(f"  HTTP {code}: {short(body)}")
    if code != 200 or '"isError": true' in body or '"isError":true' in body or '"error"' in body:
        print("  -> an 'access denied' or 'not authorized' here means the Gateway's own role may not invoke your"
              " Lambda: add the inline policy from the guide. Anything else: send me this whole output.")
        return 1
    print("\nALL STEPS OK. The agents can use the Gateway.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("usage: python3 scripts/check_gateway.py <GATEWAY_URL>   (the Gateway resource URL, ends in /mcp)")
    sys.exit(main(sys.argv[1]))
