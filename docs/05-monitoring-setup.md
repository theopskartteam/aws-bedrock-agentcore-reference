# Monitoring: know fast, then act yourself

Logs tell you what happened. **Numbers and alarms tell you something is wrong, or that something stopped happening.** Nothing here fixes anything for you. An alarm emails you, and you troubleshoot with the guides (06 to 09).

```
app and agents ──numbers──▶ CloudWatch ──alarm──▶ email to you ──▶ you open the guide, find the cause, fix it
```

Do this after guides 03 and 04. Region: us-east-1.

## What is measured

The web app publishes these to CloudWatch, namespace **NovaBank**, after each chat or application (`novabank/core/metrics.py`).

| Metric | Meaning | Why it matters |
|---|---|---|
| `ApplicationsProcessed` | Applications the agents completed | Traffic, and "is anything happening" |
| `ApplicationLatencyMs` | Time for the whole workflow | Customer experience |
| `StageLatencyMs` (by `Stage`) | Time per stage | Finds the slow part |
| `TokensPerApplication` | Model tokens used by one application | Cost, runaway agents |
| `EstimatedCostUsd` | Estimated model cost | Budget |
| `WorkflowErrors` | 1 when the agent workflow failed, 0 when it worked | An agent, a tool or the model broke mid-workflow |
| `ChatErrors` | 1 when the first agent (intake) failed, 0 when it worked | The customer could not even start a chat |
| `InjectionAttempt` | Chat messages the guardrail blocked as attacks | Abuse |
| `ToolDenied`, `GuardOverride` | Denied tool calls, agent overruled by the rules | Misbehaving agent |
| `RateLimited`, `BlockedRequests`, `DegradedApplications` | Protective actions that happened | Proof protection works |
| `Heartbeat` | 1 every minute while the app is alive | "Something stopped happening" |

## Step 1: Email topic (SNS)

SNS, **Create topic**, type **Standard**, name `novabank-ops`. **Create subscription**: protocol **Email**, your address. Open the email and confirm.

## Step 2: The five alarms (CloudWatch)

CloudWatch, **Alarms**, **Create alarm**, **Select metric**, namespace **NovaBank**. For each: on the notification page choose **In alarm**, **Select an existing SNS topic**, `novabank-ops`. Use these exact names.

| Alarm name | Metric | Statistic | Period | Condition | Missing data | Open this guide |
|---|---|---|---|---|---|---|
| `novabank-workflow-errors` | `WorkflowErrors` | Sum | 5 minutes | `>= 2` | Good (not breaching) | 06 agent down, 07 tools down |
| `novabank-chat-errors` | `ChatErrors` | Sum | 5 minutes | `>= 2` | Good | 08 model access (also 06 if intake is the broken agent) |
| `novabank-latency-high` | `ApplicationLatencyMs` | Average | 5 minutes | `>` 2 times your normal | Good | 09 slow |
| `novabank-token-spike` | `TokensPerApplication` | Average | 5 minutes | `>` 1.5 times your normal | Good | 09 costly |
| `novabank-heartbeat-missing` | `Heartbeat` | Sum | 1 minute | `< 1` for **3 of 3** datapoints | **Treat as bad (breaching)** | The web app itself is down (no guide yet) |

Find "your normal" by sending 10 sample applications and reading the dashboard. Real Nova Lite numbers differ from the scripted ones, which is why you measure first.

**Where to run it: on the EC2 instance `novabank-app`, not in CloudShell.** Open the instance in the EC2 console, **Connect**, **Session Manager**, **Connect**. Then:

```bash
cd ~/novabank           # the folder the app is installed in (guide 03)
python scripts/simulate_traffic.py clean 10
```

Why not CloudShell? The security group `novabank-ec2-sg` lets only **your own IP** reach port 8000, and CloudShell has a different IP, so the request just times out. On the instance the app is at `127.0.0.1:8000`, which is the script's default, so you add nothing.

What you should see: one line per application, about 10 to 40 seconds each with real agents:

```
  1. C-1001 -> HTTP 200 approved_pending_review  (18.4s)
  2. C-1002 -> HTTP 200 approved_pending_review  (16.9s)
  ...
```

`HTTP 200` means the chat worked. A status word after it means the agents ran. `HTTP 401/403/5xx` or a "Cannot reach" message means something is wrong: see guides 06 to 08. After about two minutes the dashboard `novabank` shows traffic, latency and tokens. Those numbers are "your normal".

**Type a real number, not "2".** "2 times your normal" is a calculation you do first, then type the result. Latency is measured in **milliseconds**. Example from a real test run: the dashboard showed an average of about 24,400 ms (24 seconds) per application, so the alarm threshold is about `50000`, and tokens showed about 10,500 per application, so the threshold is about `16000`. If you type `2` by mistake, the alarm fires on the very first application (the alarm email then says the value `24379.2` was greater than or equal to the threshold `2.0`) and the dashboard alarm box turns red. That is how you recognise the mistake. Fix it: CloudWatch, **Alarms**, select `novabank-latency-high`, **Actions**, **Edit**, change the threshold, and save.

Also set **Missing data treatment** on every alarm exactly as the table says. The alarm email shows it in the line `TreatMissingData`; `missing` means you left the default, and the table asks for **Good (not breaching)**, or **Treat as bad (breaching)** for the heartbeat.

**What you should see once all five alarms exist:** the **Alarms** list shows five rows, **State** `OK` (or `Insufficient data` for the first minutes), **Actions** `Actions enabled`. The `novabank` dashboard's **Alarms** box lists all five. If it shows only two, you have created only two.

The key setting is **missing data** on the heartbeat. A dead app sends nothing. Treating silence as bad is how you alarm on something that is **not** happening.

An alarm is only a doorbell. It tells you **that** something is wrong. The guides teach you to find **what**.

## Step 3: The dashboard (CloudWatch)

A dashboard is one page of graphs. You do **not** build the graphs one by one: you paste a ready-made definition (`ops/dashboard.json`) and CloudWatch draws all of them. Without the dashboard the numbers still exist, but you would have to open each metric yourself during an incident.

1. Open the CloudWatch console, in the left menu choose **Dashboards**, then **Create dashboard**.
2. **Dashboard name:** type `novabank`. Choose **Create dashboard**. (It is the name the alarms and guides refer to.)
3. An **Add widget** window opens, with **Data sources types** (Cloudwatch, Other content types, Create data sources), **Data type** (Metrics, Logs, Alarms) and **Widget type** (Line, Number, Gauge ...). **Do not pick anything here.** Choose **Cancel**. You get an empty dashboard.
   - Why: the widgets come from the pasted file in step 6, not from this window.
4. Fill in the account ID in the file first. In CloudShell, from the `novabank` folder, run:
   ```bash
   ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
   sed "s/<ACCOUNT_ID>/$ACCOUNT_ID/g" ops/dashboard.json > /tmp/dashboard.json
   cat /tmp/dashboard.json
   ```
   `cat` prints the finished text. Select all of it and copy it. Check it no longer contains `<ACCOUNT_ID>` (the alarm widgets need your real account number).
5. On the empty dashboard, at the top right, choose **Actions**, then **View/edit source**. (If **Actions** is hidden, widen the browser window.) A box with a small piece of text such as `{"widgets": []}` opens.
6. Select everything in the box, delete it, and **Paste** the text you copied in step 4. Choose **Update**.
7. The graphs appear. Choose **Save dashboard** (top right) if the button is shown. They are empty until the app sends numbers (step 4 of this guide).

Skip **Other content types** and **Create data sources**: you never use them in this course.

Rows: alarm status; traffic, latency, tokens; time per stage and cost; errors, safety counters, heartbeat.

## Step 4: Switch publishing on

Already done if you used `ops/novabank.env.example` in guide 03 (`NOVABANK_METRICS=cloudwatch`, `NOVABANK_CONTROLS=ssm`). Check:

```bash
sudo systemctl restart novabank
curl -s localhost:8000/api/controls
```

Within two minutes the **Heartbeat** line appears on the dashboard.

## Step 5: Check the alarm email works

```bash
aws cloudwatch set-alarm-state --alarm-name novabank-workflow-errors --state-value ALARM --state-reason "test"
aws cloudwatch set-alarm-state --alarm-name novabank-workflow-errors --state-value OK --state-reason "test"
```

You should get an email for each. No email: check the subscription is **Confirmed** and the alarm's action points at `novabank-ops`.

## Live switches (for practice and for emergencies)

Stored in Systems Manager Parameter Store under `/novabank/control/`. The app reads them every 10 seconds. **You** change them with `scripts/ops.py`, from the EC2 instance with `export NOVABANK_CONTROLS=ssm AWS_DEFAULT_REGION=us-east-1`.

| Command | Effect |
|---|---|
| `ops.py fault slow_tool` or `chatty_agent` | Simulates a slow tool or a token-hungry agent (guide 09) |
| `ops.py clear` | Stops the simulated problems |
| `ops.py pause` and `resume` | Pause the agents. New applications go straight to a human underwriter |
| `ops.py limit 2` | Limit applications per customer per hour |
| `ops.py block C-1003` and `unblock` | Cut off one customer |

Create the starting values once:

```bash
aws ssm put-parameter --name /novabank/control/workflow_enabled --value true --type String --overwrite
aws ssm put-parameter --name /novabank/control/max_apps_per_hour --value 10 --type String --overwrite
aws ssm put-parameter --name /novabank/control/blocked_customers --value none --type String --overwrite
aws ssm put-parameter --name /novabank/control/faults --value none --type String --overwrite
```

Parameter Store rejects empty values, so `none` means "empty list". The app ignores it.

## Where each kind of evidence lives

| Question | Look here |
|---|---|
| Is anything wrong, how big? | CloudWatch dashboard `novabank`, and the alarm email |
| Which stage was slow? | Web app, **Platform view**, time per stage |
| What did each agent do in one application? | Web app, flow board and step log (the trace) |
| What did the web app say about a failure? | On the instance: `journalctl -u novabank` (lines with `workflow_failed` or `chat_failed`) |
| What happened inside an agent? | CloudWatch Logs, group `/aws/bedrock-agentcore/runtimes/<runtime id>-DEFAULT` |
| What happened in the tools? | Lambda `novabank-tools`, **Monitor** (graphs) and **Logs** |
| Who changed what in AWS? | CloudTrail, **Event history** |

Logs Insights on the agent log groups (each line is JSON, so fields can be searched). Select the log groups of all the runtimes, then:

```
fields @timestamp, role, error | filter event = "agent_error" | sort @timestamp desc
fields @timestamp, trace_id, agent, tool, status | filter event = "tool_call" and status = "error"
fields @timestamp, agent, tool, reason | filter event = "tool_denied"
fields @timestamp, trace_id, agent, step | filter event = "model_call" | stats count() as calls by agent
```

## How to use the guides

Each incident guide has the same shape: **story, make it happen, what you will see, troubleshooting steps, fix, prove it, and what to do and not do in production.** Create the problem, then follow the steps as if you did not know the cause. That is how you learn to troubleshoot.
