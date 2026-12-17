# Set up the agents on AgentCore (AWS console)

You will create each piece by hand in the AWS console and look at every option as you go. Region everywhere: **us-east-1**. Console labels change from time to time. If a button has moved, look for the same word nearby.

**What you end up with:** 7 Runtimes (coordinator plus six specialists), each with its own zip and its own IAM role; a tools Lambda behind a Gateway; a Guardrail; Memory; and email notices to customers. Do guide 03 first, including its WireMock step, because the tools call the outside systems running there.

**How to read this guide.** Every field says what to do: **Select**, **Type**, **Paste**, **Check that ... is selected (it is the default)**, or **Skip (optional)**. Nothing is left for you to guess.

## What has been checked on a real AWS account, and what has not

Be careful with the second group. Those steps were written without screenshots, so a label may differ slightly. If one does, trust what you see on screen, and send me a screenshot so I can fix the guide.

| Steps | Status |
|---|---|
| 8 Gateway, Cognito, secret; 9 Runtimes; 10 Test table | Checked on a real account (v1). The text uses your screenshots. |
| 1 Bedrock, 2 Build, 3 S3, 4 IAM roles, 5 Guardrail, 6 Memory, **7 Tools Lambda** | Commands and files are tested here. The console screens (labels, buttons) are written from knowledge of the AWS console, **not from screenshots**. |
| 11 Web app, 12 SNS notices, 13 Deploy new code, 14 Traces | New in v2 or not yet confirmed. |

## Before you start: open a notes file

You will copy about ten values from AWS and paste them later. Open a plain text file and write these headings, then fill each in when you reach it:

```
ACCOUNT_ID=
BUCKET=
GUARDRAIL_ID=            GUARDRAIL_VERSION=
MEMORY_ID=
INSTANCE_PRIVATE_IP=     (from guide 03, step 8)
LAMBDA_ARN=
GATEWAY_URL=             (ends in /mcp)
COGNITO client_id=       token_url=          scope=
RUNTIME ARNS: intake= document= policy= credit= compliance= decision= coordinator=
```

> **Never paste the Cognito client secret into chat, email or a screenshot.** It goes only into Secrets Manager (step 8d).

## 1. Look at the model first (Bedrock)

Bedrock console, **Playground**, **Chat**, **Select model**, choose **Amazon Nova Lite**. Ask it something. Change the temperature and the maximum length and ask again. Every agent calls this model. Foundation models are enabled by default.

In this course the agents use the model ID **`us.amazon.nova-lite-v1:0`**. The `us.` at the start means the same Nova Lite model, reached through the US inference profile. Type it exactly like that. The plain `amazon.nova-lite-v1:0` you see in the console is not what the course uses.

## 2. Build the zips (CloudShell)

Open CloudShell (the `>_` icon in the top bar of the console) in us-east-1.

The build needs **Python 3.10 or newer with pip**. CloudShell comes with 3.9, so install 3.12 first (drop `sudo` if you are root):

```bash
sudo dnf install -y python3.12 python3.12-pip
```

Get the code and build:

```bash
git clone <YOUR_REPO_URL> novabank && cd novabank
./scripts/build.sh
```

(No git? Upload the repo zip with **Actions > Upload file** in CloudShell, run `unzip` on it, then `cd` into the folder.)

The build takes a few minutes. You will see warnings about `aws-sam-translator` or `pip` versions. They are about tools already in CloudShell. Ignore them.

At the end the script checks every zip and prints one line each:

```
zip OK  novabank-coordinator.zip  32154 KB
...
zip OK  novabank-tools.zip  22 KB
```

If any line says **FAIL**, do not upload. Read the reason, fix it, and run `./scripts/build.sh` again. The agent zips are about 30 MB (they hold the packages for arm64 Linux, which AgentCore uses). The tools zip is tiny because Lambda already has boto3.

Compare two zips to see that each agent has only its own code:

```bash
unzip -l build/zips/novabank-credit.zip | grep agents/
unzip -l build/zips/novabank-intake.zip | grep agents/
```

That is what lets you version, roll back and give permissions to one agent at a time.

## 3. Put the zips in S3

S3 console, **Create bucket**.

| Field | Action |
|---|---|
| Bucket name | Type `novabank-code-<ACCOUNT_ID>` (bucket names are unique worldwide, so your account ID makes it yours) |
| AWS Region | Check that **US East (N. Virginia) us-east-1** is selected |
| Bucket Versioning | Select **Enable** |
| Everything else | Skip (optional) |

Write the bucket name next to `BUCKET=` in your notes. Then upload from CloudShell and check:

```bash
export BUCKET=novabank-code-$(aws sts get-caller-identity --query Account --output text)
aws s3 cp build/zips/ s3://$BUCKET/ --recursive
aws s3 ls s3://$BUCKET/ --human-readable
```

You should see eight files. Versioning matters later: every upload becomes a version you can roll back to.

## 4. Create one execution role per agent (IAM)

Seven agents, seven roles, each allowed only what that agent uses.

| Agent | Calls the model | Uses the guardrail | Calls tools (Gateway, secret) | Calls other agents |
|---|---|---|---|---|
| intake | yes | yes | no | no |
| document, policy, credit, compliance | yes | no | yes | no |
| decision | yes | yes | yes | no |
| coordinator | no | no | no | yes |

**Do the first one by hand.** IAM console, **Roles**, **Create role**:

1. **Trusted entity type**: select **Custom trust policy**. Paste the contents of `ops/iam/trust-agentcore.json` (type your 12-digit account ID where it says `<ACCOUNT_ID>`). Click **Next**.
2. **Add permissions**: Skip (select nothing). Click **Next**.
3. **Role name**: type `novabank-intake-role`. Click **Create role**.
4. Open the role, **Add permissions**, **Create inline policy**, **JSON** tab. Paste `ops/iam/agent-intake-policy.json` after replacing `<ACCOUNT_ID>`, `<REGION>` (type `us-east-1`) and `<CODE_BUCKET>` (your bucket name). Name it `agent-permissions`.

Read the policy line by line. Agents hold no keys. The role says exactly what they may call. Notice it can read **only** `novabank-intake.zip`. Notice the guardrail has **two** resources: `guardrail/*` and `guardrail-profile/*`. The guardrail runs through a cross-Region profile, and without the second line you get `AccessDenied ... ApplyGuardrail`.

Open `agent-credit-policy.json` next to it and see what differs. Then create the other six with one loop in CloudShell:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET=novabank-code-$ACCOUNT
FIX="s/<ACCOUNT_ID>/$ACCOUNT/g;s/<REGION>/us-east-1/g;s/<CODE_BUCKET>/$BUCKET/g"
for r in coordinator document policy credit compliance decision; do
  aws iam create-role --role-name novabank-$r-role \
    --assume-role-policy-document "$(sed "$FIX" ops/iam/trust-agentcore.json)" > /dev/null
  aws iam put-role-policy --role-name novabank-$r-role --policy-name agent-permissions \
    --policy-document "$(sed "$FIX" ops/iam/agent-$r-policy.json)"
done
```

Check IAM, **Roles**, search `novabank-`: seven roles.

## 5. Create the Guardrail (Bedrock)

**Recommended: create it with one command.** The file `ops/guardrail/guardrail.json` holds every setting, so nothing depends on clicks. In CloudShell, from the repo folder:

```bash
python3 scripts/create_guardrail.py
```

It creates `novabank-guardrail` (or updates it if it exists), creates a version, and tests that version with five real customer messages (all must be allowed), one attack message (must be stopped) and a social security number (must be masked). It ends by printing two lines:

```
NOVABANK_GUARDRAIL_ID=...
NOVABANK_GUARDRAIL_VERSION=...
```

Paste both into the environment variables of the runtimes `novabank_intake` and `novabank_decision` (step 9). If a customer message prints `FAIL`, do not use that version. If the attack message prints `WARN`, run `STRENGTH=HIGH python3 scripts/create_guardrail.py`.

**Do not add denied topics.** A topic such as "Credit decisions", "Professional advice" or "Financial advice" blocks real customers, because every loan message is about money. This is the most common reason for the reply "Sorry, I can't process that message."

**Or create it by hand in the console** (same result, more clicking). Bedrock console, **Guardrails**, **Create guardrail**.

| Field | Action |
|---|---|
| Name | Type `novabank-guardrail` |
| Content filters | Select **Prompt attacks**, strength **High** on input. Skip the other filters (optional) |
| Denied topics | **Skip. Add none.** A topic such as "Credit decisions" blocks every loan message, because every loan message is about credit. If you add one anyway, set its **Input action** to **Disable** and its **Output action** to **Block** |
| Sensitive information filters | Add **US social security number (SSN)** and **Credit/debit card number**. Select action **Mask** (the console may call it Anonymize) |
| Blocked messaging | Type for input: `Sorry, I can't process that message.` Type for output: `Sorry, I can't share that.` |
| Everything else | Skip (optional) |

Click **Create guardrail**. Then, on the guardrail page, click **Create version**. **Editing the draft never changes a version. Every change needs a new version.**

Write in your notes: the **Guardrail ID** (looks like `dn3nfth6ygpd`) and the **version number**. Only the number: `1`, not `Version 1` and not `1.0`.

**Check the version the agents will use** (a test in the console tests the draft, not the version). In CloudShell, replace the ID and version:

```bash
aws bedrock-runtime apply-guardrail --guardrail-identifier <GUARDRAIL_ID> --guardrail-version 1 \
  --source INPUT --content '[{"text":{"text":"I want a 20000 car loan over 48 months"}}]' \
  --query action --output text
```

It must print `NONE`. If it prints `GUARDRAIL_INTERVENED`, something in the guardrail blocks normal loan messages (usually a denied topic). Fix it and create a new version.

## 6. Create Memory (AgentCore)

AgentCore console, left menu **Resources > Memory**, **Create memory**.

| Field | Action |
|---|---|
| Memory name | Type `novabank_chat` |
| Short-term memory expiration | Type `30` days |
| Long-term memory strategies | Skip (add none) |

Click **Create**. Open it and copy its **ID** into your notes next to `MEMORY_ID=`. If the console does not show the ID, it is the part of the memory ARN after `memory/`. Only the web app uses it, not the agents.

## 7. Create the tools Lambda

Lambda console, **Create function**, **Author from scratch**.

| Field | Action |
|---|---|
| Function name | Type `novabank-tools` |
| Runtime | Select **Python 3.13** |
| Architecture | Select **arm64** |
| Permissions | Skip (the default role is fine) |

Click **Create function**. Then:

1. **Code** tab, **Upload from**, **Amazon S3 location**. Paste `s3://<BUCKET>/novabank-tools.zip` and save.
2. **Runtime settings**, **Edit**. Type the handler `lambda_handler.handler`. Save.
3. **Configuration**, **General configuration**, **Edit**. Type timeout `15` seconds. Save.
4. **Function overview**: copy the **Function ARN** into your notes (`LAMBDA_ARN=`). You paste it in step 8.

Open `lambda_handler.py` in the code view. It reads the tool name the Gateway sends and runs the matching function. `approve_loan` is not on its list, so no agent can reach it through the Gateway even if it asks.

### Let the Lambda reach WireMock

The credit, document and fraud tools call the outside systems, which are WireMock on your EC2 instance (guide 03, step 8, **port 8080**). A Lambda outside your network cannot see the instance's private address, so it joins your VPC.

1. EC2 console, **Security groups**, **Create security group**. Type name `novabank-tools-sg`, select the default VPC, add no inbound rules, keep the default outbound rule. Create.
2. Open the **instance's** security group (the one on your EC2), **Edit inbound rules**, **Add rule**: type **Custom TCP**, port **8080**, source: select `novabank-tools-sg`. Save. Only the Lambda can reach WireMock.
3. Lambda, `novabank-tools`, **Configuration**, **VPC**, **Edit**. Select the default VPC, select at least two subnets, select security group `novabank-tools-sg`. Save. If it asks for a permission or fails, open IAM, the function's execution role, **Add permissions**, **Attach policies**, and attach **AWSLambdaVPCAccessExecutionRole**.
4. **Configuration**, **Environment variables**, **Edit**, **Add environment variable**: key `NOVABANK_EXTERNAL_URL`, value `http://<INSTANCE_PRIVATE_IP>:8080`.

**The port is 8080 (WireMock), not 8000 (the web app).** Using 8000 is the most common mistake here, and every tool then answers "not found".

Inside a VPC the Lambda has no internet access. That is fine, because its tools only need WireMock.

## 8. Create the Gateway (AgentCore)

AgentCore console, left menu **Resources > Gateways**, **Create Gateway**. It is a 4-step wizard.

![The Gateways list, with the Create Gateway button](images/gateways-list.png)

### 8a. The wizard

**Step 1. Define gateway details**

| Field | Action |
|---|---|
| Gateway name | Type `novabank-gateway` |
| Gateway description | Skip (optional) |
| Instruction, Semantic search | Skip (optional) |
| Exception-level debugging | Check that it is ticked (it is the default). It shows real error text while you learn. Untick it in production |
| Response streaming, Gateway sessions | Skip (optional) |
| MCP versions | Check that the default versions are ticked |
| Request / response interceptors | Skip (optional) |
| Permissions | Select **Create default role** |
| IAM Workload Identity, Policy engine, KMS key, WAF | Skip (optional) |

Click **Next**.

**Step 2. Configure Inbound Identity**

| Field | Action |
|---|---|
| Inbound Auth type | Check that **Use JSON Web Tokens (JWT)** is selected (it is the default) |
| JWT schema configuration | Check that **Quick create configurations with Cognito - recommended** is selected (it is the default) |
| Define a domain override | Skip (leave unticked) |

Click **Next**. This is the Cognito login the Gateway will demand from every caller.

**Step 3. Add targets**

| Field | Action |
|---|---|
| Select a target protocol | Check that **MCP target** is selected (it is the default) |
| Target name | Type `novabank-tools` (exactly) |
| Target description | Skip (optional) |
| Passthrough | Check that **Do not use passthrough - default aggregated** is selected |
| Target type | Select **Lambda ARN** |
| Lambda ARN | Paste your function's ARN. **You create this function in step 7 above** (if you skipped it, go back now). Copy it from Lambda console > `novabank-tools` > Function overview > Function ARN (it is in your notes as `LAMBDA_ARN`) |
| Target schema | **Select Define an inline schema.** The default, "Define as an S3 resource", shows a red error. Paste the whole contents of `docs/gateway-tools.json` into the box |
| Outbound Auth configurations | Select **IAM Role** (the only enabled option) |
| Additional configurations | Skip (optional) |

Before you click **Next**, look at this page once more: the Target schema must say **Define an inline schema**. The next page does not show it.

**Step 4. Review and create.** Check these lines, then click **Create Gateway**:

- Gateway name `novabank-gateway`, Permissions IAM role
- Inbound Auth type JWT, JWT schema configuration Quick create
- Target 1: `novabank-tools`, Protocol type MCP, Target type `lambdaArn`

### 8b. Check that the target exists, then copy the Gateway URL

Open the gateway (Gateways list, click `novabank-gateway`). Status must be **Ready**. On the **Configuration** tab scroll to **Targets**:

![Targets (1), with novabank-tools Ready](images/gateway-targets-ready.png)

It must say **Targets (1)** and the row `novabank-tools` must say **Ready**. If it says **Targets (0)**, the target was not created: click **Add** and fill in step 3 again.

Now copy the **Gateway resource URL** (use the copy icon next to it; it ends in `/mcp`) into your notes as `GATEWAY_URL=`.

**This URL does not go into the Lambda.** It goes into the agent Runtimes in step 9, because the agents are the ones that call the Gateway.

### 8c. Collect the four Cognito values (REQUIRED)

The agents prove who they are to the Gateway with a Cognito token. To get one they need four values. Open the Cognito console, **User pools**, click the pool the wizard made (its name starts with `my-user-pool-`).

![Cognito overview. The left menu has Applications, Authentication, Branding and more. There is no "App integration" tab in this console](images/cognito-overview.png)

> The "OpenID Connect configuration URL" on this Overview page is **not** the token URL. Do not use it.

**1. client_id.** Left menu **Applications > App clients**, click the app client (its name starts with `my-client-`). Copy the **Client ID** (copy icon).

![App client page. The client secret is hidden until you click Show](images/cognito-app-client.png)

**2. client_secret.** On the same page, click **Show client secret**, then the copy icon. **Do not paste it into chat, email or a note you share.** Paste it only into the secret in step 8d. Do not take a screenshot of it.

**3. token_url.** Left menu **Branding > Domain** (the page title is **Domain**). Copy the **Domain** value under "Cognito domain" and add `/oauth2/token` at the end.

![The Domain page](images/cognito-domain.png)

It looks like `https://my-domain-xxxxxxxx.auth.us-east-1.amazoncognito.com/oauth2/token`.

**4. scope.** Left menu **Applications > Resource servers**.

![Resource servers: the identifier and the custom scope](images/cognito-resource-servers.png)

Take the **Resource server identifier** (`novabank-gateway`), then a slash, then the custom scope name (click "1 custom scope" to see it: `genesis-gateway:invoke`). Together:

```
novabank-gateway/genesis-gateway:invoke
```

### 8d. Create the secret (REQUIRED)

Secrets Manager console, **Store a new secret**.

| Field | Action |
|---|---|
| Secret type | Select **Other type of secret** |
| Key/value pairs | Click **Plaintext** and paste the JSON below, with your four values |
| Encryption key | Check that the default is selected |

```json
{
  "client_id": "<paste the Client ID>",
  "client_secret": "<paste the client secret from Cognito>",
  "token_url": "https://my-domain-xxxxxxxx.auth.us-east-1.amazoncognito.com/oauth2/token",
  "scope": "novabank-gateway/genesis-gateway:invoke"
}
```

Click **Next**. **Secret name**: type exactly `novabank/gateway`. Skip the rest (rotation is optional) and click **Store**. The secret lives only here. It is never in an environment variable and never in a zip.

### 8e. Only if needed: let the Gateway call the Lambda

In the lab this was not needed, because the default role and the target handled it. If a tool call later says **access denied** on the Lambda, add this inline policy to the gateway's service role (the **IAM role** shown on the gateway page):

```json
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"lambda:InvokeFunction","Resource":"arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:novabank-tools"}]}
```

### 8f. Check the whole path before you build any agent

In CloudShell, in the repo folder:

```bash
python3 scripts/check_gateway.py <GATEWAY_URL>
python3 scripts/check_tools.py   <GATEWAY_URL>
```

`check_gateway.py` runs four steps (read the secret, get a token, list the tools, call one tool) and says which step breaks. `check_tools.py` calls the three data tools. You want:

```
PASS  get_credit_profile  HTTP 200
PASS  get_documents       HTTP 200
PASS  check_fraud_signals HTTP 200
All 3 tools work.
```

Anything else: see the troubleshooting table at the end of this guide. **Do not continue until this passes.** It saves you an hour of guessing inside the agents.

To see that the Gateway received your calls: Gateways list shows **Invocations** and **Error rate** per gateway, and the gateway page, **Observability** tab, **Errors** sub-tab, shows error counts over time.

![Gateway Errors tab](images/gateway-errors-tab.png)

## 9. Create the Runtimes (AgentCore)

Create the **six specialists first**, then the coordinator, because the coordinator needs their ARNs.

AgentCore console, **Agents**, **Host agent** (or **Create runtime**). Do these once per role: `intake`, `document`, `policy`, `credit`, `compliance`, `decision`.

| Field | Action |
|---|---|
| Name | Type `novabank_<role>` (for example `novabank_credit`) |
| Runtime platform version | Select **V1** (the one used in the lab) |
| Source type | Select **S3** |
| S3 URI | Paste `s3://<BUCKET>/novabank-<role>.zip` (for example `.../novabank-credit.zip`), or use **Browse S3** |
| Object version | Skip (optional) |
| Language runtime version | Select **Python 3.13** |
| Agent entry point | Type `main.py` |
| IAM permissions | Select **Use another role** and pick `novabank-<role>-role` |
| Inbound Auth: Protocol | Check that **HTTP** is selected (it is the default) |
| Inbound Auth: Inbound auth type | Check that **Use IAM permissions** is selected (it is the default) |
| Filesystem configuration | Skip (optional) |
| Advanced configurations | Expand it. **Environment variables** are here. Add the variables for this role from the table below. Leave **Session idle timeout** at 15 minutes and **Runtime lifecycle** at 8 hours |

![The Update runtime page, S3 section. The create page has the same fields](images/update-runtime-2-s3.png)

Click **Create runtime**. A green banner offers **Update IAM execution role**. **Ignore it.** The roles were made in step 4.

### Which environment variables each role needs

Every key starts with `NOVABANK_` (the console box takes the full key, for example `NOVABANK_LLM`).

| Variable | Value | intake | document, policy, credit, compliance | decision | coordinator |
|---|---|---|---|---|---|
| `NOVABANK_LLM` | `bedrock` | yes | yes | yes | no |
| `NOVABANK_MODEL_ID` | `us.amazon.nova-lite-v1:0` | yes | yes | yes | no |
| `NOVABANK_TOOLS` | `gateway` | no | yes | yes | no |
| `NOVABANK_GATEWAY_URL` | your `GATEWAY_URL` (ends in `/mcp`) | no | yes | yes | no |
| `NOVABANK_GATEWAY_TARGET` | `novabank-tools` | no | yes | yes | no |
| `NOVABANK_GATEWAY_SECRET_ID` | `novabank/gateway` | no | yes | yes | no |
| `NOVABANK_GUARDRAIL_ID` | your `GUARDRAIL_ID` | yes | no | yes | no |
| `NOVABANK_GUARDRAIL_VERSION` | the number only, for example `1` | yes | no | yes | no |
| `NOVABANK_RUNTIME_ARNS` | the JSON in step 9b | no | no | no | yes |

So: intake has 5 variables, the four tool agents have 6, decision has 8, coordinator has 1. Extra variables do no harm, but fewer is easier to check. The Gateway URL box shows only the start of a long value. Click in it and press **End** to check that it ends in `/mcp`.

![A finished set of variables (credit; the table above is the reference)](images/runtime-env-vars-credit.png)

Each Runtime has its own code and its own role. A Runtime refuses requests for any other role: its `main.py` says which agent it is.

### 9b. The coordinator and the ARN list

1. For each of the six specialists: AgentCore console, **Agents**, click the runtime name, copy its **Agent runtime ARN**. Paste it into your notes next to its role name.
2. Build ONE line of JSON with the six ARNs. Role names are lowercase and exact. The coordinator is **not** in this one:

   ```
   {"intake":"arn:...","document":"arn:...","policy":"arn:...","credit":"arn:...","compliance":"arn:...","decision":"arn:..."}
   ```

3. Create the coordinator the same way (S3 URI `novabank-coordinator.zip`, role `novabank-coordinator-role`) with one environment variable: `NOVABANK_RUNTIME_ARNS` = the line above.
4. Copy the coordinator's ARN too. The **web app on the EC2 instance** (step 11) needs **seven** keys: these six plus `"coordinator"`. The coordinator Runtime has **six**. Mixing these up is the most common mistake, and the symptom is that every application says "the agents could not run".

Open a Runtime's page and look at its **Endpoints** tab (a `DEFAULT` endpoint exists) and its **Configuration** tab.

![A Runtime page](images/runtime-policy-page.png)

## 10. Test every agent (the test table)

Wait until each Runtime says **Active**. Open a Runtime page and click **Test agent** (top right).

![The Test agent page](images/test-agent-default.png)

On this page:

| Field | Action |
|---|---|
| Runtime agent | **Select the runtime named in the table row.** If it does not match the input, you get "this runtime hosts 'credit', not 'decision'" |
| Endpoint | Check that **DEFAULT** is selected |
| Session ID | Type `novabank-test-session-0001-abcdefgh` (it needs **33 or more characters**; the console fills a short one in after a run, so clear it and type this one). When you re-run after deploying new code, change `0001` to `0002`, `0003` and so on |
| Input | **Replace** the sample `{"prompt": ...}` with the Input from the table |
| Run | Click it. If the Output box is cut off, collapse the **Session shell** panel at the bottom or scroll the page |

![Pasting the Input](images/test-input-policy.png)

**Session ID for every test below. Copy it exactly:**

```
novabank-test-session-0001-abcdefgh
```

For each row: open that runtime, click **Test agent**, paste the Session ID above into **Session ID**, paste the row's Input JSON into the input box, click **Run**, and compare with "Expected result".

Run them in this order. Each row is one runtime.

| # | Runtime agent | Input | Expected result |
|---|---|---|---|
| 1 | `novabank_policy` | `{"role": "policy", "payload": {"product": "vehicle"}}` | Rules and a rate table, with `citations`. Some values may be text such as `"N/A"`. That is fine, the app cleans them |
| 2 | `novabank_document` | `{"role": "document", "payload": {"customer_id": "C-1001", "customer_name": "Maya Chen"}}` | `status` OK, `verified_income` 6200 |
| 3 | `novabank_credit` | `{"role": "credit", "payload": {"customer_id": "C-1001", "amount": 20000, "term_months": 48, "verified_income": 6200, "rules": {"min_score": 620, "rate_table": [{"min_score": 720, "rate": 6.9}, {"min_score": 660, "rate": 9.5}, {"min_score": 620, "rate": 12.9}]}}}` | score 742, rate 6.9, monthly payment about 478, DTI 15.0 |
| 4 | `novabank_compliance` | `{"role": "compliance", "payload": {"customer_id": "C-1001", "stated_income": 6200, "verified_income": 6200}}` | `flagged` false |
| 5 | `novabank_intake` | `{"role": "intake", "payload": {"message": "I want a 20000 car loan over 48 months, I earn 6200 a month, the car costs 26000", "customer_id": "C-1001"}}` | `status` READY with the application fields filled in |
| 6 | `novabank_decision` | The whole bundle in `docs/decision-test-input.json` (paste its entire contents) | `recommendation` APPROVE_RECOMMENDED |
| 7 | `novabank_coordinator` | `{"role": "coordinator", "payload": {"application_id": "A-TEST", "customer": {"id": "C-1001", "name": "Maya Chen"}, "application": {"product": "vehicle", "amount": 20000, "term_months": 48, "stated_income": 6200, "vehicle_price": 26000, "customer_id": "C-1001"}}}` | `recommendation` APPROVE_RECOMMENDED and a `trace` with every step of every agent |

The first call after idle can take a few seconds longer. Every output ends with `usage` (model calls, tool calls). Row 1 should show one tool call.

Proof that the tools reach the outside systems: after row 7, on the EC2 instance run `docker logs wiremock 2>&1 | tail -8`. The credit bureau, document and fraud requests arrive from the tools Lambda.

The same tests from CloudShell, through the API:

```bash
export NOVABANK_RUNTIME_ARNS='{"coordinator":"arn:...","intake":"arn:...","document":"arn:...","policy":"arn:...","credit":"arn:...","compliance":"arn:...","decision":"arn:..."}'
pip install --user boto3 && python3 scripts/smoke_aws.py
```

## 11. Connect the web app

On the EC2 instance (guide 03, step 9), edit `/etc/novabank.env`:

- Uncomment `NOVABANK_RUNTIME_ARNS` and paste the **seven**-key JSON (the six specialists plus `"coordinator"`).
- Uncomment `NOVABANK_MEMORY_ID` and paste your Memory ID.

Restart with `sudo systemctl restart novabank`. Run an application in the browser: every step now runs in its own Runtime.

Quick check that you have seven keys:

```bash
sudo grep NOVABANK_RUNTIME_ARNS /etc/novabank.env | grep -o '"[a-z]*":' | wc -l
```

It must print `7`.

## 12. Email notices to customers (SNS)

When an underwriter decides, the customer gets an email notice. In this lab all customer emails go to one mailbox you choose (yours), with the customer's name in the subject. The email never contains income, scores or ID details. Your email address is **not** in the code: you subscribe it yourself.

1. SNS console, **Topics**, **Create topic**. Select **Standard**. Type name `novabank-customer-notices`. Click **Create topic**. Copy the **ARN** into your notes.
2. On the topic page, **Create subscription**. Protocol: select **Email**. Endpoint: type your email address. Click **Create subscription**.
3. Open your mailbox, find the AWS message and click **Confirm subscription**. The subscription says **Confirmed** in the console.
4. The web app's role must be allowed to publish. The policy file `ops/iam/app-ec2-policy.json` now has a `CustomerNotices` statement. In IAM, open the role `novabank-app-role` from guide 03, open the inline policy `novabank-app`, **Edit**, paste the new file (replace `<ACCOUNT_ID>`, `<REGION>` and `<CODE_BUCKET>`), save.
5. On the EC2 instance, add one line to `/etc/novabank.env`, then restart:

   ```bash
   echo 'NOVABANK_CUSTOMER_TOPIC_ARN=arn:aws:sns:us-east-1:<ACCOUNT_ID>:novabank-customer-notices' | sudo tee -a /etc/novabank.env
   sudo systemctl restart novabank
   ```

Test it: sign in as a customer, apply, then sign in as the underwriter and approve. Within a minute the email arrives. If it does not, check the spam folder, then `sudo journalctl -u novabank | grep notice_failed`. A failed email never blocks the decision. Without the variable, the app only writes the notice to its log.

(SES is the upgrade for real per-customer addresses. It needs a verified domain, so it is in the paid course.)

## 13. Deploy new code, version and roll back (episode 10)

The route that works, in this order:

1. Change the code. For example one sentence in `novabank/agents/decision/spec.py`.
2. `./scripts/build.sh` and wait for every line to say **zip OK**.
3. Upload only the zip you changed, for example `aws s3 cp build/zips/novabank-decision.zip s3://$BUCKET/`. Compare with `aws s3 ls s3://$BUCKET/ --human-readable` (new time, same size as build).
4. AgentCore console, **Agents**, `novabank_decision`, **Update**. Change nothing. Click **Update runtime**.

   ![The Update runtime page](images/update-runtime-1-top.png)

5. Wait for the status to say **Active**.
6. Click **Test agent** and use a **new** Session ID (`...0002...`). The old session keeps running the old code until it idles out after 15 minutes.

The other six Runtimes are untouched. Every upload is also a version in S3, and every Update creates a new Runtime version, so you can go back.

**Do this by hand once, so you know what is happening. Then stop doing it by hand.** [Guide 10](10-cicd-github-actions.md) puts the same steps behind GitHub: tests first, your approval second, then the pipeline uploads only the zips that changed, updates only those Runtimes, and proves the result with one real application.

If you update an environment variable, the Update page keeps the other variables as they are:

![Advanced configurations on the Update page](images/update-runtime-4-advanced.png)

## 14. Traces (episode 6)

Built-in numbers for sessions, latency, tokens and errors appear in the CloudWatch **GenAI observability** page with no setup. For traces:

1. CloudWatch, **Application Signals**, **Transaction search**, **Enable Transaction Search**, tick **ingest spans as structured logs**, save. Once per account.
2. The zip already contains `aws-opentelemetry-distro`. AWS documents the entry point for tracing as the two-item list `["opentelemetry-instrument", "main.py"]`. If the console box takes only one value, change the entry point through the API.
3. On each Runtime, **Tracing**, **Edit**, **Enable**, **Save**.
4. Open `https://console.aws.amazon.com/bedrock-agentcore/observability`.

This step is not confirmed on a real account. Check it once before you record episode 6. The metrics and alarms in guide 05 do not depend on it.

## Troubleshooting

| What you see | Why | Fix |
|---|---|---|
| `AgentError: ... tools keep failing ... Last error: ...` | The agent could not use a tool. The text after "Last error" is the real reason | Run `check_gateway.py` and `check_tools.py` (step 8f). Fix what they report |
| Check step 3 says **HTTP 400 ... Unsupported protocol version** | Old code did not send the MCP version header | Use this repo's code. It sends `MCP-Protocol-Version: 2025-11-25` |
| Check step 2 says `invalid_client` | Wrong client ID or client secret in the secret | Re-copy both from the Cognito app client (step 8c) and update the secret |
| Check step 2 says `invalid_scope` | The scope text is wrong | It is `<resource server identifier>/<scope name>` (step 8c, item 4) |
| Check step 2 says HTTP 0 or 404 | The token URL is wrong | It is the **Domain** plus `/oauth2/token`, not the `cognito-idp...` address (step 8c, item 3) |
| Tools return `"found": false` for C-1001 | The Lambda cannot reach WireMock, or the URL has the wrong port | Lambda `NOVABANK_EXTERNAL_URL` must be `http://<private IP>:8080`. Check the security group rule for port 8080 (step 7) |
| Gateway page says **Targets (0)** | The target was not created | Targets, **Add**, repeat wizard step 3 |
| Access denied when the Gateway calls the Lambda | The Gateway role cannot invoke it | Step 8e |
| `AccessDenied ... bedrock:ApplyGuardrail` on intake or decision | The role has only `guardrail/*` | Add the `guardrail-profile/*` resource (step 4) |
| Every loan message is blocked or intake keeps asking the same question | The guardrail has a denied topic that applies to input | Step 5: set the topic's Input action to Disable, or delete it. Create a new version. Update `NOVABANK_GUARDRAIL_VERSION` on intake and decision |
| `NOVABANK_GUARDRAIL_VERSION` rejected | You typed `Version 1` or `1.0` | Type only the number, `1` |
| `AgentError: ... model did not return JSON` | The model answered in prose | The agent asks once more for JSON only. If it keeps happening, run the test again. Check the model ID is `us.amazon.nova-lite-v1:0` |
| `this runtime hosts 'credit', not 'decision'` | The **Runtime agent** dropdown does not match the input | Select the right runtime (step 10) |
| `Value at 'runtimeSessionId' ... length greater than or equal to 33` | The Session ID is too short | Type `novabank-test-session-0001-abcdefgh` |
| New code does not seem to run | The old session is still alive, or the Update was skipped | Step 13: Update runtime, wait for Active, new Session ID |
| Application says "the agents could not run ... 'coordinator'" | The EC2 `NOVABANK_RUNTIME_ARNS` has six keys | It needs seven (step 11) |
| No email arrives | Subscription not confirmed, spam folder, or the role cannot publish | Step 12, items 3 to 5 |
| `build.sh` says it needs Python 3.10 | CloudShell has Python 3.9 | `sudo dnf install -y python3.12 python3.12-pip` (step 2) |
| `build.sh`: No space left on device | CloudShell's home has about 1 GB | `rm -rf build ~/.cache/pip`, run again |

What the two most common errors look like in the Output box:

![tools keep failing](images/test-output-error.png)

![session ID too short](images/test-session-id-too-short.png)

## Clean up when you are done

AWS charges for very little here, but delete everything when the course is over. Order matters, because AWS refuses to delete something still in use (runtimes, then the Gateway target, then the Gateway, then the rest). The script does it in the right order and **only touches names that start with `novabank`**:

```bash
python3 scripts/cleanup.py --bucket $BUCKET --dry-run    # only lists what it would delete
python3 scripts/cleanup.py --bucket $BUCKET              # asks before each group
```

It deletes, one group at a time after asking: the 7 Runtimes, the Gateway and its target, Memory, the Lambda, the Guardrail, the Cognito pool (found through your secret) and the secret, the `novabank-*` IAM roles, the `novabank-*.zip` files in your bucket (and the bucket, only if it is then empty and you say yes), the SNS topics, the CloudWatch alarms and dashboards, the live-switch parameters, the EC2 instance and the `novabank-*` security groups.

Two things it does not touch: the Gateway's own service role (its name starts with `AmazonBedrockAgentCore...`, delete it in IAM if you made it for this course), and anything whose name does not start with `novabank`. If a group fails, wait a few minutes and run it again: some items only delete after another one is gone.
