// Single-binary BAML HTTP/WS Server & Outbound Personal Compute Mesh Worker.
// Runs identically on:
//   - This Mac / TZM2 (aarch64-apple-darwin)
//   - dogian.tail08b617.ts.net (linux-musl)
//   - redmi-k20-pro-premium-edition.tail08b617.ts.net (aarch64-unknown-linux-musl / Termux)
//   - Cloudflare Container Fallback (x86_64-unknown-linux-musl, scale-to-zero)

class IngestBundleRequest {
    game_id: string,
    ruleset_id: string,
    seed: string,
    tip_hash: string,
    events: root.core.GameEvent[],
}

class MeshJob {
    lease_id: string,
    epoch: int?,
    kind: string,
    payload_json: string,
}

function pad2(n: int) -> string throws never {
    if (n < 10) {
        `0${n}`
    } else {
        `${n}`
    }
}

function pad4(n: int) -> string throws never {
    if (n < 10) {
        `000${n}`
    } else if (n < 100) {
        `00${n}`
    } else if (n < 1000) {
        `0${n}`
    } else {
        `${n}`
    }
}

// Formats a Unix epoch timestamp (seconds) as UTC ISO-8601 (Howard Hinnant civil_from_days).
function unix_secs_to_iso(secs: int) -> string throws never {
    let s = if (secs < 0) { 0 } else { secs };
    let z = (s / 86400) + 719468;
    let era = z / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y0 = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if (mp < 10) { mp + 3 } else { mp - 9 };
    let y = if (m <= 2) { y0 + 1 } else { y0 };
    let rem = s % 86400;
    let hh = rem / 3600;
    let mm = rem % 3600 / 60;
    let ss = rem % 60;
    `${pad4(y)}-${pad2(m)}-${pad2(d)}T${pad2(hh)}:${pad2(mm)}:${pad2(ss)}Z`
}

// Wall-clock UTC ISO-8601 timestamp for server/CLI boundary audit metadata (never used in ns_core).
function current_utc_iso() -> string throws never {
    let ms = baml.time.Instant.now().to_timestamp_milliseconds().to_int() catch_all (_) {
        _ => 0,
    };
    unix_secs_to_iso(ms / 1000)
}

function resolve_now_iso(explicit_iso: string) -> string throws never {
    let trimmed = explicit_iso.trim();
    if (trimmed.length() > 0) {
        trimmed
    } else {
        current_utc_iso()
    }
}

function json_response(status: int, body: string) -> baml.http.Response throws never {
    baml.http.Response.new(
        status,
        {
            "content-type": "application/json; charset=utf-8",
            "access-control-allow-origin": "*",
            "cache-control": "no-store",
        },
        body.to_utf8(),
    )
}

function text_response(status: int, body: string) -> baml.http.Response throws never {
    baml.http.Response.new(
        status,
        {
            "content-type": "text/plain; charset=utf-8",
            "access-control-allow-origin": "*",
        },
        body.to_utf8(),
    )
}

function handle_ingest_bundle(raw_body: string) -> baml.http.Response throws never {
    if (raw_body.byte_length() > 10 * 1024 * 1024) {
        return json_response(413, `{"error":"bundle_too_large"}`);
    }
    if (!root.core.assert_payload_identity_safe(raw_body)) {
        return json_response(422, `{"error":"unsafe_payload_provenance_key"}`);
    }
    let req = baml.json.decode<IngestBundleRequest>(raw_body) catch_all (e) {
        _ => {
            return json_response(
                422,
                `{"error":"invalid_schema","detail":${root.core.escape_json_str(`${e}`)}}`,
            );
        },
    };
    let spec_ok = (root.core.get_ruleset(req.ruleset_id) catch_all (_) {
        _ => null,
    }) != null;
    if (!spec_ok) {
        return json_response(422, `{"error":"unknown_ruleset"}`);
    }
    let check = root.core.verify_event_chain(req.events, req.tip_hash);
    if (!check.valid) {
        return json_response(
            422,
            `{"error":"hash_chain_mismatch","reason":${root.core.escape_json_str(check.reason ?? "invalid")}}`,
        );
    }
    let has_terminal = req.events.some((ev) -> { ev.event_type == "GameTerminated" });
    if (!has_terminal) {
        return json_response(422, `{"error":"inconsistent_terminal"}`);
    }
    json_response(
        200,
        `{"ok":true,"game_id":${root.core.escape_json_str(req.game_id)},"verified_events":${req.events.length()},"tip_hash":${root.core.escape_json_str(req.tip_hash)},"arena":"CommunityFederated"}`,
    )
}

function recompute_all_arena_ratings(now_iso: string) -> string throws never {
    let turso = root.storage.TursoClient.from_env() catch_all (e) {
        _ => {
            return `{"ok":false,"error":${root.core.escape_json_str(`${e}`)}}`;
        },
    };
    let arenas = ["RawModel", "OpenAgent", "CommunityFederated"];
    let total_boards = 0;
    for (let arena in arenas) {
        let perfs: root.ratings.SeatPerformance[] = turso
            .load_seat_performances(arena) catch_all (_) {
                _ => [],
            };
        if (perfs.length() == 0) {
            continue;
        }
        let boards: root.ratings.BucketLeaderboard[] = root.ratings.compute_multi_bucket_suite(
            perfs,
            arena,
            bootstrap_samples = 40,
            provisional_threshold = 6,
        ) catch_all (_) {
            _ => [],
        };
        turso.save_rating_snapshots(boards, now_iso) catch_all (_) {
            _ => null,
        };
        total_boards += boards.length();
    }
    `{"ok":true,"boards_updated":${total_boards},"computed_at":${root.core.escape_json_str(now_iso)}}`
}

function handle_http_request(req: baml.http.ServerRequest) -> baml.http.Response throws never {
    let path = req.url.split("?").at(0) ?? req.url;

    if (req.method == "OPTIONS") {
        return baml.http.Response.new(
            204,
            {
                "access-control-allow-origin": "*",
                "access-control-allow-methods": "GET, POST, PUT, OPTIONS",
                "access-control-allow-headers": "authorization, content-type",
            },
            "".to_utf8(),
        );
    }

    if (path == "/healthz" || path == "/") {
        return json_response(
            200,
            `{"status":"ok","engine":"padrino-baml-v2","rulesets":["classic7_v1","salem15_v1"]}`,
        );
    }

    if (path == "/join.txt") {
        return text_response(200, render_join_txt());
    }

    if (path == "/api/v1/rulesets") {
        let specs = root.core.all_ruleset_ids().filter_map((id) -> {
            root.core.get_ruleset(id) catch_all (_) {
                _ => null,
            }
        });
        let body = baml.json.stringify({ "rulesets": specs }) catch_all (_) {
            _ => `{"rulesets":[]}`,
        };
        return json_response(200, body);
    }

    if (path == "/desk/ingest" && req.method == "POST") {
        return handle_ingest_bundle(req.body);
    }

    // Internal execution endpoint (fail-closed: requires non-empty PADRINO_MESH_SECRET)
    if (path == "/internal/execute" && req.method == "POST") {
        let expected = root.storage.safe_env("PADRINO_MESH_SECRET");
        if (expected == null || expected.length() == 0) {
            return json_response(401, `{"error":"mesh_secret_not_configured"}`);
        }
        let auth = req.headers.get("authorization") ?? "";
        if (auth != `Bearer ${expected}`) {
            return json_response(401, `{"error":"unauthorized"}`);
        }
        let parsed = baml.json.parse(req.body) catch_all (_) {
            _ => {
                return json_response(400, `{"error":"invalid_json"}`);
            },
        };
        let kind = baml.json.path_or<string>(parsed, ".kind", "");
        let now_iso = resolve_now_iso(baml.json.path_or<string>(parsed, ".now_iso", ""));
        if (kind == "recompute_ratings") {
            return json_response(200, recompute_all_arena_ratings(now_iso));
        }
        if (kind == "run_match") {
            let spec_node = baml.json.path<json>(parsed, ".spec") catch_all (_) {
                _ => parsed,
            };
            let spec_str = baml.json.stringify(spec_node) catch_all (_) {
                _ => "{}",
            };
            let mspec = baml.json.decode<root.llm.MatchSpec>(spec_str) catch_all (e) {
                _ => {
                    return json_response(
                        422,
                        `{"error":"invalid_match_spec","detail":${root.core.escape_json_str(`${e}`)}}`,
                    );
                },
            };
            let media = root.storage.MediaStore.from_env();
            let completed = root.llm.run_live_match(mspec, media, now_iso) catch_all (e) {
                _ => {
                    return json_response(
                        500,
                        `{"error":"match_execution_failed","detail":${root.core.escape_json_str(`${e}`)}}`,
                    );
                },
            };
            let turso = root.storage.TursoClient.from_env() catch_all (_) {
                _ => null,
            };
            if (turso != null) {
                turso.ensure_schema() catch_all (_) {
                    _ => 0,
                };
                turso.save_completed_game(completed.summary, completed.performances) catch_all (_) {
                    _ => null,
                };
            }
            let out_json = baml.json.stringify(completed.summary) catch_all (_) {
                _ => `{"ok":true}`,
            };
            return json_response(200, out_json);
        }
        return json_response(400, `{"error":"unknown_job_kind"}`);
    }

    json_response(404, `{"error":"not_found"}`)
}

// Starts the standalone BAML HTTP server (loopback-only by default for safety).
function serve_http(bind_addr: string = "127.0.0.1:8080") -> void throws baml.errors.Io {
    let srv = baml.http.Server.bind(bind_addr);
    log.info(`Padrino BAML v2 server listening on ${srv.addr()}`);
    srv.serve((req) -> { handle_http_request(req) });
}

// Outbound lease-pull personal compute mesh worker daemon.
// Runs identically on this Mac (priority 1), dogian (priority 2), and redmi-k20-pro (priority 3).
function run_mesh_worker_loop(
    edge_url: string,
    node_id: string,
    priority: int = 1,
    gateway_url: string = "http://127.0.0.1:20130/v1",
    poll_interval_ms: int = 4000,
    max_iterations: int = 0,
) -> string throws never {
    let secret = root.storage.safe_env("PADRINO_MESH_SECRET") ?? "";
    let gw_key = root.storage.safe_env("PADRINO_GATEWAY_API_KEY") ?? "local-gateway";
    let tts_key = root.storage.safe_env("GEMINI_API_KEY")
        ?? root.storage.safe_env("PADRINO_TTS_GEMINI_API_KEY");
    let media = root.storage.MediaStore.from_env();
    let iter = 0;

    log.info(
        `Padrino Mesh Worker online: node=${node_id} priority=${priority} edge=${edge_url}`,
    );

    while (max_iterations == 0 || iter < max_iterations) {
        iter += 1;

        // 1. Send heartbeat + claim next available lease from Cloudflare Edge DeskDO
        let hb_body = baml.json.stringify({
            "node_id": node_id,
            "priority": priority,
            "capabilities": ["classic7_v1", "salem15_v1", "ratings_fit", "gemini_tts"],
            "host_platform": baml.sys.platform(),
        }) catch_all (_) {
            _ => "{}",
        };

        let req = baml.http.Request.from_url(`${edge_url}/internal/mesh/claim`)
            .set_method("POST")
            .set_headers({
                "authorization": `Bearer ${secret}`,
                "content-type": "application/json",
            })
            .set_body(hb_body)
            .set_timeout(baml.time.Duration.from_seconds(15));

        let resp = baml.http.send(req) catch_all (e) {
            _ => {
                log.warn(`mesh claim error: ${e}`);
                null
            },
        };

        if (resp != null && resp.status_code == 200) {
            let txt = resp.text() catch_all (_) {
                _ => "",
            };
            let job = baml.json.decode<MeshJob>(txt) catch_all (_) {
                _ => null,
            };
            if (job != null && job.lease_id.length() > 0) {
                log.info(`claimed mesh lease ${job.lease_id} (${job.kind})`);
                let now_iso = current_utc_iso();
                let result_str = if (job.kind == "recompute_ratings") {
                    recompute_all_arena_ratings(now_iso)
                } else if (job.kind == "run_match") {
                    let parsed = baml.json.parse(job.payload_json) catch_all (_) {
                        _ => null,
                    };
                    let m_id = if (parsed != null) {
                        baml.json.path_or<string>(parsed, ".game_id", `mesh-${job.lease_id}`)
                    } else {
                        `mesh-${job.lease_id}`
                    };
                    let rs = if (parsed != null) {
                        baml.json.path_or<string>(parsed, ".ruleset_id", root.core.CLASSIC7_ID)
                    } else {
                        root.core.CLASSIC7_ID
                    };
                    let sd = if (parsed != null) {
                        baml.json.path_or<string>(parsed, ".seed", m_id)
                    } else {
                        m_id
                    };
                    let models = if (parsed != null) {
                        baml.json.to<string[]>(
                            baml.json.path(parsed, ".models") catch_all (_) {
                                _ => baml.json.from(["haiku-class"]),
                            },
                        ) catch_all (_) {
                            _ => ["haiku-class"],
                        }
                    } else {
                        ["haiku-class"]
                    };
                    let mspec = root.llm.MatchSpec {
                        game_id: m_id,
                        block_id: sd,
                        ruleset_id: rs,
                        seed: sd,
                        arena: "RawModel",
                        model_slugs: models,
                        gateway_base_url: gateway_url,
                        gateway_api_key: gw_key,
                        mesh_node_id: node_id,
                        contributor_handle: null,
                        synthesize_tts: true,
                        tts_api_key: tts_key,
                        tts_model: "gemini-3.8-flash-tts",
                        max_tts_clips: 18,
                    };
                    let done = root.llm.run_live_match(mspec, media, now_iso) catch_all (e) {
                        _ => {
                            log.error(`mesh match failed: ${e}`);
                            null
                        },
                    };
                    if (done != null) {
                        let turso = root.storage.TursoClient.from_env() catch_all (_) {
                            _ => null,
                        };
                        if (turso != null) {
                            turso.save_completed_game(
                                done.summary,
                                done.performances,
                            ) catch_all (_) {
                                _ => null,
                            };
                        }
                        recompute_all_arena_ratings(current_utc_iso());
                        baml.json.stringify(done.summary) catch_all (_) {
                            _ => `{"ok":true}`,
                        }
                    } else {
                        `{"ok":false,"error":"match_failed"}`
                    }
                } else {
                    `{"ok":false,"error":"unknown_job_kind"}`
                };

                // Report completion back to DeskDO with epoch fencing
                let ack = baml.http.Request.from_url(`${edge_url}/internal/mesh/complete`)
                    .set_method("POST")
                    .set_headers({
                        "authorization": `Bearer ${secret}`,
                        "content-type": "application/json",
                    })
                    .set_body(
                        baml.json.stringify({
                            "lease_id": job.lease_id,
                            "node_id": node_id,
                            "epoch": job.epoch ?? 0,
                            "result": result_str,
                        }) catch_all (_) {
                            _ => "{}",
                        },
                    )
                    .set_timeout(baml.time.Duration.from_seconds(15));
                baml.http.send(ack) catch_all (_) {
                    _ => null,
                };
            }
        }

        if (max_iterations == 0 || iter < max_iterations) {
            baml.sys.sleep(baml.time.Duration.from_milliseconds(poll_interval_ms));
        }
    }

    `worker_stopped:${node_id}:${iter}`
}
