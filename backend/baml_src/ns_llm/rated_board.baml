// Rated leaderboard file (BUILD_CONTRACT.md "Rated leaderboard payload (Phase B)") and publishing
// a rated set. Reads OUT/rated/plan.json and OUT/rated/<game_id>.json written by the block runner.

const RATED_BUCKET_KEY = "rated:classic7_v2";
const RATED_BUCKET_LABEL = "Classic 7";
const RATED_ARENA = "RawModel";
const LEADERBOARD_FILE = "leaderboard.json";
const PUBLISH_PREVIEW_DIR = "publish-preview";

// One set directory: its plan and every game file of it (void ones included).
class RatedSet {
    plan: BlockPlanFile,
    games: GameFile[],
}

class VoidGame {
    game_id: string,
    reason_class: string,
}

class RatedRow {
    entity_id: string,
    display_name: string,
    lab: string,
    elo: float,
    ci_low: float,
    ci_high: float,
    town_elo: float?,
    town_ci_low: float?,
    town_ci_high: float?,
    mafia_elo: float?,
    mafia_ci_low: float?,
    mafia_ci_high: float?,
    games: int,
    town_games: int,
    town_wins: int,
    mafia_games: int,
    mafia_wins: int,
    draws: int,
    calls: int,
    failed_calls: int,
    fallback_calls: int?,
    void_games: int?,
    avg_input_tokens: float,
    avg_output_tokens: float,
    est_cost_usd: float?,
    input_price_per_m: float?,
    output_price_per_m: float?,
}

class ModelTokenAcc {
    games: int,
    calls: int,
    in_tok: float,
    out_tok: float,
}

class ModelTokenAvg {
    avg_input_tokens: float,
    avg_output_tokens: float,
    est_cost_usd: float?,
    input_price_per_m: float?,
    output_price_per_m: float?,
}

// Per-model average tokens and estimated direct API list cost per seat-game across complete sets.
function per_model_token_stats(sets: RatedSet[]) -> map<string, ModelTokenAvg> throws never {
    let totals: map<string, ModelTokenAcc> = {};
    for (let s in sets) {
        let counted = counted_games(s);
        if (counted.length() != s.plan.games.length()) {
            continue;
        }
        let set_acc: map<string, ModelTokenAcc> = {};
        for (let g in counted) {
            for (let sid in g.cast.keys()) {
                let raw = g.cast.get(sid) ?? "";
                if (raw.length() == 0) {
                    continue;
                }
                let slug = canonical_model_slug(raw);
                let cur = set_acc.get(slug)
                    ?? ModelTokenAcc {
                        games: 0,
                        calls: 0,
                        in_tok: 0.0,
                        out_tok: 0.0,
                    };
                set_acc.set(slug, ModelTokenAcc {
                    ...cur,
                    games: cur.games + 1,
                });
            }
            for (let c in g.calls) {
                let raw = g.cast.get(c.seat_id) ?? c.requested_model;
                if (raw.length() == 0) {
                    continue;
                }
                let slug = canonical_model_slug(raw);
                let cur = set_acc.get(slug)
                    ?? ModelTokenAcc {
                        games: 0,
                        calls: 0,
                        in_tok: 0.0,
                        out_tok: 0.0,
                    };
                set_acc.set(slug, ModelTokenAcc {
                    games: cur.games,
                    calls: cur.calls + 1,
                    in_tok: cur.in_tok + (c.prompt_tokens ?? 0) * 1.0,
                    out_tok: cur.out_tok + (c.completion_tokens ?? 0) * 1.0,
                });
            }
        }
        let min_in_per_call: float? = null;
        for (let slug in set_acc.keys()) {
            let acc = set_acc[slug];
            if (acc.calls > 0 && acc.in_tok > 0.0) {
                let rate = acc.in_tok / (acc.calls * 1.0);
                if (min_in_per_call == null || rate < min_in_per_call) {
                    min_in_per_call = rate;
                }
            }
        }
        for (let slug in set_acc.keys()) {
            let acc = set_acc[slug];
            let clean_in = if (min_in_per_call != null && acc.calls > 0) {
                let cap = min_in_per_call * (acc.calls * 1.0);
                if (acc.in_tok > cap) {
                    cap
                } else {
                    acc.in_tok
                }
            } else {
                acc.in_tok
            };
            let prev = totals.get(slug)
                ?? ModelTokenAcc {
                    games: 0,
                    calls: 0,
                    in_tok: 0.0,
                    out_tok: 0.0,
                };
            totals.set(slug, ModelTokenAcc {
                games: prev.games + acc.games,
                calls: prev.calls + acc.calls,
                in_tok: prev.in_tok + clean_in,
                out_tok: prev.out_tok + acc.out_tok,
            });
        }
    }
    let out: map<string, ModelTokenAvg> = {};
    for (let slug in totals.keys()) {
        let t = totals[slug];
        let in_g = if (t.games > 0) {
            t.in_tok / (t.games * 1.0)
        } else {
            0.0
        };
        let out_g = if (t.games > 0) {
            t.out_tok / (t.games * 1.0)
        } else {
            0.0
        };
        let pricing = model_list_pricing(slug);
        let est_cost: float? = if (pricing != null && t.games > 0 && (in_g > 0.0 || out_g > 0.0)) {
            (in_g * pricing.input_per_million + out_g * pricing.output_per_million) / 1000000.0
        } else {
            null
        };
        out.set(slug, ModelTokenAvg {
            avg_input_tokens: in_g,
            avg_output_tokens: out_g,
            est_cost_usd: est_cost,
            input_price_per_m: pricing?.input_per_million,
            output_price_per_m: pricing?.output_per_million,
        });
    }
    out
}

class RatedBoard {
    bucket_key: string,
    bucket_label: string,
    arena: string,
    ruleset_id: string,
    total_games: int,
    sets_complete: int,
    games_in_progress: int,
    bar_method: string,
    prior_sd_elo: float,
    solver_converged: bool?,
    solver_iterations: int?,
    void_games: VoidGame[],
    rows: RatedRow[],
    computed_at: string,
}

function is_void(g: GameFile) -> bool {
    g.outcome?.winner_faction == "VOID"
}

// The game that counts for a slot: finished, not void, highest attempt.
function counted_game(set: RatedSet, index: int) -> GameFile? {
    set.games
        .filter((g) -> {
            g.set_id == set.plan.set_id && g.game_index == index && g.outcome != null && !is_void(g)
        })
        .sort_by_key((g) -> { 0 - g.attempt })
        .at(0)
}

function counted_games(set: RatedSet) -> GameFile[] {
    set.plan.games.filter_map((gp) -> { counted_game(set, gp.game_index) })
}

function town_score(g: GameFile) -> float throws baml.errors.InvalidArgument {
    match (g.outcome?.winner_faction ?? "") {
        "TOWN" => 1.0,
        "MAFIA" => 0.0,
        "DRAW" => 0.5,
        let w => throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: result "${w}" is not rated`,
        },
    }
}

// Factions from the RolesAssigned event, model slugs from the cast.
function rated_game(g: GameFile) -> root.ratings.RatedGame throws baml.errors.InvalidArgument {
    let roles = g.events.find((e) -> { e.event_type == "RolesAssigned" })
        ?? throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: no RolesAssigned event`,
        };
    let slugs_of = (faction: root.core.Faction) -> string[] {
        roles.data
            .keys()
            .filter((k) -> {
                k.starts_with("faction_") && roles.data[k] == faction.to_string()
            })
            .sort_by_key((k) -> { k })
            .map((k) -> {
                canonical_model_slug(
                    g.cast.get(k.slice(8, k.length()))
                        ?? throw baml.errors.InvalidArgument {
                            message: `game ${g.game_id}: no model for ${k}`,
                        },
                )
            })
    };
    root.ratings.RatedGame {
        game_id: g.game_id,
        set_id: g.set_id,
        town: slugs_of(root.core.Faction.Town),
        mafia: slugs_of(root.core.Faction.Mafia),
        town_score: town_score(g),
        protocol_version: g.protocol_version,
    }
}

// Pure: the leaderboard from the given sets. Only complete sets (every slot has a counted game)
// feed the Elo and the call counts; counted games of other sets are games_in_progress.
function build_rated_board(sets: RatedSet[], computed_at: string, seed: string) -> RatedBoard
    throws baml.errors.InvalidArgument
{
    let complete: GameFile[] = [];
    let sets_complete = 0;
    let in_progress = 0;
    for (let s in sets) {
        let counted = counted_games(s);
        if (counted.length() == s.plan.games.length()) {
            complete = complete.concat(counted);
            sets_complete += 1;
        } else {
            in_progress += counted.length();
        }
    }
    let token_stats = per_model_token_stats(sets);
    let fallback_by_model: map<string, int> = {};
    for (let g in complete) {
        for (let c in g.calls) {
            if (c.fallback) {
                let raw = g.cast.get(c.seat_id) ?? c.requested_model;
                if (raw.length() > 0) {
                    let slug = canonical_model_slug(raw);
                    fallback_by_model.set(slug, (fallback_by_model.get(slug) ?? 0) + 1);
                }
            }
        }
    }
    let void_by_model: map<string, int> = {};
    for (let s in sets) {
        for (let g in s.games) {
            if (is_void(g)) {
                for (let sid in g.cast.keys()) {
                    let raw = g.cast.get(sid) ?? "";
                    if (raw.length() > 0) {
                        let slug = canonical_model_slug(raw);
                        void_by_model.set(slug, (void_by_model.get(slug) ?? 0) + 1);
                    }
                }
            }
        }
    }
    let canonical_calls: map<string, ModelReliability> = {};
    let raw_rel = reliability(complete.flat_map((g) -> { g.calls }));
    for (let k in raw_rel.keys()) {
        let slug = canonical_model_slug(k);
        let add = raw_rel[k];
        let prev = canonical_calls.get(slug)
            ?? ModelReliability {
                calls: 0,
                failed: 0,
            };
        canonical_calls.set(slug, ModelReliability {
            calls: prev.calls + add.calls,
            failed: prev.failed + add.failed,
        });
    }
    let rated_games = complete.map((g) -> { rated_game(g) });
    let solver_fit = if (rated_games.length() == 0) {
        null
    } else {
        root.ratings.fit_town_mafia(rated_games, prior_elo = {})
    };
    let rows: RatedRow[] = if (rated_games.length() == 0) {
        []
    } else {
        root.ratings
            .town_mafia_leaderboard(rated_games, {}, seed, call_counts = canonical_calls)
            .map((r) -> {
                let meta = model_visual_meta(r.model);
                let ts = token_stats.get(r.model);
                RatedRow {
                    entity_id: r.model,
                    display_name: meta.display_label,
                    lab: meta.lab,
                    elo: r.elo,
                    ci_low: r.lo,
                    ci_high: r.hi,
                    town_elo: r.town_elo,
                    town_ci_low: r.town_lo,
                    town_ci_high: r.town_hi,
                    mafia_elo: r.mafia_elo,
                    mafia_ci_low: r.mafia_lo,
                    mafia_ci_high: r.mafia_hi,
                    games: r.games,
                    town_games: r.town_games,
                    town_wins: r.town_wins,
                    mafia_games: r.mafia_games,
                    mafia_wins: r.mafia_wins,
                    draws: r.draws,
                    calls: r.calls,
                    failed_calls: r.failed_calls,
                    fallback_calls: fallback_by_model.get(r.model) ?? 0,
                    void_games: void_by_model.get(r.model) ?? 0,
                    avg_input_tokens: ts?.avg_input_tokens ?? 0.0,
                    avg_output_tokens: ts?.avg_output_tokens ?? 0.0,
                    est_cost_usd: ts?.est_cost_usd,
                    input_price_per_m: ts?.input_price_per_m,
                    output_price_per_m: ts?.output_price_per_m,
                }
            })
    };
    RatedBoard {
        bucket_key: RATED_BUCKET_KEY,
        bucket_label: RATED_BUCKET_LABEL,
        arena: RATED_ARENA,
        ruleset_id: root.core.CLASSIC7_V2_ID,
        total_games: complete.length(),
        sets_complete: sets_complete,
        games_in_progress: in_progress,
        bar_method: if (sets_complete >= root.ratings.MIN_SETS_FOR_RESAMPLE) {
            "resample"
        } else {
            "formula"
        },
        prior_sd_elo: root.ratings.PRIOR_SD_ELO,
        solver_converged: solver_fit?.converged,
        solver_iterations: solver_fit?.iterations,
        void_games: sets
            .flat_map((s) -> { s.games.filter((g) -> { is_void(g) }) })
            .sort_by_key((g) -> { g.game_id })
            .map((g) -> {
                VoidGame {
                    game_id: g.game_id,
                    reason_class: g.outcome?.reason ?? "no_answer",
                }
            }),
        rows: rows,
        computed_at: computed_at,
    }
}

// Reads OUT/rated/plan.json and the set's game files (by name, so temp and calls files are skipped).
function load_rated_set(dir: string) -> RatedSet {
    let rated = `${dir}/${RATED_ARM}`;
    let plan = baml.json.decode<BlockPlanFile>(baml.fs.read(`${rated}/plan.json`));
    let prefix = `${plan.set_id}-${RATED_ARM}-g`;
    RatedSet {
        plan: plan,
        games: baml.fs
            .read_dir(rated)
            .filter((e) -> {
                e.is_file && e.name.starts_with(prefix) && e.name.ends_with(".json")
            })
            .map((e) -> {
                baml.json.decode<GameFile>(baml.fs.read(`${rated}/${e.name}`))
            }),
    }
}

//# Leaderboard file
// Builds the board from one or more set directories; writes FIRST/leaderboard.json atomically.
function rated_leaderboard_file(
    out_dirs_csv: string,
    computed_at: string,
    seed: string = "rated-v1",
) -> string {
    let dirs = split_csv(out_dirs_csv);
    let first = dirs.at(0)
        ?? throw baml.errors.InvalidArgument {
            message: "no set directory given",
        };
    let board = build_rated_board(dirs.map((d) -> { load_rated_set(d) }), computed_at, seed);
    let path = `${first}/${LEADERBOARD_FILE}`;
    write_json(path, board);
    if (board.sets_complete == 0) {
        `${path}: NO complete set yet, rows empty (${board.games_in_progress} games in progress, ${board.void_games.length()} void)`
    } else {
        `${path}: ${board.sets_complete} complete sets, ${board.total_games} games, ${board.rows.length()} rows, ${board.games_in_progress} in progress, ${board.void_games.length()} void`
    }
}

// The game state for the timeline: seats and roles re-created from seed and ruleset, then the
// stored events, tip and outcome attached. Throws unless the stored chain verifies and the
// re-created setup events hash the same as the stored ones (so the seats are the played ones).
// ponytail: seats stay alive; the timeline and WPA walk PlayerEliminated events themselves.
function replay_state(g: GameFile) -> root.core.GameState
    throws baml.errors.InvalidArgument
        | root.core.UnknownRulesetError
        | baml.json.SerializationError
{
    if (!g.chain_valid || !root.core.verify_event_chain(g.events, g.tip_hash).valid) {
        throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: hash chain does not verify; not published`,
        };
    }
    if (!root.core.assert_payload_identity_safe(baml.json.stringify(g.events))) {
        throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: events carry identity keys; not published`,
        };
    }
    let st = root.core.create_game(
        g.game_id,
        g.ruleset_id,
        g.seed,
        challenges = g.events.at(0)?.data.get("challenges") == "true",
        protocol_version = g.protocol_version,
    );
    let setup = st.events.map((e) -> { e.event_hash });
    if (
        g.events.slice(0, setup.length()).map((e) -> {
            e.event_hash
        }) != setup
    ) {
        throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: seed and ruleset do not re-create the stored setup`,
        };
    }
    st.events = g.events;
    st.tip_hash = g.tip_hash;
    st.outcome = g.outcome;
    st.phase = root.core.PhaseKind.Terminal;
    st
}

class PublishedGame {
    summary: root.storage.GameSummaryRow,
    performances: root.ratings.SeatPerformance[],
    bundle_json: string,
    timeline_json: string,
}

class RatingSnapshotRow {
    arena: string,
    bucket_key: string,
    bucket_label: string,
    total_games: int,
    payload_json: string,
    computed_at: string,
}

class PublishRows {
    games: root.storage.GameSummaryRow[],
    seat_performances: root.ratings.SeatPerformance[],
    rating_snapshot: RatingSnapshotRow,
}

// Bundle, timeline, games row and seat rows of one counted game, with the same keys as
// run_live_match. Only honest values: no cost, no vote or claim heuristics, no audio.
function publish_game(g: GameFile, now_iso: string) -> PublishedGame {
    let st = replay_state(g);
    let outcome = g.outcome
        ?? throw baml.errors.InvalidArgument {
            message: `game ${g.game_id}: not finished`,
        };
    let slugs = st.seats.map((s) -> {
        canonical_model_slug(
            g.cast.get(s.seat_id)
                ?? throw baml.errors.InvalidArgument {
                    message: `game ${g.game_id}: no model for ${s.seat_id}`,
                },
        )
    });
    let cast = build_cast_members(st, slugs);
    let timeline = root.core.build_theater_timeline(st, cast);
    let wpa = root.ratings.compute_game_wpa(timeline);
    let bundle_key = `bundles/${g.game_id}.json`;
    let timeline_key = `timelines/${g.game_id}.json`;
    let empty_audio: map<string, string> = {};
    let performances = st.seats.map((s) -> {
        let c = cast[s.seat_index];
        let mine = g.calls.filter((r) -> { r.seat_id == s.seat_id });
        root.ratings.SeatPerformance {
            game_id: g.game_id,
            block_id: g.set_id,
            ruleset_id: g.ruleset_id,
            arena: RATED_ARENA,
            entity_id: c.model_slug,
            display_name: c.model_label,
            lab: c.lab,
            role: c.role,
            faction: c.faction,
            archetype: c.archetype,
            won: if (outcome.winner_faction == "DRAW") {
                0.5
            } else if (outcome.winning_seats.includes(s.seat_id)) {
                1.0
            } else {
                0.0
            },
            cost_usd: 0.0,
            tokens: mine.reduce((a, r) -> { a + (r.completion_tokens ?? 0) }, 0),
            parse_ok: mine.every((r) -> { r.outcome == "ok" }),
            timed_out: false,
            wpa: wpa.seat_wpa.get(s.seat_id) ?? 0.0,
            votes_cast: 0,
            votes_on_evil: 0,
            fake_claims_made: 0,
            fake_claims_believed: 0,
            bussed_teammate: 0,
            persuasion_flips: 0,
        }
    });
    PublishedGame {
        summary: root.storage.GameSummaryRow {
            game_id: g.game_id,
            block_id: g.set_id,
            ruleset_id: g.ruleset_id,
            seed: g.seed,
            arena: RATED_ARENA,
            status: "COMPLETED",
            winner_faction: outcome.winner_faction,
            reason: outcome.reason,
            jester_winner_seat: null,
            tip_hash: g.tip_hash,
            drama_score: wpa.drama_score,
            event_count: g.events.length(),
            player_count: st.seats.length(),
            bundle_r2_key: bundle_key,
            timeline_r2_key: timeline_key,
            has_audio: false,
            audio_clips_count: 0,
            mesh_node_id: null,
            contributor_handle: null,
            cast_json: baml.json.stringify(cast),
            created_at: now_iso,
            completed_at: now_iso,
        },
        performances: performances,
        bundle_json: baml.json.stringify({
            "game_id": g.game_id,
            "ruleset_id": g.ruleset_id,
            "seed": g.seed,
            "arena": RATED_ARENA,
            "tip_hash": g.tip_hash,
            "outcome": g.outcome,
            "cast": cast,
            "events": g.events,
        }),
        timeline_json: baml.json.stringify({
            "timeline": timeline,
            "wpa": wpa,
            "audio_urls": empty_audio,
        }),
    }
}

function write_text(path: string, text: string) -> void throws baml.errors.Io {
    baml.fs.write_atomic(path, text.to_utf8());
}

//# Publish
// Publishes the counted games of one set and the leaderboard snapshot from
// <board_dir or out_dir>/leaderboard.json. Every game is checked before anything is sent.
// dry_run (default) sends nothing and writes what it would send to OUT/publish-preview/.
function publish_set(
    out_dir: string,
    now_iso: string,
    dry_run: bool = true,
    board_dir: string = "",
) -> string {
    let set = load_rated_set(out_dir);
    let board_path = `${if (board_dir) { board_dir } else { out_dir }}/${LEADERBOARD_FILE}`;
    let payload = baml.fs.read(board_path);
    let board = baml.json.decode<RatedBoard>(payload);
    let counted = counted_games(set);
    if (counted.length() != set.plan.games.length()) {
        throw baml.errors.InvalidArgument {
            message: `set ${set.plan.set_id} is not complete (${counted.length()} of ${set.plan.games.length()} slots); not published`,
        };
    }
    let published = counted.map((g) -> { publish_game(g, now_iso) });
    let snapshot = RatingSnapshotRow {
        arena: RATED_ARENA,
        bucket_key: RATED_BUCKET_KEY,
        bucket_label: RATED_BUCKET_LABEL,
        total_games: board.total_games,
        payload_json: payload,
        computed_at: now_iso,
    };
    let counts = `${published.length()} games of ${set.plan.set_id} (${set.plan.games.length()} slots), board ${board.sets_complete} complete sets / ${board.total_games} games`;

    if (dry_run) {
        let preview = `${out_dir}/${PUBLISH_PREVIEW_DIR}`;
        for (let sub in ["bundles", "timelines"]) {
            baml.fs.mkdir(`${preview}/${sub}`, baml.fs.MkdirOptions {
                recursive: true,
            });
        }
        for (let p in published) {
            write_text(`${preview}/${p.summary.bundle_r2_key}`, p.bundle_json);
            write_text(`${preview}/${p.summary.timeline_r2_key}`, p.timeline_json);
        }
        write_json(`${preview}/rows.json`, PublishRows {
            games: published.map((p) -> { p.summary }),
            seat_performances: published.flat_map((p) -> { p.performances }),
            rating_snapshot: snapshot,
        });
        return `dry run, nothing sent: ${counts}; preview in ${preview}`;
    }

    let media = root.storage.MediaStore.from_env();
    if (!media.edge_url || !media.mesh_secret) {
        throw baml.errors.InvalidArgument {
            message: "PADRINO_EDGE_URL and PADRINO_MESH_SECRET must be set to publish",
        };
    }
    let turso = root.storage.TursoClient.from_env();
    for (let p in published) {
        media.put_text(p.summary.bundle_r2_key, "application/json", p.bundle_json);
        media.put_text(
            p.summary.timeline_r2_key,
            "application/json",
            p.timeline_json,
        );
        turso.save_completed_game(p.summary, p.performances);
    }
    turso.save_rating_snapshot(
        snapshot.arena,
        snapshot.bucket_key,
        snapshot.bucket_label,
        snapshot.total_games,
        snapshot.payload_json,
        snapshot.computed_at,
    );
    `published: ${counts}`
}
