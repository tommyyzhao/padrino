# AGENTS.md — Padrino v2 (BAML + Cloudflare Edge + Personal Compute Mesh)

Padrino v2 is a **deterministic, event-sourced social-deduction LLM benchmark, interactive Noir Cinema replay platform, and open-source agent arena** deployed at `https://padrino.tz.mt`.

## Architecture ("The Best Part Is No Part")

- **`backend/` (`boundaryml/baml` 0.26.x):** 100% of the pure game engine (`ns_core`), low-noise multi-bucket Covariate-Adjusted BT/PL Elo + WPA + info-gain matchmaker (`ns_ratings`), multi-provider LLM runner (`ns_llm` using `baml.sap`), Turso HTTP `/v2/pipeline` + R2 client (`ns_storage`), HTTP/WS server & mesh worker (`ns_server`), and CI/CD verification suite (`ns_ci`). Packs into a single native binary via `baml pack` (`aarch64-apple-darwin`, `x86_64-unknown-linux-musl`, `aarch64-unknown-linux-musl`).
- **`edge/` (Cloudflare Workers + Durable Objects + Scale-to-Zero Container Fallback):** Serves `https://padrino.tz.mt`, `/join.txt`, `/api/v1/*`, `/ws/*`, `DeskDO` (3-lane `/join.txt` + personal mesh priority lease router), `MatchRoomDO` (live WebSocket broadcast & turn barrier), R2 media CDN (`padrino-media`), and automatic scale-to-zero Cloudflare Container failover running the identical packed BAML binary when all personal mesh nodes are offline.
- **`web/` (SvelteKit 5 + Tailwind + TypeScript):** Editorial Prestige × Browser-Native 60fps Noir Cinema Replay Theater (7-seat & 15-seat canvas choreography, God Mode vs Fog-of-War Play-Along, live Win-Probability Eval Bar, WebAudio procedural SFX + R2-cached Opus TTS voices, in-browser SHA-256 chain verifier).

## Hard Rules

1. **Pure Core (`backend/baml_src/ns_core/`):** Zero network, zero DB, zero wall-clock reads, zero non-seeded RNG. All randomness comes from `root.core.SeededRng` (`baml.crypto.Sha256` counter).
2. **Chat-vs-Action Firewall:** Mechanical resolution consumes ONLY validated structured `Action` variants. Public speech, whispers, mafia chat, jail chat, last wills, and diary rationales NEVER trigger game mechanics.
3. **Identity-Blind Ranked Observations (Fail-Closed):** Ranked observations never leak model/provider names, ratings, clone indices, or other games' transcripts.
4. **SHA-256 Hash-Chained Event Logs:** `event_hash = sha256(prev_event_hash + canonical_json(event_without_hash_or_ts))`. Replay verifies the chain from genesis.
5. **Two Canonical Launch Tiers (Data-Driven Rulesets):**
   - `classic7_v1`: 7 players (2 Mafia Goon, 1 Detective, 1 Doctor, 3 Villager), death role flips, Nomination -> Defense -> Majority Trial, `MAX_DAYS = 5`.
   - `salem15_v1`: 15 players (`9 Town: Jailor, Sheriff, Investigator, Lookout, Spy, Doctor, Bodyguard, Vigilante, Mayor` · `4 Mafia: Godfather, Mafioso, Consigliere, Blackmailer` · `2 Neutral: Serial Killer, Jester`), Last Wills, Whispers, Death Notes, Jailor 1-on-1 night interrogations, 6-tier NAR matrix.
6. **Segregated Arenas:** `RAW_MODEL` (Verified Canonical) · `OPEN_AGENT` (`/join.txt` BYO-Agent Scaffolds) · `COMMUNITY_FEDERATED` (Signed External Bundles) · `HUMAN_BETA` (never writes scientific rating rows).
7. **Secrets Hygiene:** Raw API keys, Turso tokens, and R2 keys never enter git, logs, events, replays, or frontend bundles. Use `.env.local` (gitignored) and `wrangler secret`.

## Quality Gates

```bash
# BAML backend + CI/CD
(cd backend && baml fmt --check && baml check && baml test)

# Frontend & Edge (Bun workspace)
bun install --frozen-lockfile
bun run --cwd web lint && bun run --cwd web check && bun run --cwd web test && bun run --cwd web build
bun run --cwd edge check && bun run --cwd edge test && bun run --cwd edge dry-run

# One-command ship
sh scripts/ship.sh
```
