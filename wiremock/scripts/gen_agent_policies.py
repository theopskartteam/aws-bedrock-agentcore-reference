#!/usr/bin/env python3
"""Writes one least-privilege IAM policy per agent into ops/iam/agent-<role>-policy.json.
Each agent gets only what it uses. Placeholders: <ACCOUNT_ID> <REGION> <CODE_BUCKET>."""
import json
import pathlib

OUT = pathlib.Path(__file__).resolve().parents[1] / "ops" / "iam"
AGENTS = ["coordinator", "intake", "document", "policy", "credit", "compliance", "decision"]

MODEL = {"Sid": "CallTheModel", "Effect": "Allow",
         "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
         "Resource": ["arn:aws:bedrock:*::foundation-model/amazon.nova-lite-v1:0",
                      "arn:aws:bedrock:*:<ACCOUNT_ID>:inference-profile/us.amazon.nova-lite-v1:0"]}
GUARDRAIL = {"Sid": "UseTheGuardrail", "Effect": "Allow", "Action": "bedrock:ApplyGuardrail",
             "Resource": ["arn:aws:bedrock:*:<ACCOUNT_ID>:guardrail/*", "arn:aws:bedrock:*:<ACCOUNT_ID>:guardrail-profile/*"]}
TOOLS = [{"Sid": "CallTools", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeGateway",
          "Resource": "arn:aws:bedrock-agentcore:<REGION>:<ACCOUNT_ID>:gateway/*"},
         {"Sid": "ReadGatewaySecret", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
          "Resource": "arn:aws:secretsmanager:<REGION>:<ACCOUNT_ID>:secret:novabank/gateway-*"}]
CALL_SPECIALISTS = {"Sid": "CoordinatorCallsSpecialists", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeAgentRuntime",
                    "Resource": "arn:aws:bedrock-agentcore:<REGION>:<ACCOUNT_ID>:runtime/*"}

EXTRA = {
    "coordinator": [CALL_SPECIALISTS],
    "intake": [MODEL, GUARDRAIL],
    "document": [MODEL, *TOOLS],
    "policy": [MODEL, *TOOLS],
    "credit": [MODEL, *TOOLS],
    "compliance": [MODEL, *TOOLS],
    "decision": [MODEL, GUARDRAIL, *TOOLS],
}


def common(role):
    return [
        {"Sid": "ReadOwnCode", "Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion"],
         "Resource": f"arn:aws:s3:::<CODE_BUCKET>/novabank-{role}.zip"},
        {"Sid": "Logs", "Effect": "Allow",
         "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams", "logs:DescribeLogGroups"],
         "Resource": "arn:aws:logs:<REGION>:<ACCOUNT_ID>:log-group:/aws/bedrock-agentcore/runtimes/*"},
        {"Sid": "Tracing", "Effect": "Allow",
         "Action": ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"],
         "Resource": "*"},
        {"Sid": "WorkloadIdentity", "Effect": "Allow",
         "Action": ["bedrock-agentcore:GetWorkloadAccessToken", "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
                    "bedrock-agentcore:GetWorkloadAccessTokenForUserId"], "Resource": "*"},
    ]


for role in AGENTS:
    doc = {"Version": "2012-10-17", "Statement": common(role) + EXTRA[role]}
    (OUT / f"agent-{role}-policy.json").write_text(json.dumps(doc, indent=2) + "\n")
print("wrote", len(AGENTS), "policies to", OUT)
