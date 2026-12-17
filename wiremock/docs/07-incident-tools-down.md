# Incident 2: The agents can't reach their tools

**Story.** The agents are running and thinking, but every credit lookup fails. Applications keep landing on a human's desk with a note that the agents could not run.

**Before you start.** Same as guide 06: baseline traffic sent, dashboard open.

## Make it happen

**With the script** (CloudShell, admin login):

```bash
python scripts/incident.py tools-down --dry-run
python scripts/incident.py tools-down
```

**By hand:** Lambda console, `novabank-tools`, **Configuration**, **Concurrency and recursion detection**, **Edit**, **Reserve concurrency**, set `0`, **Save**. Reserved concurrency 0 means "allow no runs at all", so every call is throttled.

Then on the EC2 instance:

```bash
python scripts/simulate_traffic.py clean 4 --delay 0
```

## What you will see

- Customers get the same polite "received, an underwriter will review it".
- Underwriter queue: *The agents could not run, so a person must look at this*, and the reason ends with **tools keep failing, stopping instead of guessing**.
- Dashboard: **WorkflowErrors** up, **Applications processed** flat.
- Email: `novabank-workflow-errors`.

That sentence is on purpose. A lender must never guess. When the tools are down the agent stops after two failed steps in a row, instead of inventing a credit score.

## Troubleshoot it

**Step 1. Read the email, then the dashboard.** `workflow-errors` again, so something broke during the workflow. Note the minute it started.

**Step 2. Read the reason on a failed application.** "tools keep failing" tells you the agent **did start and did think**. So this is not guide 06 (agent never started) and not guide 08 (model blocked). Its tools are the problem.

**Step 3. Which tools, which agents?** CloudWatch, **Logs Insights**, select the log groups of all runtimes, run:

```
fields @timestamp, trace_id, agent, tool, status | filter event = "tool_call" and status = "error" | sort @timestamp desc
```

Read the result. **Several different tools failing at the same time** means the shared door is the problem (the Gateway or the Lambda), not one broken tool. One tool failing alone points at that tool's code.

**Step 4. Look at the Gateway.** AgentCore console, **Gateways**, your gateway, then the target `novabank-tools`. Is the target healthy? Note anything unusual and move on to the thing behind it.

**Step 5. Look at the Lambda.** Lambda console, `novabank-tools`, **Monitor**.
- **Invocations** flat at zero while agents are calling? The calls never arrive.
- **Throttles** spiking? Lambda is refusing the calls.
- **Logs**: open the log group. **No new lines at all** means the function never ran. If it had run and failed you would see error lines.

**Step 6. Find the setting.** Still on the function, **Configuration**, **Concurrency and recursion detection**. Reserved concurrency is `0`. That is it. For who and when: CloudTrail, **Event history**, event name `PutFunctionConcurrency`.

**Other causes to rule out the same way, with what each looks like**

| Cause | What you would see instead |
|---|---|
| Gateway role lost permission to call the Lambda | Lambda shows no invocations and no throttles. The error mentions access denied on `lambda:InvokeFunction` |
| The outside systems (WireMock) are down | Invocations succeed or fail, with error lines in the Lambda log saying *external service unreachable*. On the instance, `docker ps` does not list `wiremock`. Only the tools that call outside systems fail. The calculators still work |
| Lambda code error | Invocations with errors, and error lines in the Lambda log |
| Lambda timeout | Duration at the limit, "Task timed out" in the log |
| Gateway sign-in broken (secret or token) | Calls fail before reaching the Lambda, agent log mentions 401 or token |

## Fix it

Lambda, `novabank-tools`, **Configuration**, **Concurrency and recursion detection**, **Edit**, choose **Use unreserved account concurrency**, **Save**. Or: `aws lambda delete-function-concurrency --function-name novabank-tools`.

## Prove it is fixed

1. Lambda **Monitor**: invocations start again, throttles stop.
2. `python scripts/simulate_traffic.py clean 4`: recommendations come back.
3. Dashboard: **WorkflowErrors** 0, alarm returns to **OK** and a second email arrives.

## In production

**Do**
- Set reserved concurrency **on purpose** (it protects other functions in the account) and alarm on **Throttles**.
- Let the agent stop when tools are down. Failing safely is a feature.
- Alarm on the tools' own error rate, not only on the agents.
- Check CloudTrail first. Many "outages" are a setting someone changed.

**Do not**
- Let an agent answer from memory or guess when a lookup fails.
- Turn up retries blindly. Thousands of retries make an outage worse.
- Use concurrency 0 as an "off switch" without telling anyone. It looks exactly like this incident.
