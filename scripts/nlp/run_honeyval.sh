#!/usr/bin/env bash
# Minimal wrapper: load private credentials, then run the upstream Honeyval CLI.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${HONEYVAL_ENV_FILE:-/work/honeyval_project/.secrets/honeyval.env}"
if [[ ! -r "$ENV_FILE" ]]; then
  echo "Missing private credential file: $ENV_FILE" >&2
  exit 1
fi
set -a
# Only source credential files you personally created/trust.
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "OPENAI_API_KEY is unset or empty in credential file" >&2
  exit 1
fi
cd "$ROOT"
# Honeyval calls tools from the environment by name (fastapi-codegen builds the fake app), so the
# environment's bin goes on PATH even when the Conda environment isn't activated in this terminal.
ENV_BIN=/home/ucloud/miniconda3/envs/honeyval/bin
if [[ -x "$ENV_BIN/python" ]]; then
  export PATH="$ENV_BIN:$PATH"
fi
if [[ " $* " == *http-app* ]] && ! command -v fastapi-codegen >/dev/null 2>&1; then
  echo "fastapi-codegen not found, so the fake app can't be built. Run: source scripts/nlp/setup.sh" >&2
  exit 1
fi
if [[ -x "$ENV_BIN/python" ]]; then
  exec "$ENV_BIN/python" src/main.py "$@"
fi
exec python src/main.py "$@"
