#!/usr/bin/env bash
# Starts WireMock in Docker with the NovaBank stubs. It listens on port 8080 and restarts by itself after a reboot.
#   ./scripts/run-wiremock.sh
# Check:  curl -s localhost:8080/credit-bureau/v1/profiles/C-1001
# See every stub:  curl -s localhost:8080/__admin/mappings | head
set -euo pipefail
cd "$(dirname "$0")/.."
docker rm -f wiremock >/dev/null 2>&1 || true
docker run -d --name wiremock --restart unless-stopped -p 8080:8080 \
  -v "$PWD/wiremock:/home/wiremock" wiremock/wiremock:3.13.2
echo "WireMock is starting on port 8080"
