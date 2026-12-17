#!/usr/bin/env bash
# Makes the credit bureau (WireMock) slow on purpose. Run it ON THE EC2 INSTANCE. There is no fix command:
# you find the cause with the guide (09) and undo it by hand.
#   ./scripts/wiremock_break.sh slow      every answer from the outside services takes 6 seconds
set -euo pipefail
case "${1:-}" in
  slow)
    curl -s -X POST localhost:8080/__admin/settings -H 'Content-Type: application/json' -d '{"fixedDelay": 6000}' >/dev/null
    echo "WireMock now waits 6 seconds before every answer."
    echo "Now send applications:  python scripts/simulate_traffic.py clean 4 --delay 0" ;;
  *) sed -n 2,5p "$0"; exit 1 ;;
esac
