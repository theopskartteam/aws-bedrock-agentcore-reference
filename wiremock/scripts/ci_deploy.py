#!/usr/bin/env python3
"""Ships a build to the stack you made by hand in the console. The GitHub pipeline runs this; you can run it too.

  python scripts/ci_deploy.py all          tools Lambda, 7 agents, web app, then the smoke test
  python scripts/ci_deploy.py tools        only the tools Lambda (novabank-tools)
  python scripts/ci_deploy.py agents       only the 7 AgentCore Runtimes   (--only intake,decision for some)
  python scripts/ci_deploy.py app          only the web app on the EC2 instance (through SSM, no SSH)
  python scripts/ci_deploy.py smoke        check the tools and send one real application through the agents
  add --dry-run to any of them to see what WOULD change, and change nothing

Settings (environment variables):
  CODE_BUCKET        S3 bucket that holds the zips                 (required)
  APP_INSTANCE_ID    EC2 instance id of novabank-app, i-0123...    (required for app and smoke)
  AWS_REGION         default us-east-1
  NAME_PREFIX        default novabank
  ZIPS_DIR           default build/zips (made by scripts/build.sh)
  APP_ZIP            default build/app/novabank-app.zip (made by scripts/pack.py app)
  SKIP_TOOLS_CHECK   set to 1 for a Terraform stack (it uses IAM sign-in, not the Cognito secret that check_tools.py reads)

It changes only what changed: a zip with the same content as the one already deployed is skipped.
It never deletes anything and never touches roles, environment variables or the Gateway.
"""
import argparse
import copy
import hashlib
import base64
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECIALISTS = ["intake", "document", "policy", "credit", "compliance", "decision"]
AGENTS = SPECIALISTS + ["coordinator"]
APP_KEY = "app/novabank-app.zip"
APP_DIR = "/home/ec2-user/novabank"
# What an UpdateAgentRuntime call replaces. The call is a full replacement, so we read the live
# settings first and send every one of them back unchanged, except the code location.
UPDATE_KEYS = ("roleArn", "networkConfiguration", "protocolConfiguration", "environmentVariables",
               "authorizerConfiguration", "requestHeaderConfiguration", "lifecycleConfiguration", "description")


class DeployError(Exception):
    pass


def sha256_hex(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_b64(path):
    return base64.b64encode(bytes.fromhex(sha256_hex(path))).decode()


def _code(e):
    return getattr(e, "response", {}).get("Error", {}).get("Code", "")


APP_SCRIPT = """set -euo pipefail
cloud-init status --wait > /dev/null 2>&1 || true   # a brand new instance may still be setting itself up
APP={app_dir}
NEW={sha}
if [ "$(cat $APP/RELEASE 2>/dev/null || true)" = "$NEW" ]; then echo "web app already on release $NEW"; exit 0; fi
aws s3api get-object --bucket {bucket} --key {key} --version-id {version} /tmp/novabank-app.zip > /dev/null
mkdir -p $APP
python3 -m zipfile -e /tmp/novabank-app.zip $APP
chmod +x $APP/scripts/*.sh
chown -R ec2-user: $APP
sudo -u ec2-user bash -c "cd $APP && ([ -d .venv ] || python3.12 -m venv .venv) && .venv/bin/pip install -q -r requirements-backend.txt"
if docker ps -a --format '{{{{.Names}}}}' 2>/dev/null | grep -qx wiremock; then docker restart wiremock > /dev/null; fi
systemctl restart novabank
for i in $(seq 1 30); do
  if curl -fsS localhost:8000/api/health; then echo; echo "$NEW" > $APP/RELEASE; chown ec2-user: $APP/RELEASE; echo "web app is healthy on release $NEW"; exit 0; fi
  sleep 2
done
journalctl -u novabank -n 40 --no-pager
echo "web app did not become healthy" >&2
exit 1
"""

SMOKE_SCRIPT = """set -euo pipefail
sudo -u ec2-user bash -c 'cd {app_dir} && set -a && . /etc/novabank.env && set +a && {tools_check}.venv/bin/python scripts/smoke_aws.py'
"""


class Deployer:
    def __init__(self, s3, lam, ctl, ssm, bucket, prefix="novabank", zips=None, app_zip=None,
                 instance_id="", dry_run=False, sleep=time.sleep, log=print, commit="", wait_attempts=120):
        self.s3, self.lam, self.ctl, self.ssm = s3, lam, ctl, ssm
        self.bucket, self.prefix, self.instance_id = bucket, prefix, instance_id
        self.zips = pathlib.Path(zips or ROOT / "build" / "zips")
        self.app_zip = pathlib.Path(app_zip or ROOT / "build" / "app" / "novabank-app.zip")
        self.dry_run, self.sleep, self.log, self.commit = dry_run, sleep, log, commit
        self.wait_attempts = wait_attempts
        self.report = []  # (what, result) rows for the run summary

    # ---------- helpers ----------
    def _say(self, what, result):
        self.report.append((what, result))
        self.log(f"{what:<28} {result}")

    def _zip(self, name):
        p = self.zips / f"novabank-{name}.zip"
        if not p.exists():
            raise DeployError(f"{p} is missing. Run ./scripts/build.sh first.")
        return p

    def upload(self, key, path):
        """Put the file in the bucket unless the same content is already there. Returns (version id, uploaded?)."""
        digest = sha256_hex(path)
        try:
            head = self.s3.head_object(Bucket=self.bucket, Key=key)
        except Exception as e:  # noqa: BLE001 - botocore ClientError, or a fake in tests
            if _code(e) not in ("404", "NoSuchKey", "NotFound"):
                raise
            head = None
        if head and head.get("Metadata", {}).get("sha256") == digest and head.get("VersionId"):
            return head["VersionId"], False
        if self.dry_run:
            return "(new version)", True
        with open(path, "rb") as f:
            resp = self.s3.put_object(Bucket=self.bucket, Key=key, Body=f, Metadata={"sha256": digest, "commit": self.commit})
        version = resp.get("VersionId")
        if not version:
            raise DeployError(f"Bucket {self.bucket} returned no version id. Turn on Bucket Versioning (guide 04, step 3) and run again.")
        return version, True

    # ---------- tools Lambda ----------
    def deploy_tools(self):
        name = f"{self.prefix}-tools"
        path = self._zip("tools")
        live = self.lam.get_function_configuration(FunctionName=name)
        if live.get("CodeSha256") == sha256_b64(path):
            self._say("tools Lambda", "unchanged, skipped")
            return
        if self.dry_run:
            self._say("tools Lambda", "WOULD update")
            return
        key = "novabank-tools.zip"
        version, _ = self.upload(key, path)
        self.lam.update_function_code(FunctionName=name, S3Bucket=self.bucket, S3Key=key, S3ObjectVersion=version, Publish=True)
        self.lam.get_waiter("function_updated_v2").wait(FunctionName=name, WaiterConfig={"Delay": 3, "MaxAttempts": 60})
        self._say("tools Lambda", "updated")

    # ---------- the seven agents ----------
    def runtime_ids(self):
        ids, token = {}, None
        while True:
            r = self.ctl.list_agent_runtimes(**({"nextToken": token} if token else {}))
            for rt in r.get("agentRuntimes", []):
                ids[rt["agentRuntimeName"]] = rt["agentRuntimeId"]
            token = r.get("nextToken")
            if not token:
                return ids

    def _update_args(self, live, artifact, rid):
        keys = list(UPDATE_KEYS)
        try:  # keep only what the installed SDK knows about, so an older boto3 does not fail on a newer field
            known = set(self.ctl.meta.service_model.operation_model("UpdateAgentRuntime").input_shape.members)
            keys = [k for k in keys if k in known]
        except AttributeError:
            pass
        args = {k: live[k] for k in keys if live.get(k) not in (None, {}, "")}
        args["agentRuntimeId"] = rid
        args["agentRuntimeArtifact"] = artifact
        return args

    def deploy_agents(self, only=None):
        ids = self.runtime_ids()
        want = [a for a in AGENTS if not only or a in only]
        pending = []
        for agent in want:
            rname = f"{self.prefix.replace('-', '_')}_{agent}"
            if rname not in ids:
                raise DeployError(f"No Runtime named {rname}. Open AgentCore, Agents and check the name (guide 04, step 9).")
            rid = ids[rname]
            key = f"novabank-{agent}.zip"
            version, _ = self.upload(key, self._zip(agent))
            live = self.ctl.get_agent_runtime(agentRuntimeId=rid)
            artifact = copy.deepcopy(live["agentRuntimeArtifact"])
            if "codeConfiguration" not in artifact:
                raise DeployError(f"{rname} is not a zip Runtime (it uses a container). This pipeline updates zip Runtimes only.")
            current = artifact["codeConfiguration"]["code"]["s3"]
            wanted = {"bucket": self.bucket, "prefix": key, "versionId": version}
            if live.get("status") == "READY" and {k: current.get(k) for k in wanted} == wanted:
                self._say(f"agent {agent}", "unchanged, skipped")
                continue
            if self.dry_run:
                self._say(f"agent {agent}", "WOULD update")
                continue
            artifact["codeConfiguration"]["code"]["s3"] = wanted
            self.ctl.update_agent_runtime(**self._update_args(live, artifact, rid))
            pending.append((agent, rid))
        for agent, rid in pending:  # they all update at the same time on the AWS side, so wait for them together
            self._wait_ready(agent, rid)
            self._say(f"agent {agent}", "updated, READY")

    def _wait_ready(self, agent, rid):
        for _ in range(self.wait_attempts):
            live = self.ctl.get_agent_runtime(agentRuntimeId=rid)
            if live["status"] == "READY":
                return
            if live["status"] in ("UPDATE_FAILED", "CREATE_FAILED"):
                raise DeployError(f"agent {agent}: {live['status']}: {live.get('failureReason', 'AWS gave no reason')}")
            self.sleep(5)
        raise DeployError(f"agent {agent} did not become READY in {self.wait_attempts * 5} seconds.")

    # ---------- the web app (through SSM, no SSH, no open port) ----------
    def _run_on_instance(self, script, comment):
        if not self.instance_id:
            raise DeployError("APP_INSTANCE_ID is not set. It is the instance id of novabank-app (EC2 console).")
        sent = None
        for _ in range(20):  # a brand new instance needs a few minutes before SSM can reach it
            try:
                sent = self.ssm.send_command(InstanceIds=[self.instance_id], DocumentName="AWS-RunShellScript", Comment=comment[:100],
                                             Parameters={"commands": [script], "executionTimeout": ["900"]})
                break
            except Exception as e:  # noqa: BLE001
                if _code(e) != "InvalidInstanceId":
                    raise
                self.log("The instance is not reachable through Systems Manager yet, waiting 15 seconds...")
                self.sleep(15)
        if sent is None:
            raise DeployError(f"{self.instance_id} never showed up in Systems Manager. Check the instance has role novabank-app-role "
                              "(with AmazonSSMManagedInstanceCore) and is running.")
        cid = sent["Command"]["CommandId"]
        for _ in range(self.wait_attempts):
            self.sleep(3)
            try:
                inv = self.ssm.get_command_invocation(CommandId=cid, InstanceId=self.instance_id)
            except Exception as e:  # noqa: BLE001 - the invocation can take a moment to appear
                if _code(e) != "InvocationDoesNotExist":
                    raise
                continue
            if inv["Status"] in ("Pending", "InProgress", "Delayed"):
                continue
            out = (inv.get("StandardOutputContent") or "").rstrip()
            err = (inv.get("StandardErrorContent") or "").rstrip()
            self.log(out[-3000:])
            if inv["Status"] != "Success":
                raise DeployError(f"The instance reported {inv['Status']}.\n{err[-1500:]}")
            return out
        raise DeployError("The instance did not answer in time. Is the SSM agent online? (Systems Manager, Fleet Manager)")

    def deploy_app(self):
        if not self.app_zip.exists():
            raise DeployError(f"{self.app_zip} is missing. Run: python3 scripts/pack.py app {self.app_zip}")
        digest = sha256_hex(self.app_zip)
        version, _ = self.upload(APP_KEY, self.app_zip)
        if self.dry_run:
            self._say("web app (EC2)", "WOULD run the release script if the instance is on a different release")
            return
        script = APP_SCRIPT.format(app_dir=APP_DIR, sha=digest[:16], bucket=self.bucket, key=APP_KEY, version=version)
        out = self._run_on_instance(script, f"novabank release {self.commit[:7]}")
        self._say("web app (EC2)", "already on this release" if "already on release" in out else "updated, healthy")

    def smoke(self, tools_check=True):
        if self.dry_run:
            self._say("smoke test", "WOULD run")
            return
        script = SMOKE_SCRIPT.format(app_dir=APP_DIR, tools_check=".venv/bin/python scripts/check_tools.py && " if tools_check else "")
        self._run_on_instance(script, "novabank smoke test")
        self._say("smoke test", "passed")


def _clients(region):
    import boto3  # imported here so the tests do not need it
    return (boto3.client("s3", region_name=region), boto3.client("lambda", region_name=region),
            boto3.client("bedrock-agentcore-control", region_name=region), boto3.client("ssm", region_name=region))


def _write_summary(rows, ok):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write("### NovaBank deploy: " + ("done" if ok else "FAILED") + "\n\n| Step | Result |\n|---|---|\n")
        for what, result in rows:
            f.write(f"| {what} | {result} |\n")


def main(argv=None, clients=None, env=None, sleep=time.sleep):
    env = os.environ if env is None else env
    p = argparse.ArgumentParser(description="Ship a build to the console-built NovaBank stack.")
    p.add_argument("step", choices=["all", "tools", "agents", "app", "smoke"])
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    p.add_argument("--only", default="", help="agents only: comma separated, for example intake,decision")
    a = p.parse_args(argv)
    bucket = env.get("CODE_BUCKET", "")
    if not bucket:
        print("ERROR: CODE_BUCKET is not set. It is the S3 bucket that holds your zips.", file=sys.stderr)
        return 1
    s3, lam, ctl, ssm = clients or _clients(env.get("AWS_REGION", "us-east-1"))
    d = Deployer(s3, lam, ctl, ssm, bucket, prefix=env.get("NAME_PREFIX", "novabank"),
                 zips=env.get("ZIPS_DIR") or None, app_zip=env.get("APP_ZIP") or None,
                 instance_id=env.get("APP_INSTANCE_ID", ""), dry_run=a.dry_run, sleep=sleep,
                 commit=env.get("GITHUB_SHA", ""))
    ok = False
    try:
        if a.step in ("all", "tools"):
            d.deploy_tools()
        if a.step in ("all", "agents"):
            d.deploy_agents([x for x in a.only.split(",") if x] or None)
        if a.step in ("all", "app"):
            d.deploy_app()
        if a.step in ("all", "smoke"):
            d.smoke(tools_check=env.get("SKIP_TOOLS_CHECK") != "1")
        ok = True
        return 0
    except DeployError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        _write_summary(d.report, ok)


if __name__ == "__main__":
    sys.exit(main())
