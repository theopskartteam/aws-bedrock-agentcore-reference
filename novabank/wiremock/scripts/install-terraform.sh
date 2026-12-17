#!/usr/bin/env bash
# Installs the latest Terraform into ~/bin (works in AWS CloudShell, which has no root).
set -euo pipefail
mkdir -p "$HOME/bin"
ver=$(curl -s https://checkpoint-api.hashicorp.com/v1/check/terraform | python3 -c "import sys,json; print(json.load(sys.stdin)['current_version'])")
case "$(uname -m)" in x86_64) arch=amd64;; aarch64|arm64) arch=arm64;; *) echo "unknown cpu"; exit 1;; esac
curl -sSLo /tmp/tf.zip "https://releases.hashicorp.com/terraform/${ver}/terraform_${ver}_linux_${arch}.zip"
python3 -c "import zipfile; zipfile.ZipFile('/tmp/tf.zip').extractall('$HOME/bin')"
chmod +x "$HOME/bin/terraform"
echo "Installed terraform $ver. Run: export PATH=\$HOME/bin:\$PATH"
