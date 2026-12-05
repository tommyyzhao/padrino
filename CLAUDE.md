# CLAUDE.md

This file mirrors [AGENTS.md](./AGENTS.md) for Claude-family agents.

See [AGENTS.md](./AGENTS.md) for the canonical Padrino v2 architecture (pure BAML 0.26.x backend, Bun workspace for SvelteKit 5 + Cloudflare Edge Worker, Turso + R2), hard rules, and quality gates.

Quick reminders:
- Keep `backend/baml_src/ns_core/` 100% pure (zero network, zero DB, zero wall-clock reads, zero non-seeded RNG).
- Use `bun` (`bun install --frozen-lockfile`, `bun run ...`, `bun test`) everywhere — no `npm`, `pnpm`, `npx`, or `vitest`.
- Ship committed `main` via `bash scripts/ship.sh`.
