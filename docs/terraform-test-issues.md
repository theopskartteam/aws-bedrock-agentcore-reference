# Terraform test on CloudShell: every error, cause, and fix (21 to 30 Dec)

Order is the order they happened. Fix-log numbers in brackets.

## 1. `no space left on device` during `terraform init` [89, 92, 92b]
**Error**
```
Error while installing hashicorp/aws v6.75.0: write .terraform/providers/.../terraform-provider-aws_v6.75.0_x5: no space left on device
```
**Cause:** CloudShell's home folder is only 974 MB in total. The AWS provider is bigger than the free space, so `init` can never finish in the home folder.

**Fix (required, every session):** keep Terraform's working files in `/tmp`.
```bash
export TF_DATA_DIR=/tmp/tfdata TF_PLUGIN_CACHE_DIR=/tmp/tfcache
mkdir -p $TF_DATA_DIR $TF_PLUGIN_CACHE_DIR
rm -rf .terraform
terraform init
```
To set it once for every new terminal:
```bash
cat >> ~/.bashrc <<'EOF'
export TF_DATA_DIR=/tmp/tfdata TF_PLUGIN_CACHE_DIR=/tmp/tfcache
mkdir -p $TF_DATA_DIR $TF_PLUGIN_CACHE_DIR
EOF
source ~/.bashrc
```
`/tmp` is emptied when CloudShell restarts, so `init` downloads the provider again each time. State is in S3, nothing is lost.

## 2. Wrong flag name [90]
**Error:** `flag provided but not defined: -varfile`
**Fix:** the flag is `-var-file`. Terraform also loads `terraform.tfvars` by itself, so no flag is needed.
```bash
terraform plan -out=tfplan 2>&1 | tee ~/tf-4-plan.log
terraform apply tfplan 2>&1 | tee ~/tf-5-apply.log
```

## 3. Provider checksum mismatch [91]
**Error:** `the cached package for hashicorp/aws 6.75.0 (in .terraform/providers) does not match any of the checksums recorded in the dependency lock file`
**Cause:** the failed install in item 1 left a half-written provider file.
**Fix:** delete it and install again (with the `/tmp` settings from item 1).
```bash
rm -rf .terraform
terraform init
# only if init still reports a checksum problem:
terraform providers lock -platform=linux_amd64
```
After any failed `init`, always delete `.terraform` before trying again.

## 4. Wrong folder [92]
**Error:** `cd: /home/cloudshell-user/novabank/infra: No such file or directory`
**Cause:** the repo was cloned as `aws-bedrock-agentcore-reference`, not `novabank`. Check with `pwd` and `ls` before running Terraform. The prompt `infra $` shows only the last folder name.

## 5. Security group already exists [95, 95b, 95c]
**Error (during `apply`, after other resources were already created):**
```
creating Security Group (novabank-tools-sg): InvalidGroup.Duplicate: The security group 'novabank-tools-sg' already exists for VPC 'vpc-...'
```
**Cause:** leftovers from the manual (console) stack. Terraform and the manual stack use the same names, so only one can exist at a time.

**What blocked deleting the leftover group, in order:**
1. `DependencyViolation` from five unattached "AWS Lambda VPC ENI-novabank-tools" network interfaces (status `available`).
2. After deleting those, still `DependencyViolation`, because the manual stack's own security group (named `ec2-sg`) had an inbound rule naming `novabank-tools-sg`. That group belongs to the manual EC2 instance, which was still running.

**Commands used to find and fix it:**
```bash
SG=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=novabank-tools-sg" --query 'SecurityGroups[0].GroupId' --output text)

# who uses it
aws ec2 describe-network-interfaces --filters "Name=group-id,Values=$SG" \
  --query 'NetworkInterfaces[].[NetworkInterfaceId,Description,Status,Attachment.InstanceId]' --output table
aws ec2 describe-security-groups --filters "Name=ip-permission.group-id,Values=$SG" \
  --query 'SecurityGroups[].[GroupName,GroupId]' --output table
aws ec2 describe-security-groups --filters "Name=egress.ip-permission.group-id,Values=$SG" \
  --query 'SecurityGroups[].[GroupName,GroupId]' --output table

# delete the orphaned Lambda network interfaces
for e in $(aws ec2 describe-network-interfaces --filters "Name=group-id,Values=$SG" "Name=status,Values=available" \
    --query 'NetworkInterfaces[].NetworkInterfaceId' --output text); do
  aws ec2 delete-network-interface --network-interface-id $e && echo "deleted $e"
done

# remove the manual instance and its group, then the leftover tools group
IDS=$(aws ec2 describe-instances --filters "Name=instance.group-id,Values=<id of ec2-sg>" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId' --output text)
aws ec2 terminate-instances --instance-ids $IDS
aws ec2 wait instance-terminated --instance-ids $IDS
aws ec2 delete-security-group --group-id <id of ec2-sg>
aws ec2 delete-security-group --group-id $SG
```
Note: `describe-security-group-references` is for VPC peering only. It does not show which groups reference another group.

**Lesson for the README:** pick one stack at a time. Run `python3 scripts/cleanup.py --bucket <bucket>` first, check that nothing named `novabank*` (and the manual group `ec2-sg`) is left, then start Terraform.

## Manual-setup issues found on the way

### 6. `novabank.service` fails with status 203/EXEC [93]
**Error (`journalctl -u novabank`):** `Failed to locate executable /home/ec2-user/novabank/.venv/bin/python: No such file or directory`
**Cause:** the repo was cloned as `aws-bedrock-agentcore-reference`, but the service file expects `/home/ec2-user/novabank`.
**Fix:** link the name (do not rename the folder, a Python virtual environment breaks when moved), and build the venv inside the clone.
```bash
ln -s ~/aws-bedrock-agentcore-reference ~/novabank
cd ~/aws-bedrock-agentcore-reference
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-backend.txt
sudo systemctl restart novabank
curl -s localhost:8000/api/health
```
Better for the guide: `git clone <repo-url> novabank`.

### 7. Tools check: 3 of 3 failed with "timed out" [94]
**Error (`python3 scripts/check_tools.py <gateway url>`):** `external service unreachable or too slow: /credit-bureau/... (<urlopen error timed out>)`
**Cause (to be confirmed):** the Lambda cannot reach WireMock on the instance. Most likely the instance's private IP changed after a rebuild (`172.31.21.151` to `172.31.69.158`) while the Lambda's `NOVABANK_EXTERNAL_URL` still holds the old one. Other possible causes: WireMock not running, security group missing TCP 8080 from `novabank-tools-sg`, Lambda not in the same VPC.
**Checks:**
```bash
docker ps | grep -i wiremock
curl -s -m 5 localhost:8080/credit-bureau/v1/profiles/C-1001 | head -c 200
aws lambda get-function-configuration --function-name novabank-tools --query 'Environment.Variables.NOVABANK_EXTERNAL_URL' --output text
```
The last value must equal `http://<instance private IP>:8080`.

## The clean order that works (for the README)
```bash
# 0. one stack only: remove the other first
python3 scripts/cleanup.py --bucket <bucket> --dry-run
python3 scripts/cleanup.py --bucket <bucket>

# 1. CloudShell setup
export TF_DATA_DIR=/tmp/tfdata TF_PLUGIN_CACHE_DIR=/tmp/tfcache
mkdir -p $TF_DATA_DIR $TF_PLUGIN_CACHE_DIR
cd <repo folder>/infra

# 2. build the zips (from the repo folder), then Terraform
terraform fmt -recursive
terraform init
terraform validate
terraform plan -out=tfplan 2>&1 | tee ~/tf-4-plan.log
terraform apply tfplan 2>&1 | tee ~/tf-5-apply.log
```
