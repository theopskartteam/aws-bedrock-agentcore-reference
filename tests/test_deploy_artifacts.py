"""Guards the files the cloud deployment depends on, so they cannot drift from the code."""
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_gateway_tools_match_agent_tools():
    from novabank.core.tools_impl import TOOL_SPECS
    subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_tools_json.py")], check=True, capture_output=True)
    tools = json.loads((ROOT / "infra" / "tools.json").read_text())
    assert {t["name"] for t in tools} == set(TOOL_SPECS) - {"approve_loan"}
    for t in tools:
        assert all(p["type"] in {"string", "number", "integer", "boolean"} for p in t["properties"])


def _ctx(tool):
    return NS(client_context=NS(custom={"bedrockAgentCoreToolName": f"novabank-tools___{tool}"}))


def test_lambda_runs_tools_and_refuses_approve_loan():
    import lambda_handler
    out = lambda_handler.handler({"amount": 20000, "annual_rate_pct": 6.9, "term_months": 48}, _ctx("calculate_payment"))
    assert out["monthly_payment"] == 478.0
    try:
        lambda_handler.handler({"application_id": "A-1"}, _ctx("approve_loan"))
        assert False, "approve_loan must not be reachable"
    except ValueError:
        pass


AGENTS = ["coordinator", "intake", "document", "policy", "credit", "compliance", "decision"]


def _build():
    env = dict(os.environ, SKIP_DEPS="1")
    subprocess.run(["bash", str(ROOT / "scripts" / "build.sh")], check=True, capture_output=True, env=env)
    return ROOT / "build" / "zips"


def test_every_agent_has_its_own_zip_with_only_its_own_code():
    zips = _build()
    for role in AGENTS:
        names = set(zipfile.ZipFile(zips / f"novabank-{role}.zip").namelist())
        for needed in ["main.py", "novabank/agents/dispatch.py", "novabank/agents/serve.py", "novabank/core/agent_clients.py"]:
            assert needed in names, (role, needed)
        own = {n.split("/")[2] for n in names if n.startswith("novabank/agents/") and n.count("/") >= 3}
        assert own == {role}, (role, own)  # only its own agent folder
        assert not any(n.startswith(("tests/", "novabank/backend/", "data/")) for n in names)
        assert "lambda_handler.py" not in names


def test_tools_zip_has_the_lambda_and_the_data_but_no_agents():
    names = set(zipfile.ZipFile(_build() / "novabank-tools.zip").namelist())
    for needed in ["lambda_handler.py", "novabank/core/tools_impl.py", "data/policies/personal_loan_policy.md",
                   "data/customers/credit_profiles.json"]:
        assert needed in names, needed
    assert not any(n.startswith("novabank/agents/") for n in names)


def test_an_agent_zip_runs_on_its_own_without_the_other_agents(tmp_path):
    zips = _build()
    for role, other in [("policy", "credit"), ("coordinator", "credit")]:
        d = tmp_path / role
        zipfile.ZipFile(zips / f"novabank-{role}.zip").extractall(d)
        code = (
            f"import sys; sys.path.insert(0, {str(d)!r})\n"
            "from novabank.agents.dispatch import handle\n"
            f"print(handle({{'role': '{other}', 'payload': {{}}}}, '{role}'))\n"
            "import importlib\n"
            f"try:\n    importlib.import_module('novabank.agents.{other}.spec'); print('LEAK')\n"
            "except ModuleNotFoundError:\n    print('isolated')\n")
        out = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, capture_output=True, text=True,
                             env={"PATH": os.environ["PATH"]})
        assert "isolated" in out.stdout and "LEAK" not in out.stdout, out.stderr
        assert f"this runtime hosts '{role}', not '{other}'" in out.stdout


def test_policy_agent_answers_from_its_zip_alone(tmp_path):
    zips = _build()
    d = tmp_path / "policy"
    zipfile.ZipFile(zips / "novabank-policy.zip").extractall(d)
    code = (f"import sys; sys.path.insert(0, {str(d)!r})\n"
            "from novabank.agents.dispatch import handle\n"
            "r = handle({'role': 'policy', 'payload': {'product': 'vehicle'}}, 'policy')\n"
            "print('OK' if 'output' in r and r['output'].get('citations') else r)\n")
    env = {"PATH": os.environ["PATH"], "NOVABANK_DATA_DIR": str(ROOT / "data")}
    out = subprocess.run([sys.executable, "-I", "-c", code], cwd=d, capture_output=True, text=True, env=env)
    assert out.stdout.strip() == "OK", out.stdout + out.stderr


def test_each_agent_gets_only_the_permissions_it_uses():
    subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_agent_policies.py")], check=True, capture_output=True)

    def actions(role):
        doc = json.loads((ROOT / "ops" / "iam" / f"agent-{role}-policy.json").read_text())
        out = set()
        for s in doc["Statement"]:
            out |= set([s["Action"]] if isinstance(s["Action"], str) else s["Action"])
        return out, doc

    coord, doc = actions("coordinator")
    assert "bedrock-agentcore:InvokeAgentRuntime" in coord and "bedrock:InvokeModel" not in coord
    intake, _ = actions("intake")
    assert "bedrock:InvokeModel" in intake and "bedrock-agentcore:InvokeGateway" not in intake
    assert "bedrock-agentcore:InvokeAgentRuntime" not in intake
    credit, cdoc = actions("credit")
    assert "bedrock:ApplyGuardrail" not in credit and "secretsmanager:GetSecretValue" in credit
    assert "novabank-credit.zip" in json.dumps(cdoc) and "novabank-intake.zip" not in json.dumps(cdoc)
