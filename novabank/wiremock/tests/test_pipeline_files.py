"""Guards the pipeline and the GitHub access files, so they cannot drift or become unsafe."""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows"
PLACEHOLDERS = {"<ACCOUNT_ID>", "<REGION>", "<CODE_BUCKET>", "<INSTANCE_ID>", "<GITHUB_OWNER>", "<GITHUB_REPO>"}


def _wf(name):
    d = yaml.safe_load((WF / name).read_text())
    d["on"] = d.get("on", d.get(True))  # PyYAML reads the word "on" as True
    return d


def _all_text(path):
    return path.read_text(encoding="utf-8", errors="ignore")


def test_workflows_parse_and_point_at_real_scripts():
    for f in WF.glob("*.yml"):
        text = _all_text(f)
        assert yaml.safe_load(text)["jobs"]
        for script in re.findall(r"(scripts/[\w.]+)", text):
            assert (ROOT / script).exists(), f"{f.name} runs {script} which does not exist"


def test_no_stored_aws_keys_and_no_dangerous_triggers():
    for f in WF.glob("*.yml"):
        text = _all_text(f)
        assert "secrets." not in text, "use GitHub variables and the role, never stored AWS keys"
        assert "AWS_ACCESS_KEY_ID" not in text and "AWS_SECRET_ACCESS_KEY" not in text
        assert "pull_request_target" not in text


def test_actions_are_pinned_to_a_major_version():
    for f in WF.glob("*.yml"):
        for use in re.findall(r"uses:\s*([^\s#]+)", _all_text(f)):
            if use.startswith("./"):
                continue
            assert re.search(r"@v\d+$", use), f"{use} in {f.name} must be pinned, for example @v4"


def test_every_deploying_job_waits_for_approval_and_only_they_get_the_aws_token():
    jobs = _wf("pipeline.yml")["jobs"]
    for name in ("deploy-console", "terraform-apply"):
        assert jobs[name]["environment"] == "production"
        assert jobs[name]["permissions"]["id-token"] == "write"
        assert "pull_request" in jobs[name]["if"]  # never on a pull request
    assert "environment" not in jobs["terraform-plan"]  # plan only reads
    assert "permissions" not in jobs["ci"] and "id-token" not in json.dumps(_wf("ci.yml"))  # tests never see AWS


def test_the_pipeline_runs_ci_first_and_has_a_rollback_input():
    p = _wf("pipeline.yml")
    assert p["jobs"]["ci"]["uses"] == "./.github/workflows/ci.yml"
    for name in ("deploy-console", "terraform-plan"):
        assert "ci" in p["jobs"][name]["needs"]
    assert "ref" in p["on"]["workflow_dispatch"]["inputs"]


def test_trust_policy_allows_only_the_production_environment_of_one_repo():
    t = json.loads((ROOT / "ops/iam/trust-github.json").read_text())["Statement"][0]
    cond = t["Condition"]["StringEquals"]
    assert cond["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert cond["token.actions.githubusercontent.com:sub"] == "repo:<GITHUB_OWNER>/<GITHUB_REPO>:environment:production"
    assert t["Action"] == "sts:AssumeRoleWithWebIdentity"


def _statements(name):
    return json.loads((ROOT / "ops/iam" / name).read_text())["Statement"]


def test_deploy_policy_is_small_and_scoped():
    for s in _statements("github-deploy-policy.json"):
        assert "*" not in str(s["Action"]).replace("novabank_*", "")  # no wildcard actions
        if s["Resource"] == "*":
            assert s["Sid"] in {"FindTheRuntimes", "ReadTheScriptResult"}  # the two calls AWS cannot scope
    assert not {a for s in _statements("github-deploy-policy.json") for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])
                if a.startswith(("iam:Create", "iam:Put", "iam:Attach", "ec2:", "s3:Delete"))}


def test_terraform_policy_keeps_iam_inside_novabank_names():
    for s in _statements("github-terraform-policy.json"):
        acts = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
        if any(a.startswith("iam:") for a in acts) and s["Sid"] != "ServiceLinkedRolesAwsCreatesForYou":
            assert all("novabank" in r for r in ([s["Resource"]] if isinstance(s["Resource"], str) else s["Resource"]))
        assert "iam:*" not in acts and "*" not in acts
    attach = [s for s in _statements("github-terraform-policy.json") if s["Sid"] == "AttachOnlyThreeAwsManagedPolicies"][0]
    assert len(attach["Condition"]["ArnEquals"]["iam:PolicyARN"]) == 3  # cannot attach AdministratorAccess


def test_iam_files_use_only_known_placeholders():
    for f in (ROOT / "ops/iam").glob("*.json"):
        found = set(re.findall(r"<[A-Z_]+>", f.read_text()))
        assert found <= PLACEHOLDERS, f"{f.name} has an unknown placeholder {found - PLACEHOLDERS}"


def test_web_app_role_can_read_its_releases():
    sids = {s["Sid"]: s for s in _statements("app-ec2-policy.json")}
    assert sids["ReadWebAppReleases"]["Resource"] == "arn:aws:s3:::<CODE_BUCKET>/app/*"


def test_no_real_account_ids_or_keys_in_the_repo():
    skip = {".git", "build", "__pycache__", ".pytest_cache", ".venv", ".terraform"}
    for p in ROOT.rglob("*"):
        if not p.is_file() or set(p.relative_to(ROOT).parts) & skip or p.suffix in {".png", ".jpg", ".zip", ".db", ".woff2", ".ico"}:
            continue
        text = _all_text(p)
        assert not re.search(r"arn:aws:[a-z0-9-]+:[a-z0-9-]*:\d{12}:", text), f"{p} holds a real account ID"
        assert not re.search(r"\bAKIA[0-9A-Z]{16}\b", text), f"{p} holds an AWS access key"
        ids = set(re.findall(r"\bi-0[0-9a-f]{16}\b", text)) - {"i-0123456789abcdef0"}  # AWS's own documentation example
        assert not ids, f"{p} holds a real instance id"


def test_a_clean_ci_machine_installs_everything_the_tests_import():
    reqs = (ROOT / "requirements-dev.txt").read_text().lower().split()
    tests = "\n".join(p.read_text() for p in (ROOT / "tests").glob("*.py"))
    if "import yaml" in tests:
        assert "pyyaml" in reqs
    if "starlette.testclient" in tests:
        assert "httpx" in reqs  # TestClient needs it, and a fresh machine does not have it
    assert {"pytest", "starlette"} <= set(reqs)


def test_the_provider_lock_file_can_be_committed():
    for ignore in (ROOT / ".gitignore", ROOT / "infra" / ".gitignore"):
        assert ".terraform.lock.hcl" not in ignore.read_text(), "guide 12 tells students to commit the lock file"
