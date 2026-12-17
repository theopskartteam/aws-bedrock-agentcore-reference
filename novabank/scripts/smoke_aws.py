"""Sends one real application to the deployed coordinator Runtime and prints what came back.
Reads the Runtime ARNs from NOVABANK_RUNTIME_ARNS (JSON), or from build/runtime_arns.json if that exists."""
import os
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from novabank.core.agent_clients import RuntimeAgentClient  # noqa: E402

arns_file = ROOT / "build" / "runtime_arns.json"
arns = json.loads(os.environ["NOVABANK_RUNTIME_ARNS"]) if os.environ.get("NOVABANK_RUNTIME_ARNS") else json.loads(arns_file.read_text())
client = RuntimeAgentClient(arns)
application = {"product": "vehicle", "amount": 20000, "term_months": 48, "stated_income": 6200,
               "vehicle_price": 26000, "customer_id": "C-1001"}
out = client.invoke("coordinator", {"application_id": "A-SMOKE", "customer": {"id": "C-1001", "name": "Maya Chen"},
                                    "application": application}, "smoke-test")
print("recommendation:", out["recommendation"])
print("reasons:", out["reasons"])
print("usage:", out["usage"])
print("denied tool calls:", [t["detail"] for t in out["trace"] if t["kind"] == "denied"])
