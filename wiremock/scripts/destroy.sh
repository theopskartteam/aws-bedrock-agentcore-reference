#!/usr/bin/env bash
# Removes everything deploy.sh (Terraform, infra/) created. For a lab built by hand in the console, use scripts/cleanup.py instead (guide 04, last section).
# Safe to run when you are done recording.
set -euo pipefail
cd "$(dirname "$0")/../infra"
terraform destroy -input=false "$@"
