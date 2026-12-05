#!/usr/bin/env bash
# One command from a committed HEAD to confirmed live on https://padrino.tz.mt:
#   sh scripts/ship.sh                 # fast web + worker deploy (skips container rebuild)
#   sh scripts/ship.sh --with-container # also rebuilds & rolls out the BAML container image
#
# Inspired by empirical edge-deploy profiling:
# - Refuses a dirty tree so what ships is exact HEAD.
# - Runs BAML, Web, and Edge checks/tests in parallel (one test pass per ship).
# - Overlaps `git push` with `web build` + direct pinned `wrangler deploy` (no npx overhead).
# - Waits out Cloudflare edge flip-back (8 consecutive SHA-256 matches, 0.5s apart) + API 200.
set -euo pipefail

cd "$(dirname "$0")/.."
export PATH="$HOME/.baml/bin:$PATH"

ROLLOUT="none"
for arg in "$@"; do
  case "$arg" in
    --with-container) ROLLOUT="gradual" ;;
    --help|-h)
      echo "Usage: sh scripts/ship.sh [--with-container]"
      exit 0
      ;;
    *)
      echo "ship: unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

[ -z "$(git status --porcelain)" ] || {
  echo "ship: commit first (working tree is dirty)" >&2
  exit 1
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
t0=$(date +%s)

# 1. Parallel verification gates (BAML + Web + Edge simultaneously)
(
  cd backend
  baml fmt --check baml_src && baml check && baml test && baml run ci_verify
) >"$tmp/baml.log" 2>&1 &
pid_baml=$!

(
  pnpm -C web lint && pnpm -C web check && pnpm -C web test
) >"$tmp/web.log" 2>&1 &
pid_web=$!

(
  pnpm -C edge check && pnpm -C edge test
) >"$tmp/edge.log" 2>&1 &
pid_edge=$!

fail=0
wait "$pid_baml" || { fail=1; echo "FAIL baml" >&2; tail -n 60 "$tmp/baml.log" >&2; }
wait "$pid_web"  || { fail=1; echo "FAIL web"  >&2; cat "$tmp/web.log" >&2; }
wait "$pid_edge" || { fail=1; echo "FAIL edge" >&2; cat "$tmp/edge.log" >&2; }
[ "$fail" = 0 ] || exit 1
t_tests=$(($(date +%s) - t0))
echo "ship: gates passed in parallel (${t_tests}s)"

# 2. Overlap git push with web production build + direct pinned wrangler deploy
git push -q origin HEAD >"$tmp/push.log" 2>&1 &
pid_push=$!

t_build_start=$(date +%s)
pnpm -C web build >"$tmp/build.log" 2>&1 || { cat "$tmp/build.log" >&2; exit 1; }
want=$(shasum -a 256 < web/build/index.html | cut -c1-64)

WRANGLER="./node_modules/.bin/wrangler"
(
  cd edge
  if [ -x "$WRANGLER" ]; then
    "$WRANGLER" deploy --containers-rollout="$ROLLOUT"
  else
    npx wrangler deploy --containers-rollout="$ROLLOUT"
  fi
) >"$tmp/deploy.log" 2>&1 || { cat "$tmp/deploy.log" >&2; exit 1; }

wait "$pid_push" || {
  cat "$tmp/push.log" >&2
  echo "ship: deployed, but git push failed" >&2
  exit 1
}
t_deploy=$(($(date +%s) - t_build_start))
echo "ship: pushed & deployed (rollout=${ROLLOUT}, ${t_deploy}s)"

# 3. Flip-back-proof go-live confirmation (8 consecutive matches, 0.5s apart) + API health
t_live_start=$(date +%s)
ok=0
i=0
while [ "$ok" -lt 8 ]; do
  i=$((i + 1))
  [ "$i" -le 120 ] || {
    echo "ship: live site still not serving built index.html after 60s" >&2
    exit 1
  }
  got=$(curl -fsS -H 'Cache-Control: no-cache' "https://padrino.tz.mt/?ship=${i}$$" | shasum -a 256 | cut -c1-64) || got=""
  if [ "$got" = "$want" ]; then
    ok=$((ok + 1))
  else
    ok=0
  fi
  sleep 0.5
done

api_code=$(curl -s -o /dev/null -w '%{http_code}' "https://padrino.tz.mt/api/v1/leaderboard?bucket=rated:classic7_v2")
[ "$api_code" = "200" ] || {
  echo "ship: /api/v1/leaderboard returned HTTP ${api_code}" >&2
  exit 1
}
t_live=$(($(date +%s) - t_live_start))
t_total=$(($(date +%s) - t0))
echo "ship: live at https://padrino.tz.mt ($(git rev-parse --short HEAD) · tests=${t_tests}s deploy=${t_deploy}s live=${t_live}s total=${t_total}s)"
