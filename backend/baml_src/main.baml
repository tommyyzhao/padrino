// Padrino v2 — Pure-BAML CLI & Packed Binary Entrypoints.
// Pack into a standalone native binary via:
//   baml pack -f serve -f worker -f run_match -f init_db -f recompute_ratings -f ci_verify -o padrino

function serve(bind: string = "127.0.0.1:8080") -> void throws baml.errors.Io {
    root.server.serve_http(bind_addr = bind);
}

function worker(
    edge_url: string = "https://padrino.tz.mt",
    node_id: string = "mac-local",
    priority: int = 1,
    gateway_url: string = "",
    poll_interval_ms: int = 4000,
    max_iterations: int = 0,
) -> string throws never {
    root.server.run_mesh_worker_loop(
        edge_url,
        node_id,
        priority = priority,
        gateway_url = root.llm.resolve_gateway_url(gateway_url),
        poll_interval_ms = poll_interval_ms,
        max_iterations = max_iterations,
    )
}

function init_db() -> string
    throws root.storage.TursoError
        | baml.errors.Io
        | baml.errors.Timeout
        | baml.errors.InvalidArgument
        | baml.json.ParseError
{
    let turso = root.storage.TursoClient.from_env();
    let applied = turso.ensure_schema();
    `turso_schema_ready:${applied}_statements`
}

function recompute_ratings(now_iso: string = "") -> string throws never {
    root.server.recompute_all_arena_ratings(root.server.resolve_now_iso(now_iso))
}

function run_match(
    game_id: string,
    ruleset_id: string = "classic7_v1",
    seed: string = "seed-001",
    block_id: string = "",
    models_csv: string = "haiku-class,ag/gemini-4-hydrogen,cerebras/gpt-oss-120b,clinepass/cline-pass/deepseek-v4.1-flash-1017,minimax/MiniMax-M3.1-Flash,muse/muse-spark-1.3,clinepass/cline-pass/glm-5.3-flash",
    gateway_url: string = "",
    mesh_node_id: string = "mac-local",
    synthesize_tts: bool = false,
    max_tts_clips: int = 16,
    now_iso: string = "",
) -> string
    throws root.core.UnknownRulesetError
        | baml.errors.InvalidArgument
        | baml.json.SerializationError
        | baml.errors.Io
        | baml.errors.Timeout
        | root.storage.TursoError
        | baml.json.ParseError
{
    let slugs = models_csv
        .split(",")
        .map((s) -> { s.trim() })
        .filter((s) -> { s.length() > 0 });
    let gw_key = root.storage.safe_env("PADRINO_GATEWAY_API_KEY") ?? "local-gateway";
    let tts_key = root.storage.safe_env("GEMINI_API_KEY")
        ?? root.storage.safe_env("PADRINO_TTS_GEMINI_API_KEY");
    let media = root.storage.MediaStore.from_env();
    let effective_block = if (block_id.length() > 0) {
        block_id
    } else {
        seed
    };

    let mspec = root.llm.MatchSpec {
        game_id: game_id,
        block_id: effective_block,
        ruleset_id: ruleset_id,
        seed: seed,
        arena: "RawModel",
        model_slugs: slugs,
        gateway_base_url: root.llm.resolve_gateway_url(gateway_url),
        gateway_api_key: gw_key,
        mesh_node_id: mesh_node_id,
        contributor_handle: null,
        synthesize_tts: synthesize_tts,
        tts_api_key: tts_key,
        tts_model: root.storage.safe_env("PADRINO_TTS_MODEL") ?? "gemini-3.8-flash-tts",
        max_tts_clips: max_tts_clips,
    };

    let done = root.llm.run_live_match(mspec, media, root.server.resolve_now_iso(now_iso));
    let turso = root.storage.TursoClient.from_env() catch_all (_) {
        _ => null,
    };
    if (turso != null) {
        turso.ensure_schema();
        turso.save_completed_game(done.summary, done.performances);
    }
    baml.json.stringify(done.summary)
}

// BAML-native CI/CD release verification entrypoint.
function ci_verify() -> string
    throws root.core.UnknownRulesetError
        | baml.errors.InvalidArgument
        | baml.json.SerializationError
{
    let g7 = root.core.run_scripted_fuzz_game("ci-c7", root.core.CLASSIC7_ID, "ci-seed-c7");
    let g15 = root.core.run_scripted_fuzz_game("ci-s15", root.core.SALEM15_ID, "ci-seed-s15");
    let v7 = root.core.verify_event_chain(g7.events, g7.tip_hash);
    let v15 = root.core.verify_event_chain(g15.events, g15.tip_hash);
    let join_ok = root.server
        .render_join_txt()
        .includes("JOIN THE PADRINO BENCHMARK");
    if (!v7.valid || !v15.valid || !join_ok) {
        throw baml.errors.InvalidArgument {
            message: "CI verification gate failed",
        };
    }
    baml.json.stringify({
        "ok": true,
        "classic7_events": g7.events.length(),
        "salem15_events": g15.events.length(),
        "classic7_tip": g7.tip_hash,
        "salem15_tip": g15.tip_hash,
    })
}
