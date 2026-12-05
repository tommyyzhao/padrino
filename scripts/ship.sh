#!/usr/bin/env bash
# One command from a committed HEAD to confirmed live on https://padrino.tz.mt:
#   bash scripts/ship.sh
#
# Built for minimum wall-clock latency + strict release safety on Bun + BAML:
# - Refuses a dirty tree so what ships is exact committed HEAD.
# - Runs every verification gate AND the web production build in parallel across all cores.
# - Pushes to origin/HEAD BEFORE touching production (prod never runs unpushed commits).
# - Stamps BUILD_SHA into the Worker via `bun --bun wrangler deploy --var BUILD_SHA:<sha>`.
# - Confirms live edge stability with a Bun HTTP/2 keep-alive verifier checking BOTH
#   `index.html` SHA-256 AND `/healthz` `build_sha` for 6 consecutive polls (~350ms apart),
#   plus a non-empty `/api/v1/leaderboard` 200 check (catching Worker-only drift & missing Turso).
set -euo pipefail

cd "$(dirname "$0")/.."
export PATH="$HOME/.bun/bin:$HOME/.baml/bin:$PATH"

for arg in "$@"; do
  case "$arg" in
    --help|-h)
      echo "Usage: bash scripts/ship.sh"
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

HEAD_SHA=$(git rev-parse --short HEAD)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
t0=$(date +%s)

# 1. Parallel verification gates + overlapped web production build
(cd backend && baml fmt --check baml_src) >"$tmp/baml-fmt.log" 2>&1 &
pid_bfmt=$!

(cd backend && baml check) >"$tmp/baml-check.log" 2>&1 &
pid_bchk=$!

(bun scripts/baml-test-parallel.ts) >"$tmp/baml-test.log" 2>&1 &
pid_btest=$!

(cd backend && baml run ci_verify) >"$tmp/baml-ci.log" 2>&1 &
pid_bci=$!

(
  cd web
  bun --bun svelte-kit sync
  bun --bun eslint . >"$tmp/web-lint.log" 2>&1 &
  p_wl=$!
  bun --bun svelte-check --tsconfig ./tsconfig.json >"$tmp/web-check.log" 2>&1 &
  p_wc=$!
  bun test >"$tmp/web-test.log" 2>&1 &
  p_wt=$!
  bun --bun vite build >"$tmp/web-build.log" 2>&1 &
  p_wb=$!
  wfail=0
  wait "$p_wl" || { wfail=1; echo "FAIL web lint" >&2; cat "$tmp/web-lint.log" >&2; }
  wait "$p_wc" || { wfail=1; echo "FAIL web check" >&2; cat "$tmp/web-check.log" >&2; }
  wait "$p_wt" || { wfail=1; echo "FAIL web test" >&2; cat "$tmp/web-test.log" >&2; }
  wait "$p_wb" || { wfail=1; echo "FAIL web build" >&2; cat "$tmp/web-build.log" >&2; }
  exit "$wfail"
) >"$tmp/web.log" 2>&1 &
pid_web=$!

(cd edge && bun --bun tsc --noEmit) >"$tmp/edge-check.log" 2>&1 &
pid_echk=$!

(cd edge && bun test) >"$tmp/edge-test.log" 2>&1 &
pid_etest=$!

fail=0
wait "$pid_bfmt"  || { fail=1; echo "FAIL baml fmt" >&2; cat "$tmp/baml-fmt.log" >&2; }
wait "$pid_bchk"  || { fail=1; echo "FAIL baml check" >&2; cat "$tmp/baml-check.log" >&2; }
wait "$pid_btest" || { fail=1; echo "FAIL baml test" >&2; tail -n 60 "$tmp/baml-test.log" >&2; }
wait "$pid_bci"   || { fail=1; echo "FAIL baml ci_verify" >&2; cat "$tmp/baml-ci.log" >&2; }
wait "$pid_web"   || { fail=1; echo "FAIL web" >&2; cat "$tmp/web.log" >&2; }
wait "$pid_echk"  || { fail=1; echo "FAIL edge check" >&2; cat "$tmp/edge-check.log" >&2; }
wait "$pid_etest" || { fail=1; echo "FAIL edge test" >&2; cat "$tmp/edge-test.log" >&2; }
[ "$fail" = 0 ] || exit 1
t_gates=$(($(date +%s) - t0))
echo "ship: gates + web build passed in parallel (${t_gates}s)"

want=$(shasum -a 256 < web/build/index.html | cut -c1-64)

# 2. Push to origin BEFORE touching production, then deploy Worker + static assets
t_deploy_start=$(date +%s)
git push -q origin HEAD >"$tmp/push.log" 2>&1 || {
  cat "$tmp/push.log" >&2
  echo "ship: aborted — git push failed before deploy" >&2
  exit 1
}

(
  cd edge
  bun --bun wrangler deploy --var "BUILD_SHA:${HEAD_SHA}"
) >"$tmp/deploy.log" 2>&1 || { cat "$tmp/deploy.log" >&2; exit 1; }

t_deploy=$(($(date +%s) - t_deploy_start))
echo "ship: pushed & deployed (${HEAD_SHA}, ${t_deploy}s)"

# 3. Flip-back-proof go-live confirmation (6 consecutive SHA-256 + build_sha matches, 350ms apart) + live Turso API check
t_live_start=$(date +%s)
bun -e '
const [wantHtml, wantSha] = process.argv.slice(1);
const nonce = `${Date.now()}-${process.pid}`;
const apiCheck = fetch("https://padrino.tz.mt/api/v1/leaderboard?bucket=rated:classic7_v2", {
  headers: { "Cache-Control": "no-cache" }
}).then(async (r) => ({ status: r.status, body: r.ok ? await r.json() : null }));

let ok = 0;
for (let i = 1; i <= 150 && ok < 6; i++) {
  try {
    const [htmlRes, healthRes] = await Promise.all([
      fetch(`https://padrino.tz.mt/?ship=${nonce}-${i}`, { headers: { "Cache-Control": "no-cache" } }),
      fetch(`https://padrino.tz.mt/healthz?ship=${nonce}-${i}`, { headers: { "Cache-Control": "no-cache" } })
    ]);
    const buf = new Uint8Array(await htmlRes.arrayBuffer());
    const gotHtml = new Bun.CryptoHasher("sha256").update(buf).digest("hex");
    const health = (await healthRes.json()) as { build_sha?: string };
    const matched = gotHtml === wantHtml && health.build_sha === wantSha;
    ok = matched ? ok + 1 : 0;
  } catch {
    ok = 0;
  }
  if (ok < 6) await Bun.sleep(350);
}
if (ok < 6) {
  console.error(`ship: live site did not confirm index.html + build_sha=${wantSha} after timeout`);
  process.exit(1);
}
const api = await apiCheck;
const buckets = (api.body as { buckets?: unknown[] } | null)?.buckets ?? [];
if (api.status !== 200 || buckets.length === 0) {
  console.error(`ship: /api/v1/leaderboard check failed (status=${api.status}, buckets=${buckets.length})`);
  process.exit(1);
}
' "$want" "$HEAD_SHA"
t_live=$(($(date +%s) - t_live_start))
t_total=$(($(date +%s) - t0))
echo "ship: live at https://padrino.tz.mt (${HEAD_SHA} · gates=${t_gates}s deploy=${t_deploy}s live=${t_live}s total=${t_total}s)"
