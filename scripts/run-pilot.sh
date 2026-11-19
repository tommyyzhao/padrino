#!/usr/bin/env bash
# Run a pre-registered pilot: N games, a few at a time, one SQLite file per game.
#
#   scripts/run-pilot.sh <evidence-folder>
#
# The folder comes from `padrino batch-plan --prereg <folder> ...` (PREREG.md, manifest.json,
# plan.json, pilot.env, SHA256SUMS). Needs PADRINO_GATEWAY_API_KEY in the environment (never
# printed). One DB file per game means no shared migration or seed-by-select race. A retry
# reuses the same seed and seating (plan index), in a fresh DB file. Results are written as
# each game finishes: <folder>/games/g<i>[-a<n>].db, logs/, results.tsv. After the games,
# every DB is ingested into <folder>/batch.db and `padrino pilot-report` prints the gates.
# Override the CLI with PADRINO_BIN (tests use a stub); default is `uv run padrino`.
set -u

folder=${1:?usage: run-pilot.sh <evidence-folder>}
folder=$(cd "$folder" && pwd)
# shellcheck disable=SC1091
. "$folder/pilot.env"
: "${PILOT_GAMES:?}" "${PILOT_BASE_URL:?}" "${PILOT_TIMEOUT_S:?}" "${PILOT_CONCURRENCY:?}" "${PILOT_STOP_AFTER:?}"
PILOT_RETRIES=${PILOT_RETRIES:-2}
PILOT_STAGGER_S=${PILOT_STAGGER_S:-15}
read -r -a PADRINO <<<"${PADRINO_BIN:-uv run padrino}"

export PADRINO_LLM_TIMEOUT_SECONDS=$PILOT_TIMEOUT_S
export PADRINO_GATEWAY_BASE_URL=$PILOT_BASE_URL
export PILOT_FOLDER=$folder PILOT_RETRIES PILOT_STAGGER_S PILOT_CONCURRENCY PILOT_STOP_AFTER
export PADRINO_BIN_WORDS="${PADRINO[*]}"

"${PADRINO[@]}" pilot-guard "$folder" || { echo "refusing to run: registration mismatch" >&2; exit 1; }
if [ -z "${PADRINO_GATEWAY_API_KEY:-}" ] && [ -z "${PADRINO_PILOT_NO_KEY_CHECK:-}" ]; then
  echo "PADRINO_GATEWAY_API_KEY is not set" >&2
  exit 1
fi
mkdir -p "$folder/games" "$folder/logs" "$folder/failed"
: >>"$folder/results.tsv"

# One game, with same-seed retries on infrastructure failures (exit 75). Anything else that
# fails is final. The stop rule is checked before every attempt, so a run in trouble stops
# launching new work.
run_one() {
  i=$1
  read -r -a bin <<<"$PADRINO_BIN_WORDS"
  if [ "$i" -lt "$PILOT_CONCURRENCY" ]; then sleep $((i * PILOT_STAGGER_S)); fi
  attempt=0
  while :; do
    failed=$(find "$PILOT_FOLDER/failed" -type f | wc -l | tr -d ' ')
    if [ "$failed" -ge "$PILOT_STOP_AFTER" ]; then
      printf '%s\t%s\tskipped\t-\n' "$i" "$attempt" >>"$PILOT_FOLDER/results.tsv"
      return 0
    fi
    suffix=""; [ "$attempt" -gt 0 ] && suffix="-a$attempt"
    db="$PILOT_FOLDER/games/g$i$suffix.db"
    "${bin[@]}" showcase --plan "$PILOT_FOLDER/plan.json" --game-index "$i" \
      --db-url "sqlite+aiosqlite:///$db" --base-url "$PADRINO_GATEWAY_BASE_URL" \
      >"$PILOT_FOLDER/logs/g$i$suffix.out" 2>"$PILOT_FOLDER/logs/g$i$suffix.err"
    code=$?
    printf '%s\t%s\t%s\t%s\n' "$i" "$attempt" "$code" "$db" >>"$PILOT_FOLDER/results.tsv"
    [ "$code" -eq 0 ] && return 0
    : >"$PILOT_FOLDER/failed/g$i$suffix"
    if [ "$code" -ne 75 ] || [ "$attempt" -ge "$PILOT_RETRIES" ]; then return 0; fi
    attempt=$((attempt + 1))
  done
}
export -f run_one

seq 0 $((PILOT_GAMES - 1)) | xargs -P "$PILOT_CONCURRENCY" -I{} bash -c 'run_one {}'

for db in "$folder"/games/*.db; do
  [ -e "$db" ] || continue
  "${PADRINO[@]}" ingest --from "sqlite+aiosqlite:///$db" --to "sqlite+aiosqlite:///$folder/batch.db" \
    >>"$folder/logs/ingest.out" 2>&1 || echo "ingest failed for $db" >&2
done

( cd "$folder" && find games logs results.tsv batch.db -type f ! -name '*.db-wal' ! -name '*.db-shm' \
    -exec shasum -a 256 {} + | sort -k2 >SHA256SUMS.results )

"${PADRINO[@]}" pilot-report --db "$folder/batch.db" --manifest "$folder/manifest.json" \
  | tee "$folder/REPORT.txt"
exit "${PIPESTATUS[0]}"
