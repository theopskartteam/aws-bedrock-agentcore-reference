# Incident 3: The agents can't reach the model

**Story.** Security tightened some IAM permissions overnight. This morning customers cannot even start a chat.

**Before you start.** Baseline traffic sent, dashboard open, both alarms `novabank-chat-errors` and `novabank-workflow-errors` exist.

## Make it happen

**With the script** (CloudShell, admin login):

```bash
python scripts/incident.py model-denied --dry-run
python scripts/incident.py model-denied              # breaks the intake agent's role
```

Every agent has its own role, so this breaks **one agent**. Intake is the first agent, which is why customers feel it at once. Try `--role credit` later: chat works but applications fail in the workflow (alarm `workflow-errors`, guide 06 and 07 symptoms), because only the credit agent lost the model.

**By hand:** IAM, **Roles**, `novabank-intake-role`, **Add permissions**, **Create inline policy**, **JSON**:

```json
{"Version":"2012-10-17","Statement":[{"Effect":"Deny","Action":["bedrock:InvokeModel","bedrock:InvokeModelWithResponseStream"],"Resource":"*"}]}
```

Name it `break-model-access`. An explicit **Deny** beats every Allow, so the role keeps all its other permissions but cannot call any model. IAM changes can take a minute to apply.

Then on the EC2 instance:

```bash
python scripts/simulate_traffic.py clean 4 --delay 0
```

## What you will see

- Customers: the chat shows *The assistant is unavailable right now. Please try again shortly.* No application is created. The system does not pretend, because the first agent (intake) cannot think without the model.
- Dashboard: **ChatErrors** up, **Applications processed** flat, and **WorkflowErrors does not move**, because nothing reaches the workflow.
- Email: `novabank-chat-errors`.

Notice the difference from guides 06 and 07. Here the **chat** fails, not the workflow. The alarm name tells you where in the flow to look.

## Troubleshoot it

**Step 1. Read the email.** `chat-errors`, not `workflow-errors`. The failure is at the front door, the first agent.

**Step 2. Dashboard.** Note the minute `ChatErrors` started. Check `Applications processed` is flat. Many different customers failing at once points at something shared, not one customer.

**Step 3. Get the error text.** On the EC2 instance:

```bash
sudo journalctl -u novabank --since "30 min ago" | grep chat_failed
```

The `error` field names the agent (`intake`) and carries the AWS error.

**Step 4. Read the error type. It tells you the family of problem.**

| Error | Means | Typical fix |
|---|---|---|
| `AccessDeniedException` | Permission | Fix the role (this incident) |
| `ThrottlingException` | Quota, too many calls | Wait, or raise the quota |
| `ValidationException` | Bad request, often a wrong model id | Check `NOVABANK_MODEL_ID` |
| `ResourceNotFoundException` or "not enabled" | Model not available in this account or region | Bedrock **Model access** |

**Step 5. Look inside the agent.** CloudWatch, **Logs Insights**, select the log groups of the runtimes:

```
fields @timestamp, role, error | filter event = "agent_error" | sort @timestamp desc
```

Read the sentence in `error`. AWS tells you **which role, which action, and which kind of block**. Words like *explicit deny in an identity-based policy* mean a Deny statement, not a missing Allow.

**Step 6. Open the role.** The error names the role (`novabank-intake-role`). IAM, **Roles**, that role, **Permissions**. Notice the other six agents' roles are fine: one role per agent keeps a bad change to one agent. You will see an inline policy you did not create: `break-model-access`. Open it. Deny on `bedrock:InvokeModel`. Found it.

**Step 7. Who and when?** CloudTrail, **Event history**, event name `PutRolePolicy`. It shows the user and the time.

**Other causes with the same symptom, to rule out if step 6 shows nothing**

- Model access not enabled for Nova Lite in the Bedrock console, or the wrong region.
- Wrong `NOVABANK_MODEL_ID` on the runtime.
- The guardrail id on the runtime points to a guardrail that was deleted.

## Fix it

IAM, `novabank-intake-role`, select `break-model-access`, **Remove**. Or: `aws iam delete-role-policy --role-name novabank-intake-role --policy-name break-model-access`. Wait about a minute.

## Prove it is fixed

1. `python scripts/simulate_traffic.py clean 4`: chats work, applications appear.
2. Dashboard: **ChatErrors** 0. The alarm returns to **OK** and a second email arrives.

## In production

**Do**
- Give every agent its own role, so one bad change hurts one agent. Keep permissions tight, and **test one request after every IAM change**.
- Put IAM changes through review. Terraform (episode 11) gives you that history for free.
- Tell customers honestly when the assistant is down. Do not fake an answer.
- Learn to read the error type first. It points to permission, quota or configuration in seconds.

**Do not**
- "Fix" it by adding `bedrock:*` on `*` or attaching AdministratorAccess.
- Switch off the guardrail to get past an error.
- Fix permissions and quotas by guessing. Read what AWS says.
