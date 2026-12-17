# CI/CD for Terraform: plan on every pull request, apply after you approve

In guide 11 you ran `terraform plan` and `terraform apply` from CloudShell. That works for one person on one day. It fails the moment two people change infrastructure, or you forget which laptop holds the state, or someone applies a change nobody read. This guide moves all three jobs to GitHub:

| Job | Before (guide 11) | Now |
|---|---|---|
| Where the **state** lives | A file in CloudShell | An S3 bucket, with a lock so two applies cannot collide |
| Who **reads the plan** | You, if you remember | Everyone, on the pull request, before the merge |
| Who **applies** | Whoever has a terminal | The pipeline, only after you click **Approve**, and only the exact plan that was shown |

**Do guides 10 and 11 first.** Guide 10 explains the pipeline, the `production` approval gate and the GitHub variables; this guide only adds the Terraform lane.

## How it flows

```
 pull request ──▶ tests + build ──▶ terraform fmt / validate / PLAN  ──▶ plan shown on the run page
                                                                          (you read it, then merge)
 merge to main ─▶ tests + build ──▶ PLAN again ──▶ WAIT: you click Approve ──▶ APPLY that same plan
                                                                          ──▶ ship the web app, smoke test
```

**Where each thing runs.** The plan and apply run on a temporary GitHub machine. They reach AWS through the role `novabank-github-terraform` (no stored keys; same sign-in idea as guide 10). The state sits in the S3 bucket `novabank-tfstate-<ACCOUNT_ID>-us-east-1`.

**Why apply the saved plan, not "apply" again?** Between the plan you read and an apply that plans again, someone could change the code. Applying the saved file means you approve exactly what you saw.

**Why still run `ci_deploy.py` afterwards?** Terraform builds infrastructure and the agents. The web app **code** changes without replacing the instance, so the same release script from guide 10 ships it through Systems Manager, then the smoke test sends one real application through the agents.

## Console lane versus Terraform lane

| | Console lane (guide 10) | Terraform lane (this guide) |
|---|---|---|
| You built the stack by | Clicking (guides 03 to 05) | Terraform (guide 11) |
| The pipeline changes | Code only: zips, Lambda, Runtimes, web app | **Everything**: code and infrastructure |
| AWS role | `novabank-github-deploy`: small, can only update | `novabank-github-terraform`: wide, because it creates things (limited to `novabank*` names) |
| Agent updates | `ci_deploy.py` calls `update-agent-runtime` | Terraform sees a new zip version in S3 and updates the Runtime |
| Rollback | Revert a commit, or run an older commit | The same: Terraform moves infrastructure back to the older code |
| The GitHub variable `DEPLOY_MODE` | `console` | `terraform` |

Use **one** lane per stack. If both lanes changed the same Runtimes they would keep undoing each other.

## Step 1. Build the one-time foundations (by hand, from CloudShell)

**What it is.** A small Terraform folder, `infra/bootstrap/`, that creates three things: the state bucket, GitHub as a trusted sign-in (skipped if you did guide 10 step 2), and the role `novabank-github-terraform`. **Why by hand.** The pipeline cannot create its own keys and its own state bucket before it exists; something has to start the chain. **Why separate.** Its state stays in this folder on purpose: it is tiny and the pipeline must not be able to change its own permissions.

In CloudShell, in the `novabank` folder:

```bash
cd infra/bootstrap
terraform init
terraform apply -var github_owner=<GITHUB_OWNER> -var github_repo=novabank
```

If you did guide 10 step 2 (the identity provider already exists), add `-var create_oidc_provider=false` to the apply line, otherwise AWS says the provider already exists. Type `yes`. It prints two outputs:

| Output | What it is | Used as |
|---|---|---|
| `AWS_ROLE_ARN` | The ARN of `novabank-github-terraform` | GitHub variable `AWS_ROLE_ARN` |
| `TF_STATE_BUCKET` | `novabank-tfstate-<ACCOUNT_ID>-us-east-1` | GitHub variable `TF_STATE_BUCKET` |

Copy both into your notes.

Read what you created: IAM, **Roles**, `novabank-github-terraform`, **Trust relationships**. Three allowed situations, all for your repository only: a pull request, the `main` branch, and the `production` environment.

## Step 2. Move the state from CloudShell to S3

Still in CloudShell:

```bash
cd ..    # now in infra/
cat > backend_override.tf <<'EOF'
terraform {
  backend "s3" {
    bucket       = "<TF_STATE_BUCKET>"
    key          = "novabank/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}
EOF
terraform init -migrate-state
```

Replace `<TF_STATE_BUCKET>`. Terraform asks `Do you want to copy existing state to the new backend?` Type `yes`. Check:

```bash
terraform plan
```

It must say `No changes.` The state now lives in S3 (S3 console, the bucket, `novabank/terraform.tfstate`; **Versions** shows its history). `use_lockfile = true` makes Terraform write a lock object beside it while it works, so two runs cannot apply at once. The file `backend_override.tf` is git-ignored: the pipeline writes its own copy.

## Step 3. Pin the provider version

```bash
terraform providers lock -platform=linux_amd64 -platform=linux_arm64
```

This writes `infra/.terraform.lock.hcl`. **Commit it.** Why: the plan job and the apply job run on different machines minutes apart. Without a lock file each could download a different provider version, and Terraform refuses to apply a plan made by another version.

## Step 4. Commit and push

```bash
cd ..
git add infra .gitignore
git status --short
git commit -m "Terraform lane: S3 state, lock file, bootstrap"
git push
```

`git status` must show **no** `terraform.tfvars` and **no** `backend_override.tf`. (They hold your email and your IP; the `.gitignore` hides them.)

## Step 5. GitHub: set the variables for this lane

**Settings**, **Secrets and variables**, **Actions**, **Variables**. You did the first four in guide 10. For each: **New repository variable** (or the pencil icon to edit), type **Name** and **Value**, click **Add variable** (or **Update variable**).

| Name | Action | Value and why |
|---|---|---|
| `DEPLOY_MODE` | Edit | Change `console` to `terraform`. This switches lanes |
| `AWS_ROLE_ARN` | Edit | The `AWS_ROLE_ARN` output of step 1 (the Terraform role, no longer `novabank-github-deploy`) |
| `AWS_REGION` | Check | `us-east-1` (already there) |
| `TF_STATE_BUCKET` | New | The `TF_STATE_BUCKET` output of step 1. Tells the pipeline where the state is |
| `MY_IP_CIDR` | New | Your address with `/32`, as in `terraform.tfvars`. Only this address may open the app |
| `ALERT_EMAIL` | New | Email for alarms and budget alerts |
| `CUSTOMER_NOTICE_EMAIL` | New | Email that receives decision notices. Type the same address if you like |
| `CODE_BUCKET`, `APP_INSTANCE_ID` | Skip | Only the console lane uses them. The Terraform lane reads both from Terraform's outputs |

**Settings**, **Environments**, `production` must exist with you as **Required reviewer** (guide 10, step 5a). Without it the apply would not wait for you.

The pipeline hides the three personal values: they are marked `sensitive` in `variables.tf`, so the plan prints `(sensitive value)` and a public log shows no email and no IP address.

## Step 6. Your first run: a plan that changes nothing

1. **Actions**, **Pipeline**, **Run workflow**, branch `main`, **Run workflow**.
2. `ci` runs, then **Terraform plan**. Open the run, then the **Summary** tab. The plan is at the bottom. It must say `No changes.` (Your infrastructure already matches.)
3. **Terraform apply** waits for you. Click **Review deployments**, tick **production**, **Approve and deploy**. It applies the empty plan, then **Ship the web app and run the smoke test**: `unchanged`, `web app already on this release`, `smoke test passed`.

A pipeline that produces `No changes` on a settled stack is the proof that guide 11 and the pipeline agree.

## Step 7. Change infrastructure through a pull request

1. In `infra/variables.tf` change `default = 20000` under `latency_alarm_ms` to `15000`. Commit it to a **new branch**, open a pull request.
2. The pull request runs `ci` and **Terraform plan**. Open the run summary: exactly one change, `~ aws_cloudwatch_metric_alarm.this["latency-high"]`, `threshold: 20000 -> 15000`. (Click **Details** next to the check, then **Summary**.)
3. Merge. The pipeline plans again and **waits**. Approve. The alarm changes. Open CloudWatch, **Alarms**, `novabank-latency-high`: threshold `15000`.

The reviewer saw the effect of the change, not only the lines of code. That is the whole point.

## Step 8. See drift and see the pipeline undo it

1. In the console, open the alarm `novabank-latency-high`, **Edit**, set the threshold to `99999`, save.
2. **Actions**, **Pipeline**, **Run workflow**. The plan now shows `~ threshold: 99999 -> 15000`: Terraform found a change nobody told it about.
3. Approve. The console edit is undone.

Lesson: in a Terraform-managed stack the **code** is the truth. A change in the console is either a mistake or an emergency, and an emergency change must be copied back into the code, or the next run erases it. (The live switches `workflow_enabled` and the others are the exception: Terraform ignores their values on purpose, so an operator can flip them in an emergency.)

## Step 9. Roll back

- **Normal:** Revert the pull request on GitHub and merge the revert. The next plan shows the old values coming back. Approve.
- **Emergency:** **Actions**, **Pipeline**, **Run workflow**, in **Commit or tag** type the last good commit. The pipeline checks it out, plans, and waits for your approval.

Terraform rolls back **infrastructure**. It does not roll back **data**: the SQLite database on the instance keeps what customers did. That is why the paid course moves it to a managed database.

## What the pipeline never does

| It never | How you know |
|---|---|
| Destroys the stack | There is no destroy step. To tear down: CloudShell, `cd infra`, `terraform destroy` (state is in S3, so the same `backend_override.tf` works), then `cd bootstrap`, `terraform destroy` |
| Applies without you | Both deploy jobs name `environment: production` |
| Uses stored AWS keys | `grep -r "secrets\." .github` finds nothing, and a test enforces it |
| Applies a plan nobody read | It applies the saved file from the plan job of the same run |

## When something goes wrong

| Message | What it means | Fix |
|---|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The role trusts only your repo in three situations; yours does not match | Check `<GITHUB_OWNER>` and the repository name you gave in step 1. A repository rename needs `terraform apply` in `infra/bootstrap` again |
| `Error acquiring the state lock` | A run was cancelled and left the lock | S3 bucket, delete the object `novabank/terraform.tfstate.tflock`, run again |
| `Backend configuration changed` | `backend_override.tf` in CloudShell and the state bucket disagree | Run `terraform init -reconfigure` in `infra/` |
| `Failed to query available provider packages` or `locked provider ... does not match` | The lock file is missing or old | Step 3, commit the lock file |
| `Saved plan is stale` | `main` moved between plan and apply | Run the pipeline again. It plans again |
| `terraform fmt -check` fails | A `.tf` file is not tidy | `terraform fmt -recursive` in `infra/`, commit |
| `no such file ... build/zips/...` | The build artifact was not downloaded | Check that the `ci` job succeeded |
| Smoke test: `InvalidInstanceId` for minutes after a first apply | A new instance takes a few minutes to appear in Systems Manager | The script waits up to 5 minutes. Run the job again after that |

## Make it stronger (what you would do in a real company)

| Weakness today | Better |
|---|---|
| One role plans and applies | Two roles: a read-only one for pull requests, a write one only for the approved `production` environment |
| The role is wide (`ec2:*`, `s3:*`, ...) on `*` | A separate AWS account for this stack, a permissions boundary, and policies generated from `terraform plan` |
| One reviewer, you | **Prevent self-review** ticked, two reviewers, a CODEOWNERS file for `infra/` |
| No security scan of the Terraform | Add `tfsec` or `checkov` as a step in `ci.yml` |
| Actions pinned to `@v4` | Pin to the full commit hash and let Dependabot update them |
| State bucket in the same account | A separate account, MFA delete, replication to a second Region |

## Next

You now have the whole loop: **code**, **tests**, **plan**, **approval**, **apply**, **smoke test**, **monitoring**, **rollback**. Everything in the paid course builds on it.
