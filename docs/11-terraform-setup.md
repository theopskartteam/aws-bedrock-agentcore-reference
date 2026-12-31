# Build the whole platform with Terraform (instead of clicking)

Guides 03, 04 and 05 built NovaBank by hand, so you know every part and why it exists. Now you build the **same** platform with code. One command creates what took you many pages of clicks, and one command removes it.

**Do the manual guides first.** Terraform only automates what you already understand. If you start here, a plan with 70 resources is a wall of words; after the manual guides each line in it is something you have already clicked.

## What Terraform is, and where it runs

| Question | Answer |
|---|---|
| What is it? | A program that reads files describing the resources you want (`infra/*.tf`), compares them with what exists, and makes the difference |
| Where does it run? | On the machine where you type the command (CloudShell in this guide). It calls the AWS APIs with your permissions. Nothing stays running |
| What is the state? | A file where Terraform remembers what it built. Lose it and Terraform no longer knows its own resources. In this guide it sits in CloudShell. In guide 12 it moves to S3 |
| Why use it? | The same files give the same platform every time (a second Region, a test copy, a rebuild after a mistake) and every change is reviewed as text before it happens |
| Without it? | You rebuild by clicking. It works, and it drifts: nobody remembers which box was ticked |

## The same platform, piece by piece

Every row is something you clicked before. The right column is where it lives now.

| You built by hand in... | Terraform resource | File |
|---|---|---|
| 03 step 1 and 2: role `novabank-app-role`, instance `novabank-app`, security group `novabank-ec2-sg` | `aws_iam_role.app`, `aws_instance.app`, `aws_security_group.app` | `app.tf` |
| 03 step 4 to 8: install, code, service, WireMock | `app_user_data.sh.tftpl` runs once at first boot | `app_user_data.sh.tftpl` |
| 04 step 3: S3 bucket with versioning and the zips | `aws_s3_bucket.code`, `aws_s3_object.code` | `main.tf` |
| 04 step 4: seven agent roles | `aws_iam_role.agent`, policies from `ops/iam/agent-*-policy.json` | `main.tf` |
| 04 step 5: guardrail `novabank-guardrail` | `aws_bedrock_guardrail.main`, `aws_bedrock_guardrail_version.main` | `main.tf` |
| 04 step 6: memory `novabank_chat` | `aws_bedrockagentcore_memory.chat` | `main.tf` |
| 04 step 7: Lambda `novabank-tools` and `novabank-tools-sg` | `aws_lambda_function.tools`, `aws_security_group.tools` | `main.tf`, `app.tf` |
| 04 step 8: gateway `novabank-gateway` and its tools | `aws_bedrockagentcore_gateway.tools`, `aws_bedrockagentcore_gateway_target.tools` | `main.tf` |
| 04 step 9: seven Runtimes | `aws_bedrockagentcore_agent_runtime.specialist` (6) and `.coordinator` | `main.tf` |
| 04 step 11: `/etc/novabank.env` with the seven ARNs | Written into the instance at first boot from the real outputs | `app.tf` |
| 04 step 12 and 05 step 1: SNS topics `novabank-customer-notices`, `novabank-ops` | `aws_sns_topic.customer`, `aws_sns_topic.ops` and the email subscriptions | `notify.tf` |
| 05 step 2: five alarms | `aws_cloudwatch_metric_alarm.this` (5) | `notify.tf` |
| 05 step 3: dashboard | `aws_cloudwatch_dashboard.main`, from the same `ops/dashboard.json` | `main.tf` |
| 05 live switches | `aws_ssm_parameter.control` (4) | `controls.tf` |
| Budget alert | `aws_budgets_budget.monthly` | `main.tf` |

### Four honest differences

1. **The Gateway login.** The console guide uses a Cognito login and a secret (`novabank/gateway`) so you can see how a token works. Terraform uses **IAM sign-in** (`authorizer_type = AWS_IAM`): each agent role gets `bedrock-agentcore:InvokeGateway` and signs its calls. No secret, nothing to rotate. This is why `check_tools.py` is skipped in this lane (it reads the Cognito secret) and the smoke test sends a real application instead.
2. **The web app changes without replacing the instance.** The instance reads its code and settings **once**, at first boot. Later code releases come from the pipeline (guide 12). To change the settings file on purpose: `terraform apply -replace=aws_instance.app`. This is the "replace, don't repair" habit.
3. **A fixed public address.** The console instance got a random public IP. Here it gets an Elastic IP so the address survives a restart.
4. **The guardrail tier.** The console script (`scripts/create_guardrail.py`) asks for the newer STANDARD tier and falls back to CLASSIC. Terraform uses CLASSIC, the default. Both block the same prompt attacks for this lab.

## Before you start

1. **Remove the console stack.** Terraform builds resources with the **same names** (`novabank-tools`, `novabank_intake`, `novabank-gateway`...). AWS refuses two of the same name. Terraform does not adopt things you clicked. In CloudShell:

   ```bash
   python3 scripts/cleanup.py --bucket <CODE_BUCKET> --dry-run     # read the list
   python3 scripts/cleanup.py --bucket <CODE_BUCKET>               # it asks before each group
   ```

   (A second AWS account avoids this step. So does importing resources with `terraform import`; that is a paid-course topic.)
2. **Install Terraform** in CloudShell: `./scripts/install-terraform.sh`, then `terraform version`. It must say `1.10` or higher.
3. **Find your own IP address.** Open https://checkip.amazonaws.com. Write it down with `/32` added, for example `203.0.113.7/32`. Only this address will be allowed to open the web app.
4. **Bedrock model access.** Look at the model page once (guide 04, step 1), as you did for the console stack.

## Step 1. Build the files Terraform uploads

Terraform uploads the zips to S3 and starts the Runtimes from them. It does not build code, so you do that first:

```bash
python3 scripts/gen_tools_json.py
./scripts/build.sh
python3 scripts/pack.py app build/app/novabank-app.zip
ls -la build/zips build/app
```

You must see eight zips in `build/zips` and `novabank-app.zip` in `build/app`. If `terraform plan` later says `no such file or directory` for a zip, this step was skipped.

## Step 2. Give Terraform its two settings

Create `infra/terraform.tfvars` (git ignores this file):

```bash
cat > infra/terraform.tfvars <<'EOF'
my_ip_cidr            = "203.0.113.7/32"          # your address from "Before you start", with /32
alert_email           = "you@example.com"         # alarms and budget alerts go here
customer_notice_email = "you@example.com"         # decision emails go here (same address is fine)
EOF
```

Replace the three values. Everything else has a safe default. The table below lists **every** setting, so nothing is a surprise:

| Setting | Default | What it does |
|---|---|---|
| `my_ip_cidr` | none, you must set it | The only address allowed on port 8000. `0.0.0.0/0` is refused on purpose |
| `alert_email` | empty | Email for the five alarms and the budget alert. Empty skips them |
| `customer_notice_email` | empty | Email that receives the decision notices. Empty means notices only go to the app log |
| `region` | `us-east-1` | Where everything is built |
| `name` | `novabank` | Prefix of every resource. Leave it; the dashboard and policy files assume it |
| `model_id` | `us.amazon.nova-lite-v1:0` | The model the agents call |
| `instance_type` | `t3.small` | Size of the web app instance |
| `monthly_budget_usd` | `50` | Budget alert at 80% of this |
| `max_apps_per_hour` | `10` | Starting value of the per-customer limit. An operator changes it live afterwards |
| `latency_alarm_ms` | `20000` | Latency alarm. Measure your normal first (guide 05), then set about twice that |
| `token_alarm` | `12000` | Token alarm. Set about 1.5 times your normal |

## Step 3. Format, initialize, check

```bash
cd infra
terraform fmt -recursive
terraform init
terraform validate

Note - If you face this error on your cloud shell 

infra $ 
infra $ terraform init
Initializing the backend...

Initializing provider plugins...
- Reusing version 6.75.0 of hashicorp/aws from the dependency lock file
- Installing hashicorp/aws v6.75.0...
╷
│ Error: Failed to install provider
│ 
│ Error while installing hashicorp/aws v6.75.0: write .terraform/providers/registry.terraform.io/hashicorp/aws/6.75.0/linux_amd64/terraform-provider-aws_v6.75.0_x5: no space left on device
╵
infra $ 

Fix - 

cat >> ~/.bashrc <<'EOF'
export TF_DATA_DIR=/tmp/tfdata TF_PLUGIN_CACHE_DIR=/tmp/tfcache
mkdir -p $TF_DATA_DIR $TF_PLUGIN_CACHE_DIR
EOF
source ~/.bashrc

```

| Command | What it does | A good result |
|---|---|---|
| `terraform fmt -recursive` | Tidies the layout of the `.tf` files. The pipeline later refuses unformatted files | Prints the names of files it changed, or nothing |
| `terraform init` | Downloads the AWS provider (the part that talks to AWS) | `Terraform has been successfully initialized!` |
| `terraform validate` | Checks the files agree with each other | `Success! The configuration is valid.` |

If `validate` complains about an unknown argument or attribute, copy the whole message to me. These files were checked for consistency, but I could not run Terraform here, and a provider can name a field differently than I expect.

## Step 4. Read the plan

```bash
terraform plan
OR

terraform plan -var-file=terraform.tfvars -out=tfplan 2>&1 | tee ~/tf-4-plan.log
```

The plan is the list of everything Terraform would do, and nothing has happened yet. Read it from the bottom: the last line says `Plan: NN to add, 0 to change, 0 to destroy.` On a fresh account `to destroy` must be `0`. Scroll up and find five things you recognise: `aws_instance.app`, `aws_lambda_function.tools`, `aws_bedrockagentcore_gateway.tools`, `aws_bedrockagentcore_agent_runtime.specialist["intake"]`, and `aws_cloudwatch_metric_alarm.this["heartbeat-missing"]`.

A `+` is create, `~` is change, `-` is destroy, `-/+` is replace. The habit this teaches: **never apply a plan you have not read.**

## Step 5. Apply

```bash
terraform apply
OR

terraform apply tfplan 2>&1 | tee ~/tf-5-apply.log
```

It prints the plan again and asks `Do you want to perform these actions?` Type `yes`. It takes about 10 to 15 minutes; the Runtimes take the longest. When it ends it prints the outputs, among them `app_url`.

Now do the two things Terraform cannot do for you:

1. **Confirm the emails.** AWS sends one mail per subscription (alarms, and customer notices). Click **Confirm subscription** in each. Until you do, nothing is delivered.
2. **Wait 3 more minutes** the first time. The instance is still running its first-boot script (installing Python and Docker, starting the app). Follow it if you are curious: Session Manager shell on `novabank-app`, then `sudo tail -f /var/log/cloud-init-output.log`.

## Step 6. Check it works

| Check | How | What you see |
|---|---|---|
| The app answers | Open `app_url` in your browser | The NovaBank sign-in page. From any other network it does not load |
| Applications work | Sign in as Maya, click **Clean vehicle loan** | A step tracker that reaches **Banker review** |
| Customer email | Sign in as Dana, approve it | An email arrives |
| Alarms exist | CloudWatch, **Alarms** | Five `novabank-` alarms. `heartbeat-missing` is `OK` after a few minutes. The others say `OK` or `Insufficient data` |
| Dashboard | CloudWatch, **Dashboards**, `novabank` | The same dashboard as guide 05, with data after your first application |
| Everything agrees | `terraform plan` again | `No changes. Your infrastructure matches the configuration.` This is the proof that code and AWS agree |

## Step 7. Change something, see Terraform fix it

This is the lesson that makes people use Terraform.

1. In the EC2 console, open the security group `novabank-ec2-sg` and **delete the inbound rule for port 8000**. The app is now unreachable.
2. In CloudShell run `terraform plan`. It shows `+ aws_vpc_security_group_ingress_rule.app_web`: Terraform noticed the change nobody told it about (this is called **drift**).
3. Run `terraform apply`, type `yes`. The app opens again.

Compare with the console world: nobody would have noticed the missing rule until a customer complained.

## Step 8. Destroy when you are done

```bash
terraform destroy
```

Type `yes`. It removes everything it built, including the bucket and its zips (`force_destroy` is on). The SNS subscriptions you confirmed go with the topics. It takes a few minutes. Cost while it ran is the instance, the Runtimes and the Elastic IP; the budget alert (`monthly_budget_usd`) watches it.

## When something goes wrong

| Message | What it means | Fix |
|---|---|---|
| `my_ip_cidr: Give one address with /32` | You wrote `0.0.0.0/0` or no `/32` | Use your own address plus `/32` |
| `no such file or directory ... novabank-intake.zip` | Step 1 skipped | Run step 1 again, from the repo folder |
| `... already exists` / `ConflictException` | A console resource has the same name | Run `scripts/cleanup.py` (Before you start, 1) |
| `AccessDenied` on a `bedrock-agentcore` call | Your CloudShell identity cannot create AgentCore resources | Use an identity with AgentCore permissions (the same one that did guide 04) |
| `An argument named "..." is not expected here` | The AWS provider names a field differently | Copy the message to me. Also check `terraform version` and `terraform providers` |
| Plan wants to **replace** `aws_instance.app` | You changed the network, image or role; the instance can only be rebuilt | Read the line that says `# forces replacement`. If you did not mean it, undo your change |
| The app opens but applications fail | The Runtimes were still starting, or the agents cannot call the Gateway | Wait 2 minutes. Then `journalctl -u novabank -n 50` on the instance, and the agent log in CloudWatch Logs (guide 05, "Where each kind of evidence lives") |
| No emails | The confirm link was not clicked, or the email variable was empty | SNS console, **Subscriptions**: status must be **Confirmed** |

## Next

Guide 12 moves the state to S3 and puts this Terraform behind the GitHub pipeline: plan on every pull request, apply after you approve.
