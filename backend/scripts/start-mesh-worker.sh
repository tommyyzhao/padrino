#!/usr/bin/env bash
# Padrino v2 Personal Compute Mesh Worker Launcher
# Connects outbound over HTTPS lease-pull to https://padrino.tz.mt (zero inbound ports required).
# Priority order: mac-local (1) -> dogian (2) -> redmi-k20-pro (3) -> Cloudflare Container fallback.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${PADRINO_ENV_FILE:-${ROOT_DIR}/.env.local}"
if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

if [[ -z "${PADRINO_GATEWAY_API_KEY:-}" && -f "${HOME}/.claude/settings.json" ]]; then
  PADRINO_GATEWAY_API_KEY="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.claude/settings.json"))).get("env",{}).get("ANTHROPIC_AUTH_TOKEN",""))' 2>/dev/null || true)"
  export PADRINO_GATEWAY_API_KEY
fi

BIN="${PADRINO_BIN:-${ROOT_DIR}/backend/dist/padrino}"
if [[ ! -x "${BIN}" ]]; then
  echo "Packed BAML binary not found at ${BIN}. Build it with:" >&2
  echo "  (cd ${ROOT_DIR}/backend && baml pack -f serve -f worker -f run_match -f init_db -f recompute_ratings -f ci_verify -o dist/padrino)" >&2
  exit 1
fi

EDGE_URL="${PADRINO_EDGE_URL:-https://padrino.tz.mt}"
NODE_ID="${PADRINO_NODE_ID:-mac-local}"
PRIORITY="${PADRINO_PRIORITY:-1}"
GATEWAY_URL="${PADRINO_GATEWAY_URL:-http://127.0.0.1:20128/v1}"
POLL_MS="${PADRINO_POLL_MS:-4000}"

exec "${BIN}" worker \
  --edge_url "${EDGE_URL}" \
  --node_id "${NODE_ID}" \
  --priority "${PRIORITY}" \
  --gateway_url "${GATEWAY_URL}" \
  --poll_interval_ms "${POLL_MS}" \
  --max_iterations 0
