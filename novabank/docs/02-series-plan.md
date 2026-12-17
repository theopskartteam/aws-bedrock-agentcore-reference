# The series: 12 videos, 12 production questions

You are on the team that has to run NovaBank in production. Each video takes one question, shows it on the AWS console and in the code, and ends with something working.

| # | Question | You do on screen | Viewer leaves knowing |
|---|---|---|---|
| 1 | **Where do agents run?** | Tour the app and the use case. Compare Lambda, ECS and AgentCore Runtime. Open the AgentCore console | Why agents need their own runtime, and what AgentCore Runtime gives you |
| 2 | **How do I package and deploy them?** | Build one zip per agent for arm64, upload to S3, create a Runtime in the console | Zip deploy end to end, and why every agent is its own artifact with its own version and its own IAM role |
| 3 | **How do agents talk to each other?** | Coordinator calls the six specialists. Open a trace | The request contract, session ids, and what happens when one agent fails |
| 4 | **How do they sign in and reach external tools?** | One IAM role per agent. Create the Gateway and the tools Lambda. WireMock plays the credit bureau. **Incident 3 (model access removed)** | Agents never hold keys. Tools sit behind one controlled door |
| 5 | **How do sessions and memory work?** | Create AgentCore Memory. Chat across several messages | Short-term memory, and why sessions must be isolated per customer |
| 6 | **How do I monitor them?** | Dashboard, alarms by email, AgentCore tracing. **Incident 1 (agent down) and incident 4 part A (slow)** | Watch behaviour, not only CPU. Alarm, find the cause with a checklist, fix it, prove it |
| 7 | **How do I protect sensitive data?** | Create the Guardrail. Send a message with an SSN and a card number | Mask at the door and on the way out. The model never needs raw numbers |
| 8 | **How do I restrict what an agent can do?** | Show the tool allowlists and the denied `approve_loan` call, and the attack message blocked at the door | Layers: guardrail, tool permissions, hard rules, human decision |
| 9 | **How does it scale and stay up?** | Parallel stages, timeouts, the human fallback. **Incident 2 (tools down)** | A broken dependency should slow the bank down, not stop it |
| 10 | **How do I version and roll back?** | Upload a new zip for one agent, update that Runtime, roll back by hand. Then put the code on GitHub and let a pipeline do it behind an approval ([guide 10](10-cicd-github-actions.md)) | Versioned artifacts per agent, a one-click undo that touches nothing else, and why a machine releases better than a person |
| 11 | **How do I define all of it in Terraform?** | Walk the `infra/` folder, run plan, apply, change something, see drift, destroy ([guide 11](11-terraform-setup.md)). Then plan on every pull request and apply after approval ([guide 12](12-cicd-terraform.md)) | Everything you clicked, as code, changed safely by a team. This is the bridge to the paid course |
| 12 | **How do I control cost?** | Token cost per application, rate limits, budget alert. **Incident 4 part B (costly)** | Cost is a metric with an alarm, and you hold the brake |

## What viewers learn

1. What an AI agent is: a loop of model call, tool call, repeat, with a step limit.
2. When to use an agent and when plain code or a fixed workflow is better.
3. How to host agents on AgentCore Runtime and deploy them as a zip.
4. How to give agents tools safely through Gateway, with permissions per agent.
5. How memory and sessions work, and why they must be isolated.
6. How to monitor agent behaviour: latency per stage, tokens, denied calls, rule overrides.
7. How to troubleshoot: read the alarm, follow a checklist to the cause, fix it, prove it is fixed, and what to do and not do in production.
8. How to protect data and restrict actions in layers.
9. How to version, roll back, release through a pipeline with an approval, and describe it all in Terraform.
10. How to keep the cost of every request visible and limited.

## The four live incidents

Each is created on purpose (a script, or by hand in the console), then found and fixed by you with a numbered checklist.

| Incident | Guide | Alarm that fires | Episode |
|---|---|---|---|
| 1. An agent is down | [06](06-incident-agent-down.md) | `workflow-errors` | 6 |
| 2. The agents can't reach their tools | [07](07-incident-tools-down.md) | `workflow-errors` | 9 |
| 3. The agents can't reach the model | [08](08-incident-model-access.md) | `chat-errors` | 4 |
| 4. Slow, or too costly | [09](09-incident-slow-or-costly.md) | `latency-high`, `token-spike` | 6 and 12 |

## What is in the series and what is in the paid course

| | YouTube series | Paid course |
|---|---|---|
| Agents run as | Zip-deployed AgentCore Runtimes | Container-based agents (ECS and AgentCore containers) |
| You build it by | Clicking through the console, then Terraform and a GitHub pipeline | Production-grade Terraform modules, several environments, canary releases |
| Security | IAM roles, Guardrail, tool allowlists | Cognito sign-in, private networking, Cedar policies |
| Operations | Alarms and four troubleshooting guides | Load tests, canary releases, on-call runbooks |
