import importlib.util
import json
import pathlib

spec = importlib.util.spec_from_file_location("incident", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "incident.py")
incident = importlib.util.module_from_spec(spec)
spec.loader.exec_module(incident)

CURRENT = {"agentRuntimeArtifact": {"codeConfiguration": {"entryPoint": ["main.py"], "runtime": "PYTHON_3_13",
                                                          "code": {"s3": {"bucket": "b", "prefix": "novabank.zip"}}}},
           "roleArn": "arn:role", "networkConfiguration": {"networkMode": "PUBLIC"}, "environmentVariables": {"AGENT_ROLE": "credit"}}


class Ctl:
    def __init__(self):
        self.updated = None

    def get_agent_runtime(self, agentRuntimeId):
        return json.loads(json.dumps(CURRENT))

    def update_agent_runtime(self, **kw):
        self.updated = kw


def test_agent_down_changes_only_the_entry_point():
    ctl = Ctl()
    incident.agent_down(ctl, {"credit": "arn:aws:bedrock-agentcore:us-east-1:1:runtime/novabank_credit-abc"}, "credit")
    assert ctl.updated["agentRuntimeId"] == "novabank_credit-abc"
    assert ctl.updated["agentRuntimeArtifact"]["codeConfiguration"]["entryPoint"] == ["does_not_exist.py"]
    assert ctl.updated["agentRuntimeArtifact"]["codeConfiguration"]["code"]["s3"]["bucket"] == "b"
    assert ctl.updated["environmentVariables"] == {"AGENT_ROLE": "credit"} and ctl.updated["roleArn"] == "arn:role"


def test_dry_run_changes_nothing():
    ctl = Ctl()
    incident.agent_down(ctl, {"credit": "arn:x/runtime/r1"}, "credit", dry_run=True)
    assert ctl.updated is None


def test_tools_and_model_incidents_call_the_right_apis():
    calls = []

    class Lam:
        def put_function_concurrency(self, **kw): calls.append(("lambda", kw))

    class Iam:
        def put_role_policy(self, **kw): calls.append(("iam", kw))

    incident.tools_down(Lam(), "novabank-tools")
    incident.model_denied(Iam(), "novabank-agent-role")
    assert calls[0] == ("lambda", {"FunctionName": "novabank-tools", "ReservedConcurrentExecutions": 0})
    pol = json.loads(calls[1][1]["PolicyDocument"])
    assert calls[1][1]["PolicyName"] == "break-model-access" and pol["Statement"][0]["Effect"] == "Deny"
