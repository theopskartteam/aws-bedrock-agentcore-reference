#!/usr/bin/env bash
# Builds one zip per agent and one for the tools Lambda, into build/zips/:
#   novabank-coordinator.zip  novabank-intake.zip  novabank-document.zip  novabank-policy.zip
#   novabank-credit.zip       novabank-compliance.zip  novabank-decision.zip  novabank-tools.zip
# Every agent zip holds the packages, the shared library (novabank/core), the small agent kit, and ONLY its own agent folder.
# AgentCore code runtimes run on arm64 Linux with Python 3.13, so packages are fetched for that platform.
# Needs Python 3.10 or newer WITH pip on the machine that runs this (CloudShell: dnf install -y python3.12 python3.12-pip).
# The packages are zipped once and each agent zip starts as a copy of that, so the build needs little disk space.
set -euo pipefail
cd "$(dirname "$0")/.."
AGENTS="coordinator intake document policy credit compliance decision"
B=build

PY=""
if [ "${SKIP_DEPS:-0}" != "1" ]; then
  for c in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null \
       && "$c" -m pip --version >/dev/null 2>&1; then PY=$c; break; fi
  done
  if [ -z "$PY" ]; then
    echo "I need Python 3.10 or newer with pip to download the packages, and could not find one." >&2
    echo "On CloudShell or Amazon Linux 2023:  sudo dnf install -y python3.12 python3.12-pip   (drop sudo if you are root)" >&2
    exit 1
  fi
  free_mb=$(df -Pm . | awk 'NR==2 {print $4}')
  if [ "${free_mb:-9999}" -lt 500 ]; then
    echo "Only ${free_mb} MB free here and the build needs about 500 MB. Free some space first (rm -rf build ~/.cache/pip), then run again." >&2
    exit 1
  fi
fi

rm -rf "$B" && mkdir -p "$B/deps" "$B/zips"
if [ "${SKIP_DEPS:-0}" != "1" ]; then
  "$PY" -m pip install -q --no-cache-dir --target "$B/deps" --platform manylinux2014_aarch64 \
    --python-version 3.13 --only-binary=:all: -r requirements-agents.txt
fi
python3 scripts/pack.py new "$B/base.zip" "$B/deps"
rm -rf "$B/deps"

for role in $AGENTS; do
  zip="$B/zips/novabank-$role.zip"
  cp "$B/base.zip" "$zip"
  args=("novabank/agents/$role/main.py" "main.py"
        "novabank/__init__.py" "novabank/__init__.py"
        "novabank/core" "novabank/core"
        "novabank/agents/$role" "novabank/agents/$role")
  for f in novabank/agents/*.py; do args+=("$f" "$f"); done
  python3 scripts/pack.py add "$zip" "${args[@]}"
done
rm -f "$B/base.zip"

# The tools Lambda: our code and the sample data only (Lambda already has boto3).
python3 scripts/pack.py add "$B/zips/novabank-tools.zip" lambda_handler.py lambda_handler.py \
  novabank/__init__.py novabank/__init__.py novabank/core novabank/core data data

if [ "${SKIP_DEPS:-0}" = "1" ]; then SKIP_SIZE=1; fi
SKIP_SIZE=${SKIP_SIZE:-0} python3 scripts/verify_zips.py "$B/zips" || { echo "A zip is wrong. Do not upload it. Fix the message above and run build again." >&2; exit 1; }
