"""The deploy engine, with fake AWS clients. Nothing here touches AWS."""
import base64
import copy
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ci_deploy as cd  # noqa: E402

AGENTS = cd.AGENTS


class ClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self, versioned=True):
        self.objects, self.puts, self.versioned, self.n = {}, [], versioned, 0

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError("404")
        return self.objects[Key]

    def put_object(self, Bucket, Key, Body, Metadata):
        self.n += 1
        self.puts.append(Key)
        self.objects[Key] = {"Metadata": Metadata, "VersionId": f"v{self.n}"}
        return {"VersionId": f"v{self.n}"} if self.versioned else {}


class FakeLambda:
    def __init__(self, sha="old"):
        self.sha, self.updates = sha, []

    def get_function_configuration(self, FunctionName):
        return {"CodeSha256": self.sha}

    def update_function_code(self, **kw):
        self.updates.append(kw)

    def get_waiter(self, name):
        return NS(wait=lambda **kw: None)


class FakeCtl:
    def __init__(self, fail=None, missing=None):
        self.rt, self.updates, self.fail, self.polls = {}, [], fail, {}
        for a in AGENTS:
            if a == missing:
                continue
            self.rt[f"id-{a}"] = {
                "agentRuntimeName": f"novabank_{a}", "status": "READY", "roleArn": f"arn:role/{a}",
                "networkConfiguration": {"networkMode": "PUBLIC"},
                "environmentVariables": {"NOVABANK_MODEL_ID": "m", "KEEP": a},
                "agentRuntimeArtifact": {"codeConfiguration": {
                    "entryPoint": ["main.py"], "runtime": "PYTHON_3_13",
                    "code": {"s3": {"bucket": "b", "prefix": f"novabank-{a}.zip"}}}},
            }

    def list_agent_runtimes(self, **kw):
        return {"agentRuntimes": [{"agentRuntimeName": r["agentRuntimeName"], "agentRuntimeId": i} for i, r in self.rt.items()]}

    def get_agent_runtime(self, agentRuntimeId):
        r = self.rt[agentRuntimeId]
        if r["status"] == "UPDATING":
            self.polls[agentRuntimeId] = self.polls.get(agentRuntimeId, 0) + 1
            if self.polls[agentRuntimeId] >= 2:
                r["status"] = "UPDATE_FAILED" if self.fail == r["agentRuntimeName"] else "READY"
                r["failureReason"] = "boom"
        return copy.deepcopy(r)

    def update_agent_runtime(self, **kw):
        self.updates.append(kw)
        r = self.rt[kw["agentRuntimeId"]]
        r["agentRuntimeArtifact"] = kw["agentRuntimeArtifact"]
        r["status"] = "UPDATING"


class FakeSSM:
    def __init__(self, status="Success", out="web app is healthy"):
        self.sent, self.status, self.out, self.calls = [], status, out, 0

    def send_command(self, **kw):
        self.sent.append(kw)
        return {"Command": {"CommandId": "c1"}}

    def get_command_invocation(self, CommandId, InstanceId):
        self.calls += 1
        if self.calls == 1:
            raise ClientError("InvocationDoesNotExist")
        if self.calls == 2:
            return {"Status": "InProgress"}
        return {"Status": self.status, "StandardOutputContent": self.out, "StandardErrorContent": "bad thing"}


@pytest.fixture
def world(tmp_path):
    zips = tmp_path / "zips"
    zips.mkdir()
    for a in AGENTS + ["tools"]:
        (zips / f"novabank-{a}.zip").write_bytes(f"zip {a}".encode())
    app = tmp_path / "app" / "novabank-app.zip"
    app.parent.mkdir()
    app.write_bytes(b"app")
    env = {"CODE_BUCKET": "b", "APP_INSTANCE_ID": "i-1", "ZIPS_DIR": str(zips), "APP_ZIP": str(app), "GITHUB_SHA": "abcdef123"}
    return NS(s3=FakeS3(), lam=FakeLambda(), ctl=FakeCtl(), ssm=FakeSSM(), env=env, zips=zips)


def run(w, *argv, **kw):
    return cd.main(list(argv), clients=(w.s3, w.lam, w.ctl, w.ssm), env=w.env, sleep=lambda s: None, **kw)


def test_dry_run_changes_nothing(world, capsys):
    assert run(world, "all", "--dry-run") == 0
    assert not world.s3.puts and not world.lam.updates and not world.ctl.updates and not world.ssm.sent
    assert "WOULD update" in capsys.readouterr().out


def test_first_run_updates_everything_and_keeps_live_settings(world):
    assert run(world, "all") == 0
    assert len(world.lam.updates) == 1 and world.lam.updates[0]["FunctionName"] == "novabank-tools"
    assert len(world.ctl.updates) == 7
    for u in world.ctl.updates:
        a = u["agentRuntimeId"].removeprefix("id-")
        assert u["roleArn"] == f"arn:role/{a}"                              # role untouched
        assert u["environmentVariables"]["KEEP"] == a                       # env vars sent back unchanged
        code = u["agentRuntimeArtifact"]["codeConfiguration"]
        assert code["entryPoint"] == ["main.py"] and code["runtime"] == "PYTHON_3_13"
        assert code["code"]["s3"]["prefix"] == f"novabank-{a}.zip" and code["code"]["s3"]["versionId"].startswith("v")
    assert len(world.ssm.sent) == 2                                          # release script + smoke test
    assert all(r.get("status") == "READY" for r in world.ctl.rt.values())


def test_second_run_with_same_zips_does_nothing(world):
    world.lam.sha = base64.b64encode(hashlib.sha256(b"zip tools").digest()).decode()
    assert run(world, "tools") == 0 and not world.lam.updates          # same code is already live
    run(world, "agents")
    n_updates, n_puts = len(world.ctl.updates), len(world.s3.puts)
    assert run(world, "agents") == 0
    assert len(world.ctl.updates) == n_updates and len(world.s3.puts) == n_puts


def test_only_updates_the_agents_you_name(world):
    assert run(world, "agents", "--only", "decision,intake") == 0
    assert sorted(u["agentRuntimeId"] for u in world.ctl.updates) == ["id-decision", "id-intake"]


def test_a_failed_update_stops_with_the_reason(world, capsys):
    world.ctl = FakeCtl(fail="novabank_credit")
    assert run(world, "agents") == 1
    assert "credit: UPDATE_FAILED: boom" in capsys.readouterr().err


def test_missing_runtime_has_a_clear_message(world, capsys):
    world.ctl = FakeCtl(missing="policy")
    assert run(world, "agents") == 1
    assert "No Runtime named novabank_policy" in capsys.readouterr().err


def test_bucket_without_versioning_is_explained(world, capsys):
    world.s3 = FakeS3(versioned=False)
    assert run(world, "agents", "--only", "intake") == 1
    assert "Bucket Versioning" in capsys.readouterr().err


def test_app_release_goes_through_ssm_with_a_pinned_version(world):
    assert run(world, "app") == 0
    sent = world.ssm.sent[0]
    script = sent["Parameters"]["commands"][0]
    assert sent["InstanceIds"] == ["i-1"] and sent["DocumentName"] == "AWS-RunShellScript"
    assert "--bucket b --key app/novabank-app.zip --version-id v1" in script
    assert "systemctl restart novabank" in script and "/api/health" in script
    assert "{{" not in script.replace("{{.Names}}", "")                      # no leftover template braces


def test_app_failure_is_reported(world, capsys):
    world.ssm = FakeSSM(status="Failed")
    assert run(world, "app") == 1
    assert "Failed" in capsys.readouterr().err


def test_smoke_can_skip_the_cognito_check(world):
    world.env["SKIP_TOOLS_CHECK"] = "1"
    assert run(world, "smoke") == 0
    assert "check_tools" not in world.ssm.sent[0]["Parameters"]["commands"][0]
    world.env.pop("SKIP_TOOLS_CHECK")
    world.ssm = FakeSSM()
    assert run(world, "smoke") == 0
    assert "check_tools" in world.ssm.sent[0]["Parameters"]["commands"][0]


def test_missing_bucket_setting(world, capsys):
    world.env.pop("CODE_BUCKET")
    assert run(world, "all") == 1
    assert "CODE_BUCKET" in capsys.readouterr().err


def test_summary_file_is_written(world, tmp_path):
    summary = tmp_path / "summary.md"
    world.env["GITHUB_STEP_SUMMARY"] = str(summary)
    import os
    os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
    try:
        assert run(world, "agents", "--only", "intake") == 0
    finally:
        os.environ.pop("GITHUB_STEP_SUMMARY")
    assert "| agent intake | updated, READY |" in summary.read_text()


def test_a_new_instance_is_waited_for(world):
    class Late(FakeSSM):
        def send_command(self, **kw):
            if len(self.sent) == 0 and not getattr(self, "tried", False):
                self.tried = True
                raise ClientError("InvalidInstanceId")
            return super().send_command(**kw)
    world.ssm = Late()
    assert run(world, "smoke") == 0
    assert len(world.ssm.sent) == 1


def test_an_instance_that_never_registers_is_explained(world, capsys):
    class Never(FakeSSM):
        def send_command(self, **kw):
            raise ClientError("InvalidInstanceId")
    world.ssm = Never()
    assert run(world, "smoke") == 1
    assert "never showed up in Systems Manager" in capsys.readouterr().err
