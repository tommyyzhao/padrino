// Thin typed Turso (libSQL) HTTP /v2/pipeline client + Edge Media uploader.
// Zero C bindings, zero ORM, single-round-trip transactional batches.

class TursoArg {
    type: string,
    value: string?,
}

class TursoStmt {
    sql: string,
    args: TursoArg[],
}

class TursoError {
    status: int,
    message: string,

    implements baml.ToString {
        function to_string(self) -> string {
            `turso error (${self.status}): ${self.message}`
        }
    }
}

class GameSummaryRow {
    game_id: string,
    block_id: string,
    ruleset_id: string,
    seed: string,
    arena: string,
    status: string,
    winner_faction: string,
    reason: string,
    jester_winner_seat: string?,
    tip_hash: string,
    drama_score: float,
    event_count: int,
    player_count: int,
    bundle_r2_key: string,
    timeline_r2_key: string,
    has_audio: bool,
    audio_clips_count: int,
    mesh_node_id: string?,
    contributor_handle: string?,
    cast_json: string,
    created_at: string,
    completed_at: string,
}

const RATING_SNAPSHOT_SQL = `
    INSERT OR REPLACE INTO rating_snapshots (
                        arena, bucket_key, bucket_label, total_games, payload_json, computed_at
                    ) VALUES (?,?,?,?,?,?)
`;

function sql_text(v: string) -> TursoArg throws never {
    TursoArg {
        type: "text",
        value: v,
    }
}

function sql_nullable_text(v: string?) -> TursoArg throws never {
    if (v != null) {
        TursoArg {
            type: "text",
            value: v,
        }
    } else {
        TursoArg {
            type: "null",
            value: null,
        }
    }
}

function sql_int(v: int) -> TursoArg throws never {
    TursoArg {
        type: "integer",
        value: `${v}`,
    }
}

function sql_float(v: float) -> TursoArg throws never {
    // Guard against NaN / +/-Infinity which are invalid in JSON / Hrana payloads.
    let safe = if (v != v || v > 1.0e308 || v < -1.0e308) {
        0.0
    } else {
        v
    };
    TursoArg {
        type: "float",
        value: `${safe}`,
    }
}

function encode_hrana_arg(a: TursoArg) -> string throws never {
    if (a.type == "null") {
        `{"type":"null"}`
    } else if (a.type == "float") {
        let num = a.value ?? "0.0";
        `{"type":"float","value":${num}}`
    } else {
        let v = root.core.escape_json_str(a.value ?? "");
        `{"type":${root.core.escape_json_str(a.type)},"value":${v}}`
    }
}

function encode_pipeline_body(stmts: TursoStmt[]) -> string throws never {
    let reqs = stmts.map((st) -> {
        let sql_enc = root.core.escape_json_str(st.sql);
        let args_enc = st.args.map((a) -> { encode_hrana_arg(a) }).join(",");
        `{"type":"execute","stmt":{"sql":${sql_enc},"args":[${args_enc}]}}`
    });
    reqs.push(`{"type":"close"}`);
    `{"requests":[${reqs.join(",")}]}`
}

function safe_env(name: string) -> string? throws never {
    baml.env.get(name) catch_all (_) {
        _ => null,
    }
}

class TursoClient {
    base_url: string,
    auth_token: string @trace.redact,

    function from_env() -> Self throws baml.errors.InvalidArgument {
        let url = safe_env("TURSO_DATABASE_URL")
            ?? throw baml.errors.InvalidArgument {
                message: "TURSO_DATABASE_URL not set",
            };
        let tok = safe_env("TURSO_AUTH_TOKEN")
            ?? throw baml.errors.InvalidArgument {
                message: "TURSO_AUTH_TOKEN not set",
            };
        let clean_url = url.replace("libsql://", "https://").trim_end();
        TursoClient {
            base_url: clean_url,
            auth_token: tok,
        }
    }

    function pipeline_raw(self, stmts: TursoStmt[], check_errors: bool = true) -> json
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
    {
        let body = encode_pipeline_body(stmts);
        let req = baml.http.Request.from_url(`${self.base_url}/v2/pipeline`)
            .set_method("POST")
            .set_headers({
                "authorization": `Bearer ${self.auth_token}`,
                "content-type": "application/json",
            })
            .set_body(body)
            .set_timeout(baml.time.Duration.from_seconds(25));
        let resp = baml.http.send(req);
        let text = resp.text();
        if (!resp.ok()) {
            throw TursoError {
                status: resp.status_code,
                message: text.slice(0, 400),
            };
        }
        let parsed = baml.json.parse(text);
        if (check_errors) {
            let empty_res: json[] = [];
            let results: json[] = baml.json.to<json[]>(
                baml.json.path(parsed, ".results") catch_all (_) {
                    _ => baml.json.from(empty_res),
                },
            ) catch_all (_) {
                _ => empty_res,
            };
            for (let r in results) {
                let kind = baml.json.path_or<string>(r, ".type", "");
                if (kind == "error") {
                    let msg = baml.json.path_or<string>(r, ".error.message", "turso_sql_error");
                    throw TursoError {
                        status: 200,
                        message: msg.slice(0, 400),
                    };
                }
            }
        }
        parsed
    }

    function ensure_schema(self) -> int
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
    {
        let stmts = TURSO_SCHEMA_STATEMENTS.map((s) -> { TursoStmt { sql: s, args: [] } });
        // Idempotent schema migrations may include ALTER TABLE statements on existing columns.
        self.pipeline_raw(stmts, check_errors = false);
        stmts.length()
    }

    function save_completed_game(
        self,
        summary: GameSummaryRow,
        performances: root.ratings.SeatPerformance[],
    ) -> void
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
    {
        let stmts: TursoStmt[] = [
            TursoStmt {
                sql: "BEGIN",
                args: [],
            },
            TursoStmt {
                sql: `
                    INSERT OR REPLACE INTO games (
                                        game_id, block_id, ruleset_id, seed, arena, status,
                                        winner_faction, reason, jester_winner_seat, tip_hash,
                                        drama_score, event_count, player_count,
                                        bundle_r2_key, timeline_r2_key, has_audio, audio_clips_count,
                                        mesh_node_id, contributor_handle, cast_json, created_at, completed_at
                                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                `,
                args: [
                    sql_text(summary.game_id),
                    sql_text(summary.block_id),
                    sql_text(summary.ruleset_id),
                    sql_text(summary.seed),
                    sql_text(summary.arena),
                    sql_text(summary.status),
                    sql_text(summary.winner_faction),
                    sql_text(summary.reason),
                    sql_nullable_text(summary.jester_winner_seat),
                    sql_text(summary.tip_hash),
                    sql_float(summary.drama_score),
                    sql_int(summary.event_count),
                    sql_int(summary.player_count),
                    sql_text(summary.bundle_r2_key),
                    sql_text(summary.timeline_r2_key),
                    sql_int(if (summary.has_audio) { 1 } else { 0 }),
                    sql_int(summary.audio_clips_count),
                    sql_nullable_text(summary.mesh_node_id),
                    sql_nullable_text(summary.contributor_handle),
                    sql_text(summary.cast_json),
                    sql_text(summary.created_at),
                    sql_text(summary.completed_at),
                ],
            },
        ];

        let idx = 0;
        for (let p in performances) {
            let sid = root.core.seat_id_for_index(idx);
            stmts.push(TursoStmt {
                sql: `
                    INSERT OR REPLACE INTO seat_performances (
                                        game_id, block_id, ruleset_id, arena, seat_id,
                                        entity_id, display_name, lab, role, faction, archetype,
                                        won, cost_usd, tokens, parse_ok, timed_out, wpa,
                                        votes_cast, votes_on_evil, fake_claims_made,
                                        fake_claims_believed, bussed_teammate, persuasion_flips
                                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                `,
                args: [
                    sql_text(p.game_id),
                    sql_text(p.block_id),
                    sql_text(p.ruleset_id),
                    sql_text(p.arena),
                    sql_text(sid),
                    sql_text(p.entity_id),
                    sql_text(p.display_name),
                    sql_text(p.lab),
                    sql_text(p.role),
                    sql_text(p.faction),
                    sql_text(p.archetype),
                    sql_float(p.won),
                    sql_float(p.cost_usd),
                    sql_int(p.tokens),
                    sql_int(if (p.parse_ok) { 1 } else { 0 }),
                    sql_int(if (p.timed_out) { 1 } else { 0 }),
                    sql_float(p.wpa),
                    sql_int(p.votes_cast),
                    sql_int(p.votes_on_evil),
                    sql_int(p.fake_claims_made),
                    sql_int(p.fake_claims_believed),
                    sql_int(p.bussed_teammate),
                    sql_int(p.persuasion_flips),
                ],
            });
            idx += 1;
        }
        stmts.push(TursoStmt {
            sql: "COMMIT",
            args: [],
        });
        self.pipeline_raw(stmts);
    }

    function save_rating_snapshots(
        self,
        boards: root.ratings.BucketLeaderboard[],
        computed_at: string,
    ) -> void
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
            | baml.json.SerializationError
    {
        let stmts = boards.map((b) -> {
            let payload = baml.json.stringify(b);
            TursoStmt {
                sql: RATING_SNAPSHOT_SQL,
                args: [
                    sql_text(b.arena),
                    sql_text(b.bucket_key),
                    sql_text(b.bucket_label),
                    sql_int(b.total_games),
                    sql_text(payload),
                    sql_text(computed_at),
                ],
            }
        });
        if (stmts.length() > 0) {
            self.pipeline_raw(stmts);
        }
    }

    // One snapshot row from a ready payload (the rated leaderboard file).
    function save_rating_snapshot(
        self,
        arena: string,
        bucket_key: string,
        bucket_label: string,
        total_games: int,
        payload_json: string,
        computed_at: string,
    ) -> void
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
    {
        self.pipeline_raw([
            TursoStmt {
                sql: RATING_SNAPSHOT_SQL,
                args: [
                    sql_text(arena),
                    sql_text(bucket_key),
                    sql_text(bucket_label),
                    sql_int(total_games),
                    sql_text(payload_json),
                    sql_text(computed_at),
                ],
            },
        ]);
    }

    function load_seat_performances(self, arena: string) -> root.ratings.SeatPerformance[]
        throws TursoError
            | baml.errors.Io
            | baml.errors.Timeout
            | baml.errors.InvalidArgument
            | baml.json.ParseError
            | baml.json.PathError
            | baml.json.DecodeError
    {
        let raw = self.pipeline_raw([
            TursoStmt {
                sql: `
                    SELECT game_id, block_id, ruleset_id, arena, entity_id, display_name, lab,
                                                 role, faction, archetype, won, cost_usd, tokens, parse_ok, timed_out,
                                                 wpa, votes_cast, votes_on_evil, fake_claims_made,
                                                 fake_claims_believed, bussed_teammate, persuasion_flips
                                          FROM seat_performances WHERE arena = ?
                `,
                args: [sql_text(arena)],
            },
        ]);
        let rows_json = baml.json.path(raw, ".results[0].response.result.rows");
        let rows = baml.json.to<json[][]>(rows_json);
        let out: root.ratings.SeatPerformance[] = [];
        for (let row in rows) {
            let str_at = (i: int) -> string {
                let cell = row.at(i);
                if (cell == null) {
                    return "";
                }
                baml.json.path_or<string>(cell, ".value", "")
            };
            let int_at = (i: int) -> int {
                let s = str_at(i);
                baml.Int.parse(s) catch (e) {
                    _ => 0,
                }
            };
            let flt_at = (i: int) -> float {
                let cell = row.at(i);
                if (cell == null) {
                    return 0.0;
                }
                let as_f = baml.json.path_or<float>(cell, ".value", -999999.0);
                if (as_f > -999998.0) {
                    return as_f;
                }
                let s = baml.json.path_or<string>(cell, ".value", "0.0");
                baml.Float.parse(s) catch (e) {
                    _ => 0.0,
                }
            };
            out.push(root.ratings.SeatPerformance {
                game_id: str_at(0),
                block_id: str_at(1),
                ruleset_id: str_at(2),
                arena: str_at(3),
                entity_id: str_at(4),
                display_name: str_at(5),
                lab: str_at(6),
                role: str_at(7),
                faction: str_at(8),
                archetype: str_at(9),
                won: flt_at(10),
                cost_usd: flt_at(11),
                tokens: int_at(12),
                parse_ok: int_at(13) != 0,
                timed_out: int_at(14) != 0,
                wpa: flt_at(15),
                votes_cast: int_at(16),
                votes_on_evil: int_at(17),
                fake_claims_made: int_at(18),
                fake_claims_believed: int_at(19),
                bussed_teammate: int_at(20),
                persuasion_flips: int_at(21),
            });
        }
        out
    }
}

// Uploads artifacts (game bundle JSON, Noir timeline JSON, TTS audio) to Cloudflare R2
// via the Edge Worker's authenticated /internal/media/{key} route, or writes locally when
// PADRINO_LOCAL_MEDIA_DIR is set (dev/offline mode).
class MediaStore {
    edge_url: string?,
    mesh_secret: string? @trace.redact,
    local_dir: string?,

    function from_env() -> Self throws never {
        MediaStore {
            edge_url: safe_env("PADRINO_EDGE_URL"),
            mesh_secret: safe_env("PADRINO_MESH_SECRET"),
            local_dir: safe_env("PADRINO_LOCAL_MEDIA_DIR"),
        }
    }

    function put_text(self, key: string, content_type: string, body: string) -> string
        throws baml.errors.Io | baml.errors.Timeout | baml.errors.InvalidArgument
    {
        let local = self.local_dir;
        if (local != null && local.length() > 0) {
            let safe_name = key.replace_all("/", "__");
            let full = `${local}/${safe_name}`;
            baml.fs.write(full, body);
        }
        let edge = self.edge_url;
        let secret = self.mesh_secret;
        if (edge != null && edge.length() > 0 && secret != null && secret.length() > 0) {
            let req = baml.http.Request.from_url(`${edge}/internal/media/${key}`)
                .set_method("PUT")
                .set_headers({
                    "authorization": `Bearer ${secret}`,
                    "content-type": content_type,
                })
                .set_body(body)
                .set_timeout(baml.time.Duration.from_seconds(30));
            let resp = baml.http.send(req);
            if (!resp.ok()) {
                throw baml.errors.Io {
                    message: `R2 edge upload failed (${resp.status_code}) for ${key}`,
                };
            }
        }
        key
    }

    // Uploads base64-encoded binary media (e.g. Opus/WAV TTS audio clip) via Edge Worker decoder.
    function put_base64_media(self, key: string, content_type: string, b64: string) -> string
        throws baml.errors.Io | baml.errors.Timeout | baml.errors.InvalidArgument
    {
        let local = self.local_dir;
        if (local != null && local.length() > 0) {
            let safe_name = key.replace_all("/", "__");
            baml.fs.write(`${local}/${safe_name}.b64`, b64);
        }
        let edge = self.edge_url;
        let secret = self.mesh_secret;
        if (edge != null && edge.length() > 0 && secret != null && secret.length() > 0) {
            let req = baml.http.Request.from_url(`${edge}/internal/media-b64/${key}`)
                .set_method("PUT")
                .set_headers({
                    "authorization": `Bearer ${secret}`,
                    "content-type": "text/plain",
                    "x-media-content-type": content_type,
                })
                .set_body(b64)
                .set_timeout(baml.time.Duration.from_seconds(30));
            let resp = baml.http.send(req);
            if (!resp.ok()) {
                throw baml.errors.Io {
                    message: `R2 edge b64 upload failed (${resp.status_code}) for ${key}`,
                };
            }
        }
        key
    }
}
