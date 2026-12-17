# Incident 4: The agents are slow, or too costly

Nothing is broken here. **No errors, no failed applications.** This is the hardest kind of problem, because only the numbers tell you something is wrong.

Part A slows down the outside systems (WireMock), a real dependency problem. Part B uses a live switch that makes one agent do pointless extra work, like a prompt that makes an agent loop. Both are safe to repeat.

**Before you start.** On the EC2 instance:

```bash
cd ~/novabank && source .venv/bin/activate
export NOVABANK_CONTROLS=ssm AWS_DEFAULT_REGION=us-east-1
python scripts/simulate_traffic.py clean 10          # baseline
```

---

## Part A: Slow

**Story.** Customers complain applications take forever. Nothing has failed. The cause is not in our code: the credit bureau, the document service and the fraud vendor (WireMock on the EC2 instance) have become slow.

### Make it happen

On the EC2 instance:

```bash
./scripts/wiremock_break.sh slow
python scripts/simulate_traffic.py clean 4 --delay 0
```

By hand, the same thing: ask WireMock to wait 6 seconds before every answer.

```bash
curl -s -X POST localhost:8080/__admin/settings -H 'Content-Type: application/json' -d '{"fixedDelay": 6000}'
```

### What you will see

- Applications still succeed. No errors.
- Dashboard: **Application latency** climbs. After the 5 minute period, the email `novabank-latency-high`.

### Troubleshoot it

**Step 1. Read the email, then check errors.** Latency alarm, and the error graphs are flat. So it is **slow, not broken**. Slow problems are found by asking *where is the time going*.

**Step 2. Which stages?** Dashboard, **Time per stage**. The stages that look things up (documents, credit, compliance) are each about 6 seconds longer. Not one agent: several. Several agents slow at once usually means something they **share**.

**Step 3. Inside one application.** Web app, **Platform view**, step log of a recent application. Compare the steps:
- `get_documents`, `get_credit_profile` and `check_fraud_signals` each take about 6000 ms.
- `calculate_payment` and `calculate_dti` are instant, and so are the **model calls**.

What do the three slow tools have in common? They call **outside systems**. The calculators do not. The model is fine.

**Step 4. Look at the tools Lambda.** Lambda console, `novabank-tools`, **Monitor**, **Duration**. It jumped by about 6 seconds, and **Errors** is flat. The Lambda is not broken, it is waiting. Open **Logs**: no errors either.

**Step 5. Measure the dependency directly.** On the EC2 instance:

```bash
curl -s -o /dev/null -w "%{time_total}\n" localhost:8080/credit-bureau/v1/profiles/C-1001
```

About 6 seconds. You have proven where the time goes, without any AI involved. A fast answer would be a few milliseconds.

**Step 6. Find why.** `curl -s localhost:8080/__admin/settings` should show a `fixedDelay` of 6000. In real life this is where you would call the vendor, or look at their status page. Whoever slowed it down, it is a dependency problem, not an agent problem.

### Fix it

```bash
curl -s -X POST localhost:8080/__admin/settings -H 'Content-Type: application/json' -d '{"fixedDelay": 0}'
```

If the delay does not clear, `docker restart wiremock` always does (settings live in memory).

### Prove it

Run the `curl` from step 5 again: milliseconds. Then `python scripts/simulate_traffic.py clean 3`. The stage bars return to normal, latency drops, and the alarm returns to **OK**.

### In production

**Do:** put a timeout on every call to an outside system (here `NOVABANK_EXTERNAL_TIMEOUT`, 10 seconds) so a slow vendor becomes a clear failure instead of a hang. Alarm on time per stage, not only the total. Measure the dependency by itself before you blame the agents.

**Do not:** raise timeouts to hide the slowness. Add more agents to a slow dependency. Wait for customers to tell you.

---

## Part B: Costly

**Story.** The bill is climbing but traffic is flat.

### Make it happen

```bash
python scripts/ops.py fault chatty_agent
python scripts/simulate_traffic.py clean 4 --delay 0
```

By hand: set `/novabank/control/faults` to `chatty_agent`. The decision agent now makes several pointless extra tool round trips before it answers.

### What you will see

- Applications succeed. No errors.
- Dashboard: **Tokens per application** and **Estimated cost** jump while **Applications processed** does not move.
- Email: `novabank-token-spike`.

### Troubleshoot it

**Step 1. Compare two graphs.** `Applications processed` flat, `Tokens per application` up. Each application costs more. This is not a traffic spike.

**Step 2. Which agent?** Logs Insights on the runtime log groups:

```
fields @timestamp, agent, step | filter event = "model_call" | stats count() as calls by agent
```

One agent has far more model calls than the others: `decision`.

**Step 3. What is it doing?** Platform view, open a recent application's step log. The decision agent asks for the same tool, `calculate_payment`, again and again before it answers. It is looping.

**Step 4. Contain first.** Limit the damage while you investigate:

```bash
python scripts/ops.py limit 2
```

Customers can now start at most two applications an hour. Spending stops growing.

**Step 5. Remove the cause, then undo the containment.**

```bash
python scripts/ops.py clear
python scripts/ops.py limit 10
```

In real life you would fix the prompt or the loop and lower the step limit in `novabank/core/agent.py`.

### Prove it

`python scripts/simulate_traffic.py clean 3`. Tokens per application return to the baseline and the alarm goes back to **OK**.

### In production

**Do:** cap steps and tokens per request. Alarm on cost **per request**, not only the monthly bill. Contain first, fix second. Keep the budget alert at 80%.

**Do not:** wait for the monthly invoice. Raise limits to make a symptom go away. Remove safety limits to save money.
