#!/usr/bin/env python3
"""Deletes what you built for NovaBank, group by group, in the right order. Run it in CloudShell.

  python3 scripts/cleanup.py --bucket <your-code-bucket>            asks before each group
  python3 scripts/cleanup.py --bucket <your-code-bucket> --dry-run   only lists what it would delete
  python3 scripts/cleanup.py --bucket <your-code-bucket> --yes       no questions (use when you are sure)

Safe by design: it touches only things whose names start with "novabank" (and the one Cognito user pool that
holds the app client named in your secret novabank/gateway, and the novabank-*.zip and app/novabank-*.zip files in your bucket).
It never deletes your bucket or anything else without asking. Needs only Python 3 and the AWS CLI (both are in CloudShell).
Order matters: runtimes, gateway target, gateway, then the rest, because AWS refuses to delete something still in use."""
import argparse
import json
import os
import subprocess
import sys
import time

AWS = os.environ.get("NOVABANK_AWS_CLI", "aws")
ARGS = None
DELETED, SKIPPED, FAILED = [], [], []


def aws(*cmd, quiet=False):
    """Runs one AWS CLI command and returns the parsed JSON (or None). Prints the reason when it fails."""
    out = subprocess.run([AWS, *cmd, "--output", "json"], capture_output=True, text=True)
    if out.returncode != 0:
        if not quiet:
            print("      ! " + (out.stderr.strip().splitlines() or ["failed"])[-1][:200])
        return None
    try:
        return json.loads(out.stdout) if out.stdout.strip() else {}
    except ValueError:
        return {}


def group(title, items, delete_one):
    """Shows what was found, asks once, then deletes each item. items = list of (label, argument)."""
    print(f"\n== {title}")
    if not items:
        print("   nothing found")
        return
    for label, _ in items:
        print("   - " + label)
    if ARGS.dry_run:
        SKIPPED.extend(label for label, _ in items)
        return
    if not ARGS.yes and input("   Delete these? [y/N] ").strip().lower() != "y":
        SKIPPED.extend(label for label, _ in items)
        print("   skipped")
        return
    for label, arg in items:
        ok = delete_one(arg)
        (DELETED if ok else FAILED).append(label)
        print(("   deleted " if ok else "   COULD NOT DELETE ") + label)


def ok(result):
    return result is not None


def wait_until(check, seconds=180, step=6):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(step)
    return False


# ---------------------------------------------------------------- the groups
def runtimes():
    r = aws("bedrock-agentcore-control", "list-agent-runtimes") or {}
    items = [(x["agentRuntimeName"], x["agentRuntimeId"]) for x in r.get("agentRuntimes", [])
             if x["agentRuntimeName"].startswith("novabank")]
    group("AgentCore runtimes (7 expected)", items,
          lambda i: ok(aws("bedrock-agentcore-control", "delete-agent-runtime", "--agent-runtime-id", i)))
    if items and not ARGS.dry_run:
        wait_until(lambda: not [x for x in (aws("bedrock-agentcore-control", "list-agent-runtimes", quiet=True) or {}).get("agentRuntimes", [])
                                if x["agentRuntimeName"].startswith("novabank")], 120)


def gateways():
    r = aws("bedrock-agentcore-control", "list-gateways") or {}
    gws = [g for g in r.get("items", []) if g["name"].startswith("novabank")]

    def delete_gateway(gid):
        targets = (aws("bedrock-agentcore-control", "list-gateway-targets", "--gateway-identifier", gid) or {}).get("items", [])
        for t in targets:
            aws("bedrock-agentcore-control", "delete-gateway-target", "--gateway-identifier", gid, "--target-id", t["targetId"])
        wait_until(lambda: not (aws("bedrock-agentcore-control", "list-gateway-targets", "--gateway-identifier", gid, quiet=True) or {}).get("items"), 120)
        return ok(aws("bedrock-agentcore-control", "delete-gateway", "--gateway-identifier", gid))
    group("AgentCore gateway and its targets", [(g["name"], g["gatewayId"]) for g in gws], delete_gateway)


def memories():
    r = aws("bedrock-agentcore-control", "list-memories") or {}
    items = [(m["id"], m["id"]) for m in r.get("memories", []) if m["id"].startswith("novabank")]
    group("AgentCore memory", items, lambda i: ok(aws("bedrock-agentcore-control", "delete-memory", "--memory-id", i)))


def lambdas():
    r = aws("lambda", "list-functions") or {}
    items = [(f["FunctionName"], f["FunctionName"]) for f in r.get("Functions", []) if f["FunctionName"].startswith("novabank")]
    group("Lambda functions", items, lambda n: ok(aws("lambda", "delete-function", "--function-name", n)))


def guardrails():
    r = aws("bedrock", "list-guardrails") or {}
    seen, items = set(), []
    for g in r.get("guardrails", []):
        if g["name"].startswith("novabank") and g["id"] not in seen:
            seen.add(g["id"])
            items.append((g["name"] + " (all versions)", g["id"]))
    group("Bedrock guardrail", items, lambda i: ok(aws("bedrock", "delete-guardrail", "--guardrail-identifier", i)))


def cognito_and_secret():
    """The quick-create pool has a generated name, so find it through the client id stored in our own secret."""
    s = aws("secretsmanager", "get-secret-value", "--secret-id", "novabank/gateway", quiet=True)
    pool_items = []
    if s:
        try:
            client_id = json.loads(s["SecretString"]).get("client_id")
        except (ValueError, KeyError):
            client_id = None
        pools = (aws("cognito-idp", "list-user-pools", "--max-results", "60") or {}).get("UserPools", [])
        for p in pools:
            clients = (aws("cognito-idp", "list-user-pool-clients", "--user-pool-id", p["Id"], "--max-results", "60", quiet=True) or {}).get("UserPoolClients", [])
            if client_id and any(c["ClientId"] == client_id for c in clients):
                pool_items.append((f"Cognito user pool {p['Name']} ({p['Id']}), the one your gateway secret points to", p["Id"]))

    def delete_pool(pid):
        d = (aws("cognito-idp", "describe-user-pool", "--user-pool-id", pid, quiet=True) or {}).get("UserPool", {})
        if d.get("Domain"):
            aws("cognito-idp", "delete-user-pool-domain", "--user-pool-id", pid, "--domain", d["Domain"], quiet=True)
        return ok(aws("cognito-idp", "delete-user-pool", "--user-pool-id", pid))
    group("Cognito user pool (the gateway's login)", pool_items, delete_pool)
    group("Secrets Manager secret", [("novabank/gateway", "novabank/gateway")] if s else [],
          lambda n: ok(aws("secretsmanager", "delete-secret", "--secret-id", n, "--force-delete-without-recovery")))


def roles():
    r = aws("iam", "list-roles") or {}
    items = [(x["RoleName"], x["RoleName"]) for x in r.get("Roles", []) if x["RoleName"].startswith("novabank")]

    def delete_role(name):
        for p in (aws("iam", "list-attached-role-policies", "--role-name", name, quiet=True) or {}).get("AttachedPolicies", []):
            aws("iam", "detach-role-policy", "--role-name", name, "--policy-arn", p["PolicyArn"])
        for p in (aws("iam", "list-role-policies", "--role-name", name, quiet=True) or {}).get("PolicyNames", []):
            aws("iam", "delete-role-policy", "--role-name", name, "--policy-name", p)
        for ip in (aws("iam", "list-instance-profiles-for-role", "--role-name", name, quiet=True) or {}).get("InstanceProfiles", []):
            aws("iam", "remove-role-from-instance-profile", "--instance-profile-name", ip["InstanceProfileName"], "--role-name", name)
            if ip["InstanceProfileName"].startswith("novabank"):
                aws("iam", "delete-instance-profile", "--instance-profile-name", ip["InstanceProfileName"])
        return ok(aws("iam", "delete-role", "--role-name", name))
    group("IAM roles starting with novabank", items, delete_role)
    print("   Note: the gateway's own service role (AmazonBedrockAgentCoreGatewayDefaultServiceRole...) has a different name.\n"
          "   Delete it in IAM, Roles, if you created it for this course.")


def s3_zips():
    if not ARGS.bucket:
        print("\n== S3 code zips\n   skipped: add --bucket <your-code-bucket> to clean these")
        return
    versions = []
    for prefix in ("novabank-", "app/novabank-"):  # the agent zips, and the web app releases the pipeline uploads
        r = aws("s3api", "list-object-versions", "--bucket", ARGS.bucket, "--prefix", prefix) or {}
        versions += [(f"{v['Key']} ({v['VersionId'][:8]})", (v["Key"], v["VersionId"]))
                     for v in r.get("Versions", []) + r.get("DeleteMarkers", []) if v["Key"].startswith(prefix) and v["Key"].endswith(".zip")]
    group(f"S3 files novabank-*.zip in {ARGS.bucket} (every version)", versions,
          lambda kv: ok(aws("s3api", "delete-object", "--bucket", ARGS.bucket, "--key", kv[0], "--version-id", kv[1])))
    left = (aws("s3api", "list-object-versions", "--bucket", ARGS.bucket, "--max-items", "1", quiet=True) or {})
    if not ARGS.dry_run and not left.get("Versions") and not left.get("DeleteMarkers"):
        group(f"The empty bucket {ARGS.bucket} itself", [(ARGS.bucket, ARGS.bucket)],
              lambda b: ok(aws("s3api", "delete-bucket", "--bucket", b)))


def notifications():
    t = aws("sns", "list-topics") or {}
    items = [(a["TopicArn"].split(":")[-1], a["TopicArn"]) for a in t.get("Topics", []) if a["TopicArn"].split(":")[-1].startswith("novabank")]
    group("SNS topics (email notices and alarms)", items, lambda arn: ok(aws("sns", "delete-topic", "--topic-arn", arn)))
    al = aws("cloudwatch", "describe-alarms", "--alarm-name-prefix", "novabank") or {}
    names = [(a["AlarmName"], a["AlarmName"]) for a in al.get("MetricAlarms", [])]
    group("CloudWatch alarms", names, lambda n: ok(aws("cloudwatch", "delete-alarms", "--alarm-names", n)))
    d = aws("cloudwatch", "list-dashboards", "--dashboard-name-prefix", "novabank") or {}
    group("CloudWatch dashboards", [(x["DashboardName"], x["DashboardName"]) for x in d.get("DashboardEntries", [])],
          lambda n: ok(aws("cloudwatch", "delete-dashboards", "--dashboard-names", n)))
    p = aws("ssm", "get-parameters-by-path", "--path", "/novabank/") or {}
    group("Live-switch parameters (Parameter Store)", [(x["Name"], x["Name"]) for x in p.get("Parameters", [])],
          lambda n: ok(aws("ssm", "delete-parameter", "--name", n)))


def compute():
    r = aws("ec2", "describe-instances", "--filters", "Name=tag:Name,Values=novabank*",
            "Name=instance-state-name,Values=pending,running,stopping,stopped") or {}
    ids = [(i["InstanceId"] + " (" + next((t["Value"] for t in i.get("Tags", []) if t["Key"] == "Name"), "") + ")", i["InstanceId"])
           for res in r.get("Reservations", []) for i in res["Instances"]]

    def terminate(i):
        done = ok(aws("ec2", "terminate-instances", "--instance-ids", i))
        wait_until(lambda: (aws("ec2", "describe-instances", "--instance-ids", i, quiet=True) or {"Reservations": [{"Instances": [{"State": {"Name": "terminated"}}]}]})
                   ["Reservations"][0]["Instances"][0]["State"]["Name"] == "terminated", 240)
        return done
    group("EC2 instance (the web app and WireMock)", ids, terminate)
    sg = aws("ec2", "describe-security-groups", "--filters", "Name=group-name,Values=novabank*") or {}

    def delete_sg(gid):
        # the tools Lambda's network interfaces can take a few minutes to go away after the function is deleted
        for _ in range(8):
            if ok(aws("ec2", "delete-security-group", "--group-id", gid, quiet=True)):
                return True
            time.sleep(30)
        return ok(aws("ec2", "delete-security-group", "--group-id", gid))
    group("Security groups starting with novabank", [(f"{g['GroupName']} ({g['GroupId']})", g["GroupId"]) for g in sg.get("SecurityGroups", [])], delete_sg)
    print("   Note: rules you added to your instance's own security group are gone with the instance.")


def main(argv=None):
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", help="the S3 bucket that holds your novabank-*.zip files")
    ap.add_argument("--dry-run", action="store_true", help="only list, delete nothing")
    ap.add_argument("--yes", action="store_true", help="do not ask before each group")
    ARGS = ap.parse_args(argv)
    who = aws("sts", "get-caller-identity")
    if not who:
        sys.exit("The AWS CLI cannot reach your account. Open CloudShell in the right region and try again.")
    print(f"Account {who['Account']}, region {os.environ.get('AWS_DEFAULT_REGION', '(default)')}. "
          + ("DRY RUN: nothing will be deleted." if ARGS.dry_run else "Deleting only names that start with novabank."))
    for step in (runtimes, gateways, memories, lambdas, guardrails, cognito_and_secret, roles, s3_zips, notifications, compute):
        step()
    print(f"\nDone. deleted {len(DELETED)}, skipped {len(SKIPPED)}, could not delete {len(FAILED)}.")
    if FAILED:
        print("Could not delete: " + ", ".join(FAILED) + "\nRun the script again in a few minutes; some items wait for others to finish deleting.")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
