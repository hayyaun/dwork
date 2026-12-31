#!/usr/bin/env bash
set -euo pipefail

# This checkout is the trusted action, not the workflow's project checkout.
# Pin the exact upstream release artifact and validate its SHA-256.
readonly wheel=dwork_cli-0.7.0-py3-none-any.whl
readonly digest=33c2168fffc9cc9d743a36fe98822e8f9d42d60b639788baa662e372526f7a1b
temp=$(mktemp -d "${RUNNER_TEMP:?}/dwork-validate.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"

# Isolate the installer from the workflow's repository and Python settings.
export PATH=/usr/local/bin:/usr/bin:/bin
"${DWORK_PYTHON:?}" -I -m venv "$temp/venv"
curl --fail --silent --show-error --location --retry 2 --max-time 120 \
  --proto '=https' --proto-redir '=https' \
  "https://github.com/hayyaun/dwork/releases/download/v0.7.0/$wheel" \
  -o "$temp/$wheel"
printf '%s  %s\n' "$digest" "$wheel" | sha256sum --check -
"$temp/venv/bin/python" -I -m pip --isolated --disable-pip-version-check install \
  --index-url https://pypi.org/simple --only-binary=:all: --no-deps \
  "PyYAML==6.0.3" "$temp/$wheel"
"$temp/venv/bin/python" -I "$DWORK_ACTION_PATH/validate.py" \
  --workspace "${GITHUB_WORKSPACE:?}" --dwork "$temp/venv/bin/dwork"
