"""The cleanup script, run against a fake 'aws' command that keeps a pretend account.
Checks the three promises: only novabank things go, the order is safe, and --dry-run deletes nothing."""
import json
import os
import stat
import subprocess
import sys
import textwrap

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, sys, os
    STATE = os.environ["FAKE_STATE"]
    s = json.load(open(STATE))
    a = [x for x in sys.argv[1:] if x != "--output" and x != "json"]
    log = open(STATE + ".log", "a"); log.write(" ".join(a) + "\\n"); log.close()
    svc, op = a[0], a[1]
    def opt(name):
        return a[a.index(name) + 1] if name in a else None
    def gone(kind, key):
        s["gone"].append(f"{kind}:{key}"); json.dump(s, open(STATE, "w"))
    def live(kind, key):
        return f"{kind}:{key}" not in s["gone"]
    out = {}
    if (svc, op) == ("sts", "get-caller-identity"): out = {"Account": "111122223333"}
    elif op == "list-agent-runtimes": out = {"agentRuntimes": [r for r in s["runtimes"] if live("rt", r["agentRuntimeId"])]}
    elif op == "delete-agent-runtime":
        if not live("gw", "gw-1") or True: gone("rt", opt("--agent-runtime-id"))
    elif op == "list-gateways": out = {"items": [g for g in s["gateways"] if live("gw", g["gatewayId"])]}
    elif op == "list-gateway-targets": out = {"items": [] if live("rt", "rt-x") and "gwt:t-1" in s["gone"] else [{"targetId": "t-1"}]}
    elif op == "delete-gateway-target": gone("gwt", opt("--target-id"))
    elif op == "delete-gateway":
        if "gwt:t-1" not in s["gone"]: sys.stderr.write("targets still exist\\n"); sys.exit(1)
        gone("gw", opt("--gateway-identifier"))
    elif op == "list-memories": out = {"memories": s["memories"]}
    elif op == "delete-memory": gone("mem", opt("--memory-id"))
    elif op == "list-functions": out = {"Functions": s["functions"]}
    elif op == "delete-function": gone("fn", opt("--function-name"))
    elif op == "list-guardrails": out = {"guardrails": s["guardrails"]}
    elif op == "delete-guardrail": gone("gr", opt("--guardrail-identifier"))
    elif op == "get-secret-value": out = {"SecretString": json.dumps({"client_id": "CLIENT1"})}
    elif op == "list-user-pools": out = {"UserPools": s["pools"]}
    elif op == "list-user-pool-clients": out = {"UserPoolClients": [{"ClientId": "CLIENT1"}] if opt("--user-pool-id") == "pool-ours" else [{"ClientId": "OTHER"}]}
    elif op == "describe-user-pool": out = {"UserPool": {"Domain": "my-domain"}}
    elif op == "delete-user-pool-domain": pass
    elif op == "delete-user-pool": gone("pool", opt("--user-pool-id"))
    elif op == "delete-secret": gone("secret", opt("--secret-id"))
    elif op == "list-roles": out = {"Roles": s["roles"]}
    elif op in ("list-attached-role-policies",): out = {"AttachedPolicies": []}
    elif op == "list-role-policies": out = {"PolicyNames": ["agent-permissions"]}
    elif op == "delete-role-policy": pass
    elif op == "list-instance-profiles-for-role": out = {"InstanceProfiles": []}
    elif op == "delete-role": gone("role", opt("--role-name"))
    elif op == "list-object-versions": out = {"Versions": [v for v in s["objects"] if live("obj", v["Key"]) and v["Key"].startswith(opt("--prefix") or "")]}
    elif op == "delete-object": gone("obj", opt("--key"))
    elif op == "delete-bucket": gone("bucket", opt("--bucket"))
    elif op == "list-topics": out = {"Topics": s["topics"]}
    elif op == "delete-topic": gone("topic", opt("--topic-arn"))
    elif op == "describe-alarms": out = {"MetricAlarms": [{"AlarmName": "novabank-latency-high"}]}
    elif op == "delete-alarms": gone("alarm", opt("--alarm-names"))
    elif op == "list-dashboards": out = {"DashboardEntries": []}
    elif op == "get-parameters-by-path": out = {"Parameters": [{"Name": "/novabank/control/faults"}]}
    elif op == "delete-parameter": gone("param", opt("--name"))
    elif op == "describe-instances":
        st = "terminated" if "ec2:i-1" in s["gone"] else "running"
        out = {"Reservations": [{"Instances": [{"InstanceId": "i-1", "Tags": [{"Key": "Name", "Value": "novabank-app"}], "State": {"Name": st}}]}]} if "ec2:i-1" not in s["gone"] or "--instance-ids" in a else {"Reservations": []}
    elif op == "terminate-instances": gone("ec2", opt("--instance-ids"))
    elif op == "describe-security-groups": out = {"SecurityGroups": [{"GroupName": "novabank-tools-sg", "GroupId": "sg-1"}]}
    elif op == "delete-security-group": gone("sg", opt("--group-id"))
    print(json.dumps(out))
''')

STATE = {
    "gone": [],
    "runtimes": [{"agentRuntimeName": "novabank_intake", "agentRuntimeId": "rt-1"},
                 {"agentRuntimeName": "someone_elses_agent", "agentRuntimeId": "rt-keep"}],
    "gateways": [{"name": "novabank-gateway", "gatewayId": "gw-1"}, {"name": "other-gateway", "gatewayId": "gw-keep"}],
    "memories": [{"id": "novabank_chat-abc"}, {"id": "other_memory-zzz"}],
    "functions": [{"FunctionName": "novabank-tools"}, {"FunctionName": "my-other-function"}],
    "guardrails": [{"name": "novabank-guardrail", "id": "gr-1"}, {"name": "novabank-guardrail", "id": "gr-1"}, {"name": "team-guardrail", "id": "gr-keep"}],
    "pools": [{"Id": "pool-ours", "Name": "my-user-pool-t5"}, {"Id": "pool-keep", "Name": "customer-pool"}],
    "roles": [{"RoleName": "novabank-intake-role"}, {"RoleName": "OrganizationAccountAccessRole"}],
    "objects": [{"Key": "novabank-intake.zip", "VersionId": "v1v1v1v1v1"}, {"Key": "family-photos.zip", "VersionId": "v2v2v2v2v2"}],
    "topics": [{"TopicArn": "arn:aws:sns:us-east-1:1:novabank-ops"}, {"TopicArn": "arn:aws:sns:us-east-1:1:billing"}],
}


def run(tmp_path, *flags):
    fake = tmp_path / "fakeaws"
    fake.write_text(FAKE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state.json"
    state.write_text(json.dumps(STATE))
    env = {**os.environ, "NOVABANK_AWS_CLI": str(fake), "FAKE_STATE": str(state)}
    root = os.path.dirname(os.path.dirname(__file__))
    p = subprocess.run([sys.executable, os.path.join(root, "scripts", "cleanup.py"), "--bucket", "my-code-bucket", *flags],
                       capture_output=True, text=True, env=env, input="y\n" * 30)
    log = (tmp_path / "state.json.log").read_text().splitlines()
    return p, json.loads(state.read_text())["gone"], log


def test_deletes_only_novabank_things(tmp_path):
    p, gone, _ = run(tmp_path, "--yes")
    assert p.returncode == 0, p.stdout + p.stderr
    assert {"rt:rt-1", "gw:gw-1", "mem:novabank_chat-abc", "fn:novabank-tools", "gr:gr-1", "pool:pool-ours", "secret:novabank/gateway",
            "role:novabank-intake-role", "obj:novabank-intake.zip", "topic:arn:aws:sns:us-east-1:1:novabank-ops",
            "alarm:novabank-latency-high", "param:/novabank/control/faults", "ec2:i-1", "sg:sg-1"} <= set(gone)
    for kept in ("rt-keep", "gw-keep", "other_memory-zzz", "my-other-function", "gr-keep", "pool-keep",
                 "OrganizationAccountAccessRole", "family-photos.zip", "billing"):
        assert not any(kept in g for g in gone), kept


def test_order_is_runtimes_then_gateway_target_then_gateway_then_the_rest(tmp_path):
    _, _, log = run(tmp_path, "--yes")
    first = {}
    for i, line in enumerate(log):
        first.setdefault(" ".join(line.split()[:2]), i)
    assert first["bedrock-agentcore-control delete-agent-runtime"] < first["bedrock-agentcore-control delete-gateway-target"]
    assert first["bedrock-agentcore-control delete-gateway-target"] < first["bedrock-agentcore-control delete-gateway"]
    assert first["bedrock-agentcore-control delete-gateway"] < first["lambda delete-function"]
    assert first["cognito-idp delete-user-pool"] < first["secretsmanager delete-secret"]  # the secret is needed to find the pool
    assert first["lambda delete-function"] < first["ec2 delete-security-group"]


def test_dry_run_deletes_nothing(tmp_path):
    p, gone, log = run(tmp_path, "--dry-run")
    assert p.returncode == 0 and gone == []
    assert not any(" delete-" in l or l.startswith("ec2 terminate") for l in log)
    assert "novabank_intake" in p.stdout


def test_answering_no_keeps_everything(tmp_path):
    fake = tmp_path / "fakeaws"
    fake.write_text(FAKE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state.json"
    state.write_text(json.dumps(STATE))
    env = {**os.environ, "NOVABANK_AWS_CLI": str(fake), "FAKE_STATE": str(state)}
    root = os.path.dirname(os.path.dirname(__file__))
    p = subprocess.run([sys.executable, os.path.join(root, "scripts", "cleanup.py")], capture_output=True, text=True,
                       env=env, input="n\n" * 30)
    assert p.returncode == 0 and json.loads(state.read_text())["gone"] == [] and "skipped" in p.stdout
