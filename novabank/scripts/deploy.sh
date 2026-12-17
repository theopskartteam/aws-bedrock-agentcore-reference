#!/usr/bin/env bash
# Deploys NovaBank to your AWS account. Run from AWS CloudShell or any shell with AWS credentials.
#   ./scripts/deploy.sh            build, plan, ask, apply, smoke test
#   AUTO=1 ./scripts/deploy.sh     same without the question
set -euo pipefail
cd "$(dirname "$0")/.."
command -v terraform >/dev/null || { echo "terraform not found. Run ./scripts/install-terraform.sh first."; exit 1; }
aws sts get-caller-identity --query Account --output text >/dev/null || { echo "No AWS credentials."; exit 1; }

python3 scripts/gen_tools_json.py
./scripts/build.sh
cd infra
terraform init -input=false
terraform validate
terraform plan -input=false -out=tfplan "$@"
if [ "${AUTO:-0}" != "1" ]; then read -r -p "Apply this plan? [y/N] " a; [ "$a" = "y" ] || exit 0; fi
terraform apply -input=false tfplan
terraform output -json runtime_arns > ../build/runtime_arns.json
cd ..
echo
echo "Deployed. Running the smoke test through the real Runtimes..."
python3 scripts/smoke_aws.py
echo
echo "Start the web app against AWS:  ./scripts/run-backend-aws.sh"
