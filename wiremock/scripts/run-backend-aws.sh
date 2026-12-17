#!/usr/bin/env bash
# Runs the web app locally, with every agent running in AWS (Runtimes, Gateway, Memory, Guardrail).
set -euo pipefail
cd "$(dirname "$0")/.."
export NOVABANK_RUNTIME_ARNS="$(cat build/runtime_arns.json)"
export NOVABANK_MEMORY_ID="$(cd infra && terraform output -raw memory_id)"
echo "Open http://127.0.0.1:8000 (agents run in your AWS account)"
python3 -m novabank.backend.app
