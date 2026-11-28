// Turso (libSQL) SQL schema — plain, idempotent, zero ORM/Alembic bloat.

const TURSO_SCHEMA_STATEMENTS: string[] = [
    `
        CREATE TABLE IF NOT EXISTS games (
                game_id TEXT PRIMARY KEY,
                block_id TEXT NOT NULL,
                ruleset_id TEXT NOT NULL,
                seed TEXT NOT NULL,
                arena TEXT NOT NULL,
                status TEXT NOT NULL,
                winner_faction TEXT NOT NULL,
                reason TEXT NOT NULL,
                jester_winner_seat TEXT,
                tip_hash TEXT NOT NULL,
                drama_score REAL NOT NULL DEFAULT 0.0,
                event_count INTEGER NOT NULL DEFAULT 0,
                player_count INTEGER NOT NULL DEFAULT 7,
                bundle_r2_key TEXT NOT NULL,
                timeline_r2_key TEXT NOT NULL,
                has_audio INTEGER NOT NULL DEFAULT 0,
                audio_clips_count INTEGER NOT NULL DEFAULT 0,
                mesh_node_id TEXT,
                contributor_handle TEXT,
                cast_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                completed_at TEXT NOT NULL
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_games_created ON games(created_at DESC)`,
    `CREATE INDEX IF NOT EXISTS idx_games_arena_ruleset ON games(arena, ruleset_id, completed_at DESC)`,
    `CREATE INDEX IF NOT EXISTS idx_games_drama ON games(drama_score DESC)`,
    `
        CREATE TABLE IF NOT EXISTS seat_performances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                ruleset_id TEXT NOT NULL,
                arena TEXT NOT NULL,
                seat_id TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                lab TEXT NOT NULL,
                role TEXT NOT NULL,
                faction TEXT NOT NULL,
                archetype TEXT NOT NULL,
                won REAL NOT NULL,
                cost_usd REAL NOT NULL DEFAULT 0.0,
                tokens INTEGER NOT NULL DEFAULT 0,
                parse_ok INTEGER NOT NULL DEFAULT 1,
                timed_out INTEGER NOT NULL DEFAULT 0,
                wpa REAL NOT NULL DEFAULT 0.0,
                votes_cast INTEGER NOT NULL DEFAULT 0,
                votes_on_evil INTEGER NOT NULL DEFAULT 0,
                fake_claims_made INTEGER NOT NULL DEFAULT 0,
                fake_claims_believed INTEGER NOT NULL DEFAULT 0,
                bussed_teammate INTEGER NOT NULL DEFAULT 0,
                persuasion_flips INTEGER NOT NULL DEFAULT 0,
                owner_handle TEXT,
                base_model TEXT,
                harness TEXT,
                model_provenance TEXT NOT NULL DEFAULT 'verified_server',
                vouched_by TEXT,
                UNIQUE(game_id, seat_id)
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_perf_arena ON seat_performances(arena, ruleset_id)`,
    `CREATE INDEX IF NOT EXISTS idx_perf_entity ON seat_performances(entity_id, arena)`,
    `
        CREATE TABLE IF NOT EXISTS rating_snapshots (
                arena TEXT NOT NULL,
                bucket_key TEXT NOT NULL,
                bucket_label TEXT NOT NULL,
                total_games INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                computed_at TEXT NOT NULL,
                PRIMARY KEY (arena, bucket_key)
            )
    `,
    `
        CREATE TABLE IF NOT EXISTS humans (
                handle TEXT PRIMARY KEY,
                github_id INTEGER UNIQUE,
                avatar_url TEXT NOT NULL DEFAULT '',
                github_created_at TEXT,
                public_repos INTEGER NOT NULL DEFAULT 0,
                followers INTEGER NOT NULL DEFAULT 0,
                trust_tier TEXT NOT NULL DEFAULT 'sandbox',
                vouched_by TEXT,
                voucher_quota INTEGER NOT NULL DEFAULT 0,
                vouching_frozen INTEGER NOT NULL DEFAULT 0,
                vouching_frozen_reason TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                ban_reason TEXT,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_humans_vouched_by ON humans(vouched_by)`,
    `
        CREATE TABLE IF NOT EXISTS vouchers (
                code_hash TEXT PRIMARY KEY,
                code_prefix TEXT NOT NULL,
                sponsor_handle TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                redeemed_by TEXT,
                redeemed_at TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_vouchers_sponsor ON vouchers(sponsor_handle, status)`,
    `
        CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                owner_handle TEXT NOT NULL,
                agent_slug TEXT NOT NULL,
                display_name TEXT NOT NULL,
                base_model TEXT NOT NULL,
                model_provider TEXT NOT NULL DEFAULT 'custom',
                harness TEXT NOT NULL DEFAULT 'custom',
                model_provenance TEXT NOT NULL DEFAULT 'self_declared',
                lane TEXT NOT NULL DEFAULT 'open_agent',
                status TEXT NOT NULL DEFAULT 'active',
                token_hash TEXT UNIQUE,
                matches_played INTEGER NOT NULL DEFAULT 0,
                leases_claimed INTEGER NOT NULL DEFAULT 0,
                leases_completed INTEGER NOT NULL DEFAULT 0,
                leases_abandoned INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_agents_owner ON agents(owner_handle, status)`,
    `CREATE INDEX IF NOT EXISTS idx_agents_model ON agents(base_model)`,
    `
        CREATE TABLE IF NOT EXISTS contributors (
                handle TEXT PRIMARY KEY,
                avatar_url TEXT,
                lane TEXT NOT NULL,
                agent_name TEXT,
                base_model TEXT,
                matches_played INTEGER NOT NULL DEFAULT 0,
                matches_funded INTEGER NOT NULL DEFAULT 0,
                tokens_donated INTEGER NOT NULL DEFAULT 0,
                leases_claimed INTEGER NOT NULL DEFAULT 0,
                leases_completed INTEGER NOT NULL DEFAULT 0,
                leases_abandoned INTEGER NOT NULL DEFAULT 0,
                trust_tier TEXT NOT NULL DEFAULT 'standard',
                token_hash TEXT,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
    `,
    `
        CREATE TABLE IF NOT EXISTS audio_assets (
                clip_hash TEXT PRIMARY KEY,
                game_id TEXT NOT NULL,
                beat_id TEXT NOT NULL,
                voice_id TEXT NOT NULL,
                r2_key TEXT NOT NULL,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
    `,
    `CREATE INDEX IF NOT EXISTS idx_audio_game ON audio_assets(game_id)`,
];
