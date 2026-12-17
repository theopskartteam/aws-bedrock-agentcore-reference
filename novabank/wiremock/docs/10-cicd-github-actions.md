# CI/CD with GitHub Actions (for the stack you built in the console)

In guide 04, step 13, you shipped a change by hand: build, upload, click **Update runtime**, wait, test. Seven agents, one Lambda and a web app means a lot of clicking, and one forgotten click means production runs old code and nobody knows. In this guide a machine does it the same way every time, and you only press **Approve**.

You do this guide **after** guides 03 to 05 work. Everything here changes only what you already built. You will not create any new AWS resource except one sign-in provider and one role.

## What CI/CD means here

| Word | What it means in NovaBank | When it runs |
|---|---|---|
| **CI** (continuous integration) | Run all the tests, build the 8 zips. If anything fails, stop. | On every pull request, and on every merge to `main` |
| **CD** (continuous delivery) | Wait for your **Approve**, then update the tools Lambda, the 7 agents and the web app, then send one real application through to prove it works | After a merge to `main` |

**Where it runs.** On a temporary Linux machine that GitHub starts for each run (a "runner"). It lives for a few minutes and then it is deleted. Nothing runs on your laptop, and nothing new runs on your EC2 instance except one short script.

**Why.** Before: you might forget to upload one zip, or test with an old build. After: the same steps, in the same order, with a record of who approved what and when. Without CI/CD, your release process lives in your head.

## How the pieces connect

```
 you push a change ──▶ GitHub (your repo)
                          │  Pull request: tests + build  (red X blocks the merge)
                          ▼  merge to main
                    GitHub runner (temporary machine)
                          │  1. tests  2. build 8 zips + web app release
                          │  3. WAIT: you click Approve  (environment "production")
                          │  4. prove who it is to AWS with a short-lived token (no stored keys)
                          ▼
                    AWS role  novabank-github-deploy
                          │  S3: upload zips            Lambda: novabank-tools
                          │  AgentCore: 7 Runtimes       Systems Manager: run the release script on novabank-app
                          ▼
                    smoke test: check the tools, send one application through the agents
```

**No AWS keys are stored in GitHub.** GitHub proves who it is to AWS with a signed token (OpenID Connect). AWS checks that the token comes from **your** repository and the approved `production` environment, and hands out credentials that last about an hour. A leaked workflow file cannot leak a key that does not exist.

## Before you start

Write these in your notes file. Each has the exact place to find it.

| Name in these steps | What it is | Where to find it |
|---|---|---|
| `<ACCOUNT_ID>` | Your 12-digit AWS account number | AWS console, top right menu |
| `<CODE_BUCKET>` | The S3 bucket from guide 04, step 3 | S3 console, **Buckets** |
| `<INSTANCE_ID>` | Instance id of `novabank-app`, looks like `i-0123456789abcdef0` | EC2 console, **Instances**, the **Instance ID** column |
| `<GITHUB_OWNER>` | Your GitHub user or organization name | The first part of your repo address, `github.com/<GITHUB_OWNER>/novabank` |

You also need: a GitHub account, and the repo checked out in CloudShell (you did that for guide 04).

> **Public or private repository?** Choose **Public**. The repo holds only synthetic data and no secrets (the next steps keep it that way). On the free GitHub plan, the approval button (**Required reviewers**) works only in public repositories. A private repository on the free plan still runs the pipeline, but it deploys without waiting for you. Everything else in this guide is the same.

## Step 1. Put the code on GitHub

1. Open https://github.com/new. Fill the page like this:

   | Field | Action |
   |---|---|
   | Owner | Check that your own user is selected (it is the default) |
   | Repository name | Type `novabank` |
   | Description | Type `NovaBank LoanAssist: a loan chatbot built on AWS AgentCore` (optional, helps people find it) |
   | Public / Private | Select **Public** (reason in the box above) |
   | Add a README file | Skip. Do **not** tick it. Your folder already has a README, and a second one makes the first push fail |
   | Add .gitignore | Select **No .gitignore**. The repo already has one that keeps zips, secrets and Terraform state out of GitHub |
   | Choose a license | Skip (optional) |

   Click **Create repository**.

   <!-- screenshot: github-new-repo.png -->

2. In CloudShell, inside the `novabank` folder, run these lines. Replace `<GITHUB_OWNER>`.

   ```bash
   git init -b main
   git add .
   git status --short | head -30
   ```

   Look at the list. It must **not** contain any `.zip`, `.env` or `notes.txt`. If it does, stop and tell me; the `.gitignore` is supposed to hide them.

   ```bash
   git commit -m "NovaBank LoanAssist"
   git remote add origin https://github.com/<GITHUB_OWNER>/novabank.git
   git push -u origin main
   ```

   Git asks for your GitHub user name and a **personal access token** (not your password). Create one at GitHub, **Settings**, **Developer settings**, **Personal access tokens**, **Tokens (classic)**, **Generate new token (classic)**: Note `novabank push`, Expiration `7 days`, tick **repo** and **workflow**, click **Generate token**, copy it, paste it when git asks. (The **workflow** box is needed because you are pushing files under `.github/workflows/`.) Never put this token in a file.

3. Open `https://github.com/<GITHUB_OWNER>/novabank/actions`. You will see nothing yet, or a run of **Pipeline** that finished quickly. Both are fine: `DEPLOY_MODE` is not set, so the pipeline only tests and builds. That is the safe default.

4. Turn on the secret scanner: **Settings**, **Advanced Security** (older layout: **Code security**), then **Secret scanning**: click **Enable**; **Push protection**: click **Enable**. Reason: GitHub then refuses a push that contains an AWS key, which is the most common way keys leak.

## Step 2. Let GitHub sign in to AWS (the identity provider)

**What it is.** A one-time entry in your AWS account that says "I trust sign-in tokens issued by GitHub Actions". **Where it lives.** IAM, **Identity providers**. **Why.** It replaces stored access keys. **Without it** the pipeline would need an access key saved in GitHub, which is exactly what you must avoid.

IAM console, **Identity providers**, **Add provider**:

| Field | Action |
|---|---|
| Provider type | Select **OpenID Connect** |
| Provider URL | Type `https://token.actions.githubusercontent.com` |
| Audience | Type `sts.amazonaws.com` (this says the token is meant for AWS) |
| Add tags | Skip (optional) |

If the page shows a **Get thumbprint** button, click it once. Click **Add provider**.

<!-- screenshot: iam-add-oidc-provider.png -->

Check: the list now shows `token.actions.githubusercontent.com`. An account can have **only one** of these. If AWS says it already exists, someone already added it. Skip this step.

## Step 3. Create the role the pipeline uses: `novabank-github-deploy`

**What it is.** An IAM role. **Where it lives.** IAM, **Roles**. **Why.** It is the only thing the pipeline can become in AWS, and its permissions are small: write the zips to `<CODE_BUCKET>`, update `novabank-tools`, update the `novabank_*` Runtimes, and run scripts on `novabank-app`. It cannot create users, delete anything, or touch any other server.

First print the two JSON files with your values filled in. In CloudShell, in the `novabank` folder:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
OWNER=<GITHUB_OWNER>
BUCKET=<CODE_BUCKET>
INSTANCE=<INSTANCE_ID>
sed "s/<ACCOUNT_ID>/$ACCOUNT/g;s/<GITHUB_OWNER>/$OWNER/g;s/<GITHUB_REPO>/novabank/g" ops/iam/trust-github.json
sed "s/<ACCOUNT_ID>/$ACCOUNT/g;s/<REGION>/us-east-1/g;s/<CODE_BUCKET>/$BUCKET/g;s/<INSTANCE_ID>/$INSTANCE/g" ops/iam/github-deploy-policy.json
```

The first block printed is the **trust policy**: read it. It says only this repository, running in the `production` environment, may become the role. The second is the **permissions**: read every `Sid`; each one is one thing the pipeline does.

IAM console, **Roles**, **Create role**:

| Page and field | Action |
|---|---|
| Trusted entity type | Select **Custom trust policy** |
| Custom trust policy editor | Delete what is there. Paste the first JSON block (the one with `Federated`). Click **Next** |
| Add permissions | Skip (select nothing). Click **Next**. You add the permissions in a moment |
| Role name | Type `novabank-github-deploy` |
| Description | Type `Lets the GitHub pipeline deploy NovaBank` (optional, but you will thank yourself in 6 months) |
| Step 1 and Step 2 panels | Skip, they only show what you pasted |
| Add tags | Skip (optional) |

Click **Create role**. Then:

1. Open the role `novabank-github-deploy`, **Permissions** tab, **Add permissions**, **Create inline policy**, **JSON** tab.
2. Delete what is there and paste the **second** JSON block (the one with `ZipsInTheCodeBucket`). Click **Next**.
3. **Policy name**: type `deploy-novabank`. Click **Create policy**.
4. At the top of the role page, click the copy icon next to **ARN**. Paste it into your notes as `AWS_ROLE_ARN`.

<!-- screenshot: iam-role-github-deploy.png -->

## Step 4. Let the web app instance read its releases

**What it is.** One extra statement, `ReadWebAppReleases`, in the inline policy `novabank-app` of the role `novabank-app-role`. **Why.** The release script that Systems Manager runs on `novabank-app` downloads the new web app from the S3 bucket **using this role**. **Without it** the script stops with `AccessDenied` on `app/novabank-app.zip`.

In CloudShell print the new policy (the file already has the statement):

```bash
sed "s/<ACCOUNT_ID>/$ACCOUNT/g;s/<REGION>/us-east-1/g;s/<CODE_BUCKET>/$BUCKET/g" ops/iam/app-ec2-policy.json
```

IAM console, **Roles**, `novabank-app-role`, **Permissions**, the policy `novabank-app`, **Edit**, **JSON** tab. Replace everything with the printed JSON. Click **Next**, then **Save changes**.

Check that the role also lists **AmazonSSMManagedInstanceCore** under its permissions (you added it in guide 03, step 1). That is what lets Systems Manager reach the instance. To double-check, open Systems Manager, **Fleet Manager**: `novabank-app` must be listed with **Ping status** `Online`.

## Step 5. GitHub settings: the approval gate and the variables

**Variables, not secrets.** Everything you add below is a name or an address, never a password. That is why the repo can be public.

### 5a. The environment `production` (the Approve button)

**What it is.** A named gate in GitHub. **Why.** The deploy jobs say `environment: production`, so GitHub pauses them until a named person approves. **Without it** every merge deploys by itself.

GitHub repo, **Settings**, **Environments**, **New environment**:

| Field | Action |
|---|---|
| Name | Type `production` (the pipeline file uses exactly this word) |

Click **Configure environment**. Then:

| Field | Action |
|---|---|
| Required reviewers | Select (tick) it, type your GitHub user name in the box, pick yourself from the list |
| Prevent self-review | Skip (leave it unticked). You are the only person here. In a team, tick it so nobody approves their own change |
| Wait timer | Skip (optional) |
| Allow administrators to bypass configured protection rules | Skip (leave the default) |
| Deployment branches and tags | Select **Selected branches and tags**, click **Add deployment branch or tag rule**, type `main`, click **Add rule**. Reason: a branch nobody reviewed cannot deploy |
| Environment secrets | Skip. You store no secrets on purpose |
| Environment variables | Skip. You use repository variables, next |

Click **Save protection rules**.

<!-- screenshot: github-environment-production.png -->

### 5b. The repository variables

**Settings**, **Secrets and variables**, **Actions**, the **Variables** tab, **New repository variable**. For each row: type the **Name**, type the **Value**, click **Add variable**.

| Name | Value | Where it comes from, and why the pipeline needs it |
|---|---|---|
| `DEPLOY_MODE` | `console` | Picks the lane of the pipeline for the stack you built by hand. With it unset the pipeline only tests and builds |
| `AWS_REGION` | `us-east-1` | The Region of everything |
| `AWS_ROLE_ARN` | The ARN you copied in step 3 | The role the pipeline becomes. It is not a secret, only the name of a door |
| `CODE_BUCKET` | `<CODE_BUCKET>` | Where the zips go |
| `APP_INSTANCE_ID` | `<INSTANCE_ID>` | Which server gets the web app release |

Do **not** add `MY_IP_CIDR`, `ALERT_EMAIL`, `CUSTOMER_NOTICE_EMAIL` or `TF_STATE_BUCKET`. Those belong to the Terraform lane (guide 12).

<!-- screenshot: github-variables.png -->

## Step 6. Protect `main` (so nobody skips the tests)

**Settings**, **Rules**, **Rulesets**, **New ruleset**, **New branch ruleset**:

| Field | Action |
|---|---|
| Ruleset Name | Type `main` |
| Enforcement status | Select **Active** |
| Target branches | Click **Add target**, **Include default branch** |
| Restrict deletions | Check that it is selected (it is the default) |
| Block force pushes | Check that it is selected (it is the default) |
| Require a pull request before merging | Select it. Leave **Required approvals** at `0` (you are alone; with a team set `1`) |
| Require status checks to pass | Select it. Click **Add checks**, type `Run the tests`, pick it, then add `Build the zips` the same way. If a name is not offered, run the pipeline once (step 7) and come back; GitHub lists only checks it has seen |
| Everything else | Skip |

Click **Create**. From now on `main` changes only through a pull request whose tests passed. (Private repo on the free plan: this page is not available. Skip it.)

## Step 7. Your first run

1. **Actions**, **Pipeline**, **Run workflow**, branch `main`, leave **Commit or tag** empty, click **Run workflow**.
2. A yellow dot appears: **ci** runs (tests, then build, about 3 to 6 minutes). Click the run to watch.
3. Then **Deploy (console stack)** stops at **Waiting**. This is the gate. Click **Review deployments**, tick **production**, type a comment, click **Approve and deploy**.
4. **What will change (changes nothing)** runs first. Read it. On the first run every agent says `WOULD update`, because the zips you uploaded by hand carry no fingerprint. That is normal. After this run only changed agents update.
5. **Deploy** runs. At the end the **Summary** tab shows a table: tools Lambda, 7 agents, web app, smoke test.

<!-- screenshot: actions-run-waiting.png, actions-run-summary.png -->

Prove it from the AWS side:

| Check | Where | What you see |
|---|---|---|
| Agents updated | AgentCore, **Agents**, `novabank_decision` | **Last updated** is now, status **Active**, a new version number |
| Tools updated | Lambda, `novabank-tools` | **Last modified** is now |
| Web app updated | Session Manager shell on `novabank-app`: `cat /home/ec2-user/novabank/RELEASE` | A 16-character code that matches the run |
| Everything works | Browser, your app, run **Clean vehicle loan** as Maya | A decision arrives |

## Step 8. The daily flow

1. Make a branch and change one sentence in `novabank/agents/decision/spec.py`. (GitHub web page: open the file, pencil icon, **Commit changes**, select **Create a new branch**.)
2. Open the pull request. The checks run. A red X means do not merge: open it, read the first red line.
3. Click **Merge pull request**.
4. The pipeline starts by itself. Approve it. Only `novabank_decision` updates; the other six say `unchanged, skipped`. That is the point of fingerprints: smaller change, smaller risk, faster release. (A new release of a package the agents use also changes the zip, so you may see more than one agent update after a quiet week. That is the pipeline telling you the truth.)

## Step 9. Break it on purpose

You learn more from a controlled failure than from a green run.

| You do | What you see | What it teaches |
|---|---|---|
| In a branch, change a number in a test (for example `478.0` to `479.0` in `tests/test_deploy_artifacts.py`), open a pull request | Red X on **Run the tests**. Merge blocked | A bad change never reaches AWS |
| Remove `ssm:SendCommand` from the role policy `deploy-novabank` (IAM), run the pipeline, approve | The agents and Lambda update, then **web app** fails with `AccessDenied ... ssm:SendCommand` | The role is exactly as big as you made it. Put the statement back and re-run the failed job |
| Stop the service on the instance (`sudo systemctl stop novabank`), wait 3 minutes | Email from the `novabank-heartbeat-missing` alarm | The pipeline deploys; monitoring (guide 05) tells you when something else breaks |

## Step 10. Roll back

Two ways, both use the same path through the same gate.

- **Normal:** **Revert** the pull request on GitHub (button on the merged pull request). That makes a new change that undoes the old one. Merge it. The pipeline deploys the old behavior.
- **Emergency:** **Actions**, **Pipeline**, **Run workflow**, in **Commit or tag** type the commit of the last good version (copy it from the **Commits** page), **Run workflow**, Approve. The pipeline checks out that commit, builds it and deploys it.

Both versions stay in S3 (versioning), so nothing is lost. Compare with guide 04 step 13: the same undo, without hunting for the right zip.

## What each job does

| Job | Where it runs | What it does | What it cannot do |
|---|---|---|---|
| `ci` / **Run the tests** | GitHub runner | `pytest`: over 100 checks of the app, agents, tools, IAM files, workflows | Reach AWS (no token) |
| `ci` / **Build the zips** | GitHub runner | `scripts/build.sh`: 7 agent zips and the tools zip, checked by `verify_zips.py`; plus the web app release | Reach AWS (no token) |
| **Deploy (console stack)** | GitHub runner, after Approve | `scripts/ci_deploy.py all`: upload zips, update the Lambda, update the 7 Runtimes keeping their settings, run the release script on `novabank-app` through Systems Manager, run the smoke test | Delete anything, change roles, change environment variables |

## When something goes wrong

| Message | What it means | Fix |
|---|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | AWS refused the token | The trust policy must name **your** owner and repo and `environment:production`. Print it again with the `sed` line in step 3, compare with the repo address, and fix it in IAM (role, **Trust relationships**, **Edit**). A workflow job without `environment: production` also fails here by design |
| `Could not load credentials` / role ARN empty | The variable `AWS_ROLE_ARN` is missing or has a typo | **Settings**, **Variables** |
| `No Runtime named novabank_policy` | The Runtime has a different name in AgentCore | Rename to the guide 04 names, or fix the name in the console |
| `Bucket ... returned no version id` | Versioning is off | S3, your bucket, **Properties**, **Bucket Versioning**, **Edit**, **Enable** |
| `AccessDenied ... iam:PassRole` | The Runtime role is not called `novabank-<agent>-role` | The policy allows only that pattern. Rename the role or add the name to `KeepTheSameAgentRoles` |
| `InvalidInstanceId` / `never showed up in Systems Manager` | The instance is not managed | Step 4: `AmazonSSMManagedInstanceCore` on `novabank-app-role`; wait 5 minutes; check Fleet Manager |
| `The instance reported Failed` with `AccessDenied` on `app/novabank-app.zip` | Step 4 not done | Add `ReadWebAppReleases` |
| `web app did not become healthy` | The new code crashes at start | The run log ends with the last 40 lines of `journalctl`. Revert (step 10) |
| `UPDATE_FAILED: ...` on an agent | AgentCore rejected the new zip | The reason is printed. The old version keeps running. Fix and push again |
| `smoke test` fails on `check_tools.py` with AccessDenied on the secret | The instance role cannot read `novabank/gateway` | Guide 04, the `ReadGatewaySecretForChecks` statement |

## Clean up

IAM: delete the role `novabank-github-deploy` (it starts with `novabank`, so `scripts/cleanup.py` removes it too). The identity provider `token.actions.githubusercontent.com` is not named `novabank`, so the script leaves it. Delete it yourself in IAM, **Identity providers**, only if nothing else in the account uses GitHub sign-in. GitHub: delete the repository or the `DEPLOY_MODE` variable.

## Next

Guide 11 builds the **same** platform with Terraform instead of clicking. Guide 12 puts that Terraform behind this same pipeline.
