"""Calls the three tools the agents use through the Gateway. Prints PASS or FAIL for each (PASS = HTTP 200 and the expected answer: found:true, or flagged:false for the fraud check).
usage: python3 scripts/check_tools.py <GATEWAY_URL>"""
import json
import sys
import urllib.parse

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import check_gateway as g

CALLS = [("get_credit_profile", {"customer_id": "C-1001"}, '"found":true'),
         ("get_documents", {"customer_id": "C-1001"}, '"found":true'),
         ("check_fraud_signals", {"customer_id": "C-1001", "stated_income": 6200, "verified_income": 6200}, '"flagged":false')]


def main(url):
    cfg, err = g.read_secret()
    if cfg is None:
        print("FAIL", err)
        return 1
    form = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cfg["client_id"],
                                   "client_secret": cfg["client_secret"], "scope": cfg["scope"]}).encode()
    code, body = g.post(cfg["token_url"], form, {"Content-Type": "application/x-www-form-urlencoded"})
    if code != 200:
        print("FAIL token", code, g.short(body))
        return 1
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "MCP-Protocol-Version": g.MCP_VERSION, "Authorization": "Bearer " + json.loads(body)["access_token"]}
    fails = 0
    for i, (tool, args, expect) in enumerate(CALLS, 1):
        call = {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                "params": {"name": f"{g.TARGET}___{tool}", "arguments": args}}
        code, body = g.post(url, json.dumps(call).encode(), headers)
        flat = body.replace(chr(92), "").replace(" ", "")
        good = code == 200 and expect in flat and '"isError":true' not in flat
        fails += 0 if good else 1
        print(f"\n{'PASS' if good else 'FAIL'}  {tool}  HTTP {code}\n  {g.short(body, 300)}")
    print("\nAll 3 tools work." if not fails else f"\n{fails} of 3 tools failed. Open the troubleshooting table in guide 04.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
