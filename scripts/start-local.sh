#!/usr/bin/env bash
# Runs NovaBank on your machine: the web app, a coordinator, and six specialist agents,
# each its own server (the same shape as seven AgentCore Runtimes). Stop with Ctrl+C.
set -euo pipefail
cd "$(dirname "$0")/.."
SPECIALISTS=(intake document policy credit compliance decision)
PORT0=9101
URLS="{"
for i in "${!SPECIALISTS[@]}"; do URLS+="\"${SPECIALISTS[$i]}\":\"http://127.0.0.1:$((PORT0 + i))\","; done
URLS+="\"coordinator\":\"http://127.0.0.1:$((PORT0 + 6))\"}"
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null || true' EXIT
for i in "${!SPECIALISTS[@]}"; do
  AGENT_ROLE=${SPECIALISTS[$i]} PORT=$((PORT0 + i)) python3 main.py & PIDS+=($!)
done
AGENT_ROLE=coordinator PORT=$((PORT0 + 6)) NOVABANK_AGENT_URLS="$URLS" python3 main.py & PIDS+=($!)
sleep 1
echo "Seven agent servers on ports $PORT0-$((PORT0 + 6)). Open http://127.0.0.1:8000"
NOVABANK_AGENT_URLS="$URLS" python3 -m novabank.backend.app
