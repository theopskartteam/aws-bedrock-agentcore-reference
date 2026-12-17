# NovaBank LoanAssist

A loan application product built with AI agents, deployed on AWS with Amazon Bedrock AgentCore. It is the running example for the **theOpsKart AI Platform Engineering** series: you are on the team that has to run this in production.

![Application architecture](docs/diagrams/application-architecture.png)

## What the product does

A customer chats about a loan. Six agents check documents, loan rules, credit and fraud signals, and recommend a decision. **A human underwriter makes the final call.** The customer sees a plain status and a fixed message, never the agents' reasoning.

The design rule behind it: **the model is used for language; code and tools decide facts and rules; a human decides.** An agent can read a credit profile, but it can never approve a loan. That rule is enforced in code, tested, and visible in the traces.

## What you will learn

You are not learning to write AI code. You are learning to **run** AI agents in production, which is a DevOps job. By the end you can answer the twelve questions every team faces, and you will have done each one on a real AWS account:

| # | Question | Where you learn it |
|---|---|---|
| 1 | Where do the agents run? | Guide 01, 04 |
| 2 | How do I package and deploy them? | Guide 04 (by hand), 10 (automated) |
| 3 | How do agents talk to each other? | Guide 04 |
| 4 | How do they sign in and reach external tools? | Guide 04 (Gateway, roles) |
| 5 | How do sessions and memory work? | Guide 04 |
| 6 | How do I monitor them? | Guide 05, and incident guides 06 to 09 |
| 7 | How do I protect sensitive data? | Guide 04 (Guardrail) |
| 8 | How do I restrict what an agent can do? | Guide 04 (one role per agent, tool allowlists) |
| 9 | How does it scale and stay up? | Incident guides 07 and 09 |
| 10 | How do I version and roll back? | Guide 04 step 13 (by hand), 10 (pipeline) |
| 11 | How do I define all of it as code? | Guide 11 (Terraform), 12 (Terraform pipeline) |
| 12 | How do I control cost? | Guide 05, 09 |

## How you will learn it: by hand first, then as code

Every part is built **twice**, on purpose. First by clicking, so you see what each piece is and why it exists. Then as Terraform, so you see that the same platform is just text. Doing it in this order is what makes the plan with 70 resources readable instead of frightening.

```
 PATH A: BY HAND (console)                         PATH B: AS CODE (Terraform)
 ─────────────────────────                         ───────────────────────────
 03 web app on EC2                                 11 the whole platform from infra/*.tf
 04 agents, tools, gateway, guardrail, memory         plan, apply, change, drift, destroy
 05 monitoring and alarms                          12 GitHub pipeline for Terraform
 06 to 09 four incidents: find, fix, prove            plan on every pull request, apply after approval
 10 GitHub pipeline for what you built by hand
    tests, build, approve, deploy, roll back
```

Choose **one** stack to run at a time (the names are the same, so AWS allows only one). The cleanup script removes the first before you start the second.

### Path A, in order

| Guide | What you do | You leave knowing |
|---|---|---|
| [01 Use case](docs/01-use-case.md) | Read the requirement | Why agents instead of a normal application |
| [02 Series plan](docs/02-series-plan.md) | Read the 12 episodes | What each video teaches |
| [03 Web app on EC2](docs/03-setup-app-ec2.md) | Launch the instance, run the app and WireMock | A working product with scripted agents |
| [04 Agents on AgentCore](docs/04-setup-agents-console.md) | Zips, roles, guardrail, memory, tools Lambda, gateway, seven Runtimes, email notices | How each piece fits and how to test it |
| [05 Monitoring](docs/05-monitoring-setup.md) | Metrics, five alarms by email, dashboard | Five questions every dashboard must answer |
| [06 Agent down](docs/06-incident-agent-down.md), [07 Tools down](docs/07-incident-tools-down.md), [08 Model access](docs/08-incident-model-access.md), [09 Slow or costly](docs/09-incident-slow-or-costly.md) | Break it on purpose, then find and fix it with a checklist | The troubleshooting loop |
| [10 CI/CD with GitHub Actions](docs/10-cicd-github-actions.md) | Put the code on GitHub, let it deploy through an approval | Tests and releases without clicking |

### Path B, in order

| Guide | What you do | You leave knowing |
|---|---|---|
| [11 Terraform](docs/11-terraform-setup.md) | Clean up path A, run `plan`, `apply`, change something, see drift, `destroy` | Everything you clicked, as code |
| [12 CI/CD for Terraform](docs/12-cicd-terraform.md) | Remote state in S3, plan on every pull request, apply after you approve | How a team changes infrastructure safely |

## What you need

| Need | Detail |
|---|---|
| An AWS account | Region **us-east-1**. You create everything yourself; nothing here runs in an account you do not control |
| A GitHub account | Free is enough. Use a **public** repository so the approval button works on the free plan |
| A computer with a browser | AWS CloudShell gives you a terminal in the browser. Nothing to install |
| Coding knowledge | None. You read code to understand it, you do not write it |
| Money | The lab is designed to stay under about **$50**. The guides set a budget alert, and every guide ends with a cleanup. Delete the stack when you are not using it |
| Data | **Synthetic only.** No real customers, no real credit data |

## Try it on your machine first (free, no AWS needed)

```bash
pip install -r requirements-dev.txt
./scripts/start-local.sh        # web app + 7 agent servers
```

Open http://127.0.0.1:8000. There are three screens, picked in the *Signed in as* box. As a customer (for example Maya Chen) click a scenario chip and chat. Switch to *Dana Whitfield (underwriter)* to see the agents' results and approve, reject or return the application. Switch to *Sam Rivera (operator)* for the live switches and the flow board. The customer sees the outcome only after the human decides.

Locally the agents use a scripted model, so it costs nothing. Set `NOVABANK_LLM=bedrock` to call a real model.

## What keeps it safe

| Rule | Where you see it |
|---|---|
| Agents hold no keys. Each agent has its own role with only what it needs | `ops/iam/agent-*-policy.json` |
| An agent cannot approve a loan, even if the model tries | The `approve_loan` tool is refused by the gateway, the Lambda and the allowlist, and tests prove it |
| The pipeline holds no keys either | GitHub signs in to AWS with a short-lived token (guide 10). A test fails the build if a stored key ever appears in a workflow |
| Nothing deploys without a person | The `production` environment waits for your **Approve** |
| Alarms only notify | No automatic fixes. You decide, with the troubleshooting guides |
| Real people's data is never in the repo | A test fails the build if an AWS account ID or access key is committed |

## Diagrams

| Diagram | File |
|---|---|
| What the product is made of | [application-architecture.svg](docs/diagrams/application-architecture.svg) |
| One application, step by step | [application-flow.svg](docs/diagrams/application-flow.svg) |
| Who talks to whom, in time order (sequence) | [application-sequence.svg](docs/diagrams/application-sequence.svg) |
| What runs on AWS | [infrastructure.svg](docs/diagrams/infrastructure.svg) (Eraser code: [infrastructure.eraser](docs/diagrams/infrastructure.eraser)) |
| Interactive AWS architecture, click and follow one application (open in a browser) | [novabank-interactive.html](docs/diagrams/novabank-interactive.html) |
| How you find and fix a problem | [troubleshooting-loop.svg](docs/diagrams/troubleshooting-loop.svg) |

## Repository map

| Path | What is in it |
|---|---|
| `novabank/agents/` | One folder per agent (instructions and entry point), plus the small shared kit |
| `novabank/core/` | Agent loop, tools, workflow, rules, guardrail, memory, metrics |
| `novabank/backend/` | Web API and the browser UI |
| `data/` | Synthetic customers and loan policies |
| `wiremock/` | Mock credit bureau, document service and fraud vendor, run in Docker |
| `infra/` | Terraform for the whole platform (guide 11). `infra/bootstrap/` creates the state bucket and the pipeline's role (guide 12) |
| `ops/` | IAM policies (`ops/iam/`), guardrail definition, dashboard, service file |
| `.github/workflows/` | `ci.yml` (tests and build) and `pipeline.yml` (approval and deploy, two lanes) |
| `docs/` | Guides and diagrams |
| `scripts/` | Build zips, deploy (`ci_deploy.py`), guardrail, checks, cleanup, ops switches, traffic simulator, diagram maker |
| `tests/` | `pytest`: the app, the agents, the deploy engine, the IAM files, the workflows, the Terraform references |

## Clean up

Always, when you are done: `python3 scripts/cleanup.py --bucket <bucket> --dry-run` lists everything it would delete, then run it without `--dry-run`. It touches only names that start with `novabank` and asks before each group. For path B use `terraform destroy` instead (guide 11, step 8).

## Learn the full course

The videos give you the tour. The paid course goes deep on each of the twelve questions with labs on your own AWS account. Launch: 25 December 2026.
