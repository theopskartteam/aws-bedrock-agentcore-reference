# Incident 1: An agent is down

**Story.** A release went out. Since then, loan applications stop at the credit check and land on an underwriter's desk with a note that the agents could not run. Nobody deployed anything "risky", and no one is sure what changed.

**Before you start.** Guides 03 to 05 done. Dashboard `novabank` open in one tab. Send normal traffic first so you have a baseline: `python scripts/simulate_traffic.py clean 10` (on the EC2 instance).

## Make it happen

**With the script** (CloudShell, repo cloned, your admin login):

```bash
export NOVABANK_RUNTIME_ARNS='{"credit":"arn:aws:bedrock-agentcore:...:runtime/novabank_credit-xxxx"}'   # your real ARNs from guide 04
python scripts/incident.py agent-down --role credit --dry-run     # shows what it would change
python scripts/incident.py agent-down --role credit
```

**By hand, in the console** (this is what the script does): AgentCore console, **Agent Runtime**, `novabank_credit`, **Update hosting**, change the **Entry point** from `main.py` to `does_not_exist.py`, **Update**. This creates a new version and the `DEFAULT` endpoint follows it.

Then, on the EC2 instance, send customers in:

```bash
python scripts/simulate_traffic.py clean 4 --delay 0
```

(Use `--role intake` instead to see what happens when the **first** agent is down. That one is guide 08's alarm, `novabank-chat-errors`.)

## What you will see

- Customers still get the normal "received, an underwriter will review it" message and see **With an underwriter** under My applications. Nobody sees an error page.
- Underwriter queue: applications say *The agents could not run, so a person must look at this*, followed by a reason.
- Dashboard: **Applications processed** goes flat, **Errors** goes up.
- About five minutes later an email from `novabank-ops`: alarm `novabank-workflow-errors`.

## Troubleshoot it (pretend you do not know the cause)

**Step 1. Read the email.** Which alarm? `workflow-errors` means something broke **during** the agent workflow, but chat still works. If it said `chat-errors` instead, the first agent would be the one broken (guide 08).

**Step 2. Dashboard, find the start time.** Open `novabank`. On the Errors graph, note the minute `WorkflowErrors` first went up. Everything that follows is "what changed at that minute?".

**Step 3. Which agent?** Web app, log in as the underwriter, open a failed application. Read the reason. It names the agent that failed (the text starts with the agent's name). Write it down: `credit`.

**Step 4. Get the full error.** On the EC2 instance:

```bash
sudo journalctl -u novabank --since "30 min ago" | grep workflow_failed
```

Read the `error` field and note the `trace_id`.

**Step 5. Decide what kind of problem this is.**

| The error says | It is probably | Go to |
|---|---|---|
| `AccessDeniedException`, `not authorized` | Permission problem | guide 08 |
| `tools keep failing` | The agent started, its tools failed | guide 07 |
| The agent could not be reached, did not start, timed out, or just names an agent with nothing useful | The agent itself | **Step 6** |

**Step 6. Look inside the agent.** CloudWatch, **Log groups**, open the group for the runtime you wrote down (`/aws/bedrock-agentcore/runtimes/<runtime id>-DEFAULT`). Look at the newest log streams.
- Fresh lines with `agent_error`? Read them, they are the answer.
- **No new lines at all?** That is a clue too. An agent that should be busy and says nothing probably never started.

**Step 7. What changed at that minute?** AgentCore console, **Agent Runtime**, `novabank_credit`, **Versions**. A version created at exactly the minute the errors began is your suspect. Open it and compare with the one before: the **Entry point** is different. For who and when, CloudTrail, **Event history**, filter event name `UpdateAgentRuntime`.

## Fix it

**Update hosting** on `novabank_credit`, set the entry point back to `main.py`, **Update**. Wait until the runtime shows ready. On the **Endpoints** table, check `DEFAULT` points to the newest version.

Faster rollback if you ever created your own endpoint: edit that endpoint to point at the **previous good version**. No rebuild, no waiting for new code.

## Prove it is fixed

1. AgentCore console, `novabank_credit`, **Test Endpoint**: paste the credit sandbox payload from guide 04, step 10. You get an answer, not an error.
2. `python scripts/simulate_traffic.py clean 4`. Applications now show recommendations again.
3. Dashboard: **Applications processed** rises, **WorkflowErrors** returns to 0. The alarm goes back to **OK** in a few minutes and sends a second email.

## In production

**Do**
- **Roll back first, investigate after.** Customers matter more than the root cause.
- Keep the previous versions. Rollback only works if they still exist.
- Send one real test request to a new version before you let traffic reach it.
- Make "what changed at that minute?" your first question. Versions and CloudTrail answer it.
- Keep a human fallback. Here customers never see an error, applications simply wait for an underwriter.

**Do not**
- Edit the live agent in place and walk away.
- Delete the old version "to keep things clean".
- Restart things at random hoping it helps.
- Read "no logs" as "no problem". Silence from a busy agent is a finding.
