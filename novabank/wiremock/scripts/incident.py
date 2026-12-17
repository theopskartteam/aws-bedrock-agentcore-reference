#!/usr/bin/env python3
"""Creates a real problem on purpose, so you can practise finding and fixing it.
Run it from CloudShell with your admin login (the EC2 instance role is not allowed to do this, by design).
There is no fix command: you fix it by hand, following the guide.

  incident.py agent-down [--role credit]     a bad deployment leaves one agent unable to start   (guide 06)
  incident.py tools-down                     the tools Lambda is throttled to zero               (guide 07)
  incident.py model-denied [--role intake]   one agent's role loses permission to call the model (guide 08)
  add --dry-run to print what would change without changing anything

Slow or costly agents (guide 09) use scripts/ops.py instead.
"""
import argparse
import json
import os
import sys

BAD_ENTRY_POINT = "does_not_exist.py"
BREAK_POLICY = "break-model-access"


def agent_down(ctl, arns, role, dry_run=False):
    arn = arns[role]
    runtime_id = arn.split("/")[-1]
    current = ctl.get_agent_runtime(agentRuntimeId=runtime_id)
    artifact = json.loads(json.dumps(current["agentRuntimeArtifact"]))
    artifact["codeConfiguration"]["entryPoint"] = [BAD_ENTRY_POINT]
    args = {"agentRuntimeId": runtime_id, "agentRuntimeArtifact": artifact, "roleArn": current["roleArn"],
            "networkConfiguration": current["networkConfiguration"]}
    for optional in ("environmentVariables", "protocolConfiguration"):
        if current.get(optional):
            args[optional] = current[optional]
    if not dry_run:
        ctl.update_agent_runtime(**args)
    return f"Runtime {runtime_id} ({role}): entry point changed to {BAD_ENTRY_POINT}. A new version was created and it cannot start."


def tools_down(lam, function_name, dry_run=False):
    if not dry_run:
        lam.put_function_concurrency(FunctionName=function_name, ReservedConcurrentExecutions=0)
    return f"Lambda {function_name}: reserved concurrency set to 0, so every call is throttled."


def model_denied(iam, role_name, dry_run=False):
    policy = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Deny", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": "*"}]}
    if not dry_run:
        iam.put_role_policy(RoleName=role_name, PolicyName=BREAK_POLICY, PolicyDocument=json.dumps(policy))
    return f"IAM role {role_name}: inline policy {BREAK_POLICY} added. It denies calling any Bedrock model."


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("incident", choices=["agent-down", "tools-down", "model-denied"])
    ap.add_argument("--role", help="which agent to break: default credit for agent-down, intake for model-denied")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    import boto3
    region = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
    if a.incident == "agent-down":
        a.role = a.role or "credit"
        arns = json.loads(os.environ.get("NOVABANK_RUNTIME_ARNS") or "{}")
        if a.role not in arns:
            sys.exit("Set NOVABANK_RUNTIME_ARNS to the JSON with your runtime ARNs (guide 04, step 10).")
        msg = agent_down(boto3.client("bedrock-agentcore-control", region_name=region), arns, a.role, a.dry_run)
    elif a.incident == "tools-down":
        msg = tools_down(boto3.client("lambda", region_name=region), os.environ.get("NOVABANK_TOOLS_FUNCTION", "novabank-tools"), a.dry_run)
    else:
        msg = model_denied(boto3.client("iam", region_name=region), f"novabank-{a.role or 'intake'}-role", a.dry_run)
    print(("DRY RUN, nothing changed: " if a.dry_run else "") + msg)
    print("Now send a few applications:  python scripts/simulate_traffic.py clean 4   and watch the dashboard.")


if __name__ == "__main__":
    main()
