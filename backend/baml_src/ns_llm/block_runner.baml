// Block runner for classic7_v2 sets: test call per model, block plan, games one after another.
// Files (BUILD_CONTRACT.md "Block runner files"): OUT/preflight.json, OUT/<arm>/plan.json,
// OUT/<arm>/<game_id>.json, OUT/voids.jsonl. Every file except voids.jsonl is written atomically.

const MAX_SLOT_ATTEMPTS = 6;
const BLOCK_MAFIA_OFFSET = 1;
const PREFLIGHT_PROMPT = "Reply with the single word OK.";
const RATED_ARM = "rated";

class PreflightRow {
    slug: string,
    ok: bool,
    // The model name the gateway returned; pinned for the block.
    model: string?,
    prompt_tokens: int?,
    completion_tokens: int?,
    latency_ms: int,
    reason_class: string?,
}

class PreflightFile {
    models: PreflightRow[],
}

class BlockPlanFile {
    set_id: string,
    set_seed: string,
    arm: string,
    challenges: bool,
    // Per-call time limit in seconds; run_block refuses another value.
    time_limit_s: int,
    // Where local/ slugs are sent (absent or "" when none); run_block refuses another value.
    local_url: string?,
    protocol_version: string,
    models: string[],
    games: root.core.GamePlan[],
}

class GameFile {
    game_id: string,
    set_id: string,
    game_index: int,
    attempt: int,
    arm: string,
    ruleset_id: string,
    seed: string,
    protocol_version: string,
    tip_hash: string,
    chain_valid: bool,
    outcome: root.core.GameOutcome?,
    cast: map<string, string>,
    events: root.core.GameEvent[],
    calls: CallRecord[],
}

class VoidLine {
    game_id: string,
    slot: int,
    attempt: int,
    reason_class: string,
    seat_id: string?,
    requested_model: string?,
}

function arm_challenges(arm: string) -> bool throws baml.errors.InvalidArgument {
    match (arm) {
        // Rated games run without challenges (owner, 2026-12-04): in pilot-20261203 lineup4 they
        // turned executions toward the most-challenged seat and Town lost 6 of 7.
        "a" | "rated" => false,
        "b" => true,
        _ => throw baml.errors.InvalidArgument {
            message: `arm must be "a" or "rated" (challenges off), or "b" (challenges on), got "${arm}"`,
        },
    }
}

function split_csv(csv: string) -> string[] {
    csv.split(",").map((s) -> { s.trim() }).filter((s) -> {
        s.length() > 0
    })
}

function write_json<T>(path: string, value: T) -> void
    throws baml.errors.Io | baml.json.SerializationError
{
    baml.fs.write_atomic(path, baml.json.stringify(value, indent = 2).to_utf8());
}

function slot_game_id(set_id: string, arm: string, index: int, attempt: int) -> string {
    `${set_id}-${arm}-g${index}-a${attempt}`
}

//# Test call
function preflight_with(out_dir: string, slugs: string[], gw: Gateway) -> PreflightFile {
    check_local_url(slugs, gw.local_url);
    let sem = baml.sync.Semaphore.new(V2_MAX_IN_FLIGHT);
    let futures = slugs.map((slug) -> {
        spawn with sem {
            let started = baml.time.Instant.now();
            let ms = () -> int {
                started.elapsed().to_milliseconds().to_int() catch_all (_) {
                    _ => -1,
                }
            };
            let body = ChatBody {
                model: slug,
                messages: [
                    ChatMessage {
                        role: "user",
                        content: PREFLIGHT_PROMPT,
                    },
                ],
                stream: use_sse_stream(slug),
                temperature: 0.7,
                top_p: 1.0,
                max_tokens: V2_MAX_TOKENS,
            };
            let answer = gateway_chat(gw, body) catch_all (e) {
                _ => {
                    return PreflightRow {
                        slug: slug,
                        ok: false,
                        model: null,
                        prompt_tokens: null,
                        completion_tokens: null,
                        latency_ms: ms(),
                        reason_class: classify_call_error(e),
                    };
                },
            };
            let ok = answer.text.trim().length() > 0;
            PreflightRow {
                slug: slug,
                ok: ok,
                model: answer.model,
                prompt_tokens: answer.prompt_tokens,
                completion_tokens: answer.completion_tokens,
                latency_ms: ms(),
                reason_class: if (ok) { null } else { "unusable_answer" },
            }
        }
    });
    let rows: PreflightRow[] = await baml.future.all(futures);
    let file = PreflightFile { models: rows };
    baml.fs.mkdir(out_dir, baml.fs.MkdirOptions { recursive: true });
    write_json(`${out_dir}/preflight.json`, file);
    file
}

const PREFLIGHT_BLOAT_WARN_TOKENS = 250;

// One short fixed request per slug; writes OUT/preflight.json. Returns the slugs that failed.
function preflight(
    out_dir: string,
    models_csv: string,
    gateway_url: string = "",
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string throws baml.errors.Io | baml.json.SerializationError | baml.errors.InvalidArgument {
    let file = preflight_with(
        out_dir,
        split_csv(models_csv),
        live_gateway(resolve_gateway_url(gateway_url), time_limit_s, local_url),
    );
    let bloated = file.models
        .filter((r) -> {
            r.ok && (r.prompt_tokens ?? 0) > PREFLIGHT_BLOAT_WARN_TOKENS
        })
        .map((r) -> { `${r.slug}(${r.prompt_tokens ?? 0})` });
    if (bloated.length() > 0) {
        log.warn(
            `preflight prompt_tokens > ${PREFLIGHT_BLOAT_WARN_TOKENS}: ${bloated.join(", ")}`,
        );
    }
    let failed = file.models.filter((r) -> { !r.ok }).map((r) -> { r.slug });
    if (failed.length() == 0) {
        `preflight ok: ${file.models.length()} models`
    } else {
        `preflight FAILED for: ${failed.join(", ")}`
    }
}

//# Plan
// Writes OUT/<arm>/plan.json: 7 games, Mafia offset 1, first index 0. Same set_seed gives both
// arms the same seeds and roles.
function plan_block_file(
    out_dir: string,
    arm: string,
    set_id: string,
    set_seed: string,
    models_csv: string,
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string
    throws baml.errors.InvalidArgument
        | baml.errors.Io
        | baml.json.SerializationError
        | root.core.UnknownRulesetError
        | reflect.errors.CompilationError
        | ai.errors.PromptRenderError
{
    let challenges = arm_challenges(arm);
    let models = split_csv(models_csv);
    let plan = BlockPlanFile {
        set_id: set_id,
        set_seed: set_seed,
        arm: arm,
        challenges: challenges,
        time_limit_s: time_limit_s,
        local_url: if (local_url) { local_url } else { null },
        protocol_version: protocol_version(root.core.CLASSIC7_V2_ID, challenges, time_limit_s),
        models: models,
        games: root.core.plan_block(set_id, set_seed, models, BLOCK_MAFIA_OFFSET, 0),
    };
    let dir = `${out_dir}/${arm}`;
    baml.fs.mkdir(dir, baml.fs.MkdirOptions { recursive: true });
    write_json(`${dir}/plan.json`, plan);
    `${dir}/plan.json: ${plan.games.length()} games`
}

// Writes OUT/rated/plan.json: the 21-game rated set (root.core.plan_set), challenges off.
function plan_set_file(
    out_dir: string,
    set_id: string,
    set_seed: string,
    models_csv: string,
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string
    throws baml.errors.InvalidArgument
        | baml.errors.Io
        | baml.json.SerializationError
        | root.core.UnknownRulesetError
        | reflect.errors.CompilationError
        | ai.errors.PromptRenderError
{
    let arm = RATED_ARM;
    let challenges = arm_challenges(arm);
    let models = split_csv(models_csv);
    let plan = BlockPlanFile {
        set_id: set_id,
        set_seed: set_seed,
        arm: arm,
        challenges: challenges,
        time_limit_s: time_limit_s,
        local_url: if (local_url) { local_url } else { null },
        protocol_version: protocol_version(root.core.CLASSIC7_V2_ID, challenges, time_limit_s),
        models: models,
        games: root.core.plan_set(set_id, set_seed, models),
    };
    let dir = `${out_dir}/${arm}`;
    baml.fs.mkdir(dir, baml.fs.MkdirOptions { recursive: true });
    write_json(`${dir}/plan.json`, plan);
    `${dir}/plan.json: ${plan.games.length()} games`
}

// Writes OUT/rated/plan.json: a mixed-pool balanced rated set (any pool of >= 7 models), challenges off.
function plan_mixed_pool_file(
    out_dir: string,
    set_id: string,
    set_seed: string,
    models_csv: string,
    game_count: int = 28,
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string
    throws baml.errors.InvalidArgument
        | baml.errors.Io
        | baml.json.SerializationError
        | root.core.UnknownRulesetError
        | reflect.errors.CompilationError
        | ai.errors.PromptRenderError
{
    let arm = RATED_ARM;
    let challenges = arm_challenges(arm);
    let models = split_csv(models_csv);
    let plan = BlockPlanFile {
        set_id: set_id,
        set_seed: set_seed,
        arm: arm,
        challenges: challenges,
        time_limit_s: time_limit_s,
        local_url: if (local_url) { local_url } else { null },
        protocol_version: protocol_version(root.core.CLASSIC7_V2_ID, challenges, time_limit_s),
        models: models,
        games: root.core.plan_mixed_pool(set_id, set_seed, models, game_count),
    };
    let dir = `${out_dir}/${arm}`;
    baml.fs.mkdir(dir, baml.fs.MkdirOptions { recursive: true });
    write_json(`${dir}/plan.json`, plan);
    `${dir}/plan.json: ${plan.games.length()} games (${models.length()}-model mixed pool)`
}

// Pinned model names from preflight.json; throws when a block model did not pass.
function pinned_from_preflight(out_dir: string, models: string[]) -> map<string, string> {
    let pre = baml.json.decode<PreflightFile>(baml.fs.read(`${out_dir}/preflight.json`));
    let pinned: map<string, string> = {};
    for (let slug in models) {
        let row = pre.models.find((r) -> { r.slug == slug });
        if (row == null || !row.ok) {
            throw baml.errors.InvalidArgument {
                message: `block refuses to start: ${slug} did not pass preflight`,
            };
        }
        let m = row.model;
        if (m != null) {
            pinned.set(slug, m);
        }
    }
    pinned
}

function read_game(path: string) -> GameFile? {
    if (!baml.fs.exists(path)) {
        return null;
    }
    baml.json.decode<GameFile>(baml.fs.read(path))
}

function append_line(path: string, line: string) -> void
    throws baml.errors.Io | baml.errors.InvalidArgument
{
    let f = baml.fs.open(path, "a");
    defer {
        f.close() catch_all (_) {
            _ => null,
        }
    }
    f.write(`${line}\n`);
}

// One stdout line per finished wave. May name slugs; events never do.
function wave_line(w: WaveReport) -> string {
    let slowest = w.records
        .map((r) -> { r })
        .sort_by_key((r) -> { 0 - r.latency_ms })
        .at(0);
    let ok = w.records.filter((r) -> { r.outcome == "ok" }).length();
    let fallback = w.records.filter((r) -> { r.fallback }).length();
    let void = w.records.length() - ok - fallback;
    let slow = if (slowest != null) {
        `${slowest.requested_model} ${slowest.latency_ms}ms`
    } else {
        "-"
    };
    `${w.game_id} day=${w.day} phase=${w.phase} round=${w.round} calls=${w.records.length()} wall=${w.wall_ms}ms slowest=${slow} ok=${ok} fallback=${fallback} void=${void}`
}

// Appends each wave's records to calls_path, one JSON line each, and prints a progress line.
function wave_writer(calls_path: string) -> WaveSink {
    (w: WaveReport) -> void {
        for (let r in w.records) {
            append_line(calls_path, baml.json.stringify(r));
        }
        baml.io.print(`${wave_line(w)}\n`);
    }
}

// Plays one slot until a game that is not void is written; skips it when already finished.
// Returns true when a game was played in this run.
function run_slot(
    out_dir: string,
    plan: BlockPlanFile,
    gp: root.core.GamePlan,
    pinned: map<string, string>,
    caller: ModelCaller,
    retry_waits_ms: int[],
) -> bool {
    let dir = `${out_dir}/${plan.arm}`;
    let attempt = 1;
    let played = false;
    while (attempt <= MAX_SLOT_ATTEMPTS) {
        let game_id = slot_game_id(plan.set_id, plan.arm, gp.game_index, attempt);
        let path = `${dir}/${game_id}.json`;
        let existing = read_game(path);
        let winner = if (existing != null) {
            existing.outcome?.winner_faction
        } else {
            let calls_path = `${dir}/${game_id}.calls.jsonl`;
            if (baml.fs.exists(calls_path)) {
                // A killed run left calls without a game file: keep them aside, start clean.
                baml.fs.rename(
                    calls_path,
                    `${calls_path}.killed-${baml.time.Instant.now().to_timestamp_milliseconds()}`,
                );
            }
            let res = run_v2_game(
                game_id,
                gp,
                plan.challenges,
                pinned,
                caller,
                retry_waits_ms = retry_waits_ms,
                on_wave = wave_writer(calls_path),
                time_limit_s = plan.time_limit_s,
            );
            let st = res.state;
            write_json(path, GameFile {
                game_id: game_id,
                set_id: plan.set_id,
                game_index: gp.game_index,
                attempt: attempt,
                arm: plan.arm,
                ruleset_id: st.ruleset_id,
                seed: st.seed,
                protocol_version: plan.protocol_version,
                tip_hash: st.tip_hash,
                chain_valid: root.core.verify_event_chain(st.events, st.tip_hash).valid,
                outcome: st.outcome,
                cast: res.cast,
                events: st.events,
                calls: res.calls,
            });
            played = true;
            if (st.outcome?.winner_faction == "VOID") {
                append_line(
                    `${out_dir}/voids.jsonl`,
                    baml.json.stringify(VoidLine {
                        game_id: game_id,
                        slot: gp.game_index,
                        attempt: attempt,
                        reason_class: st.outcome?.reason ?? "no_answer",
                        seat_id: res.void_call?.seat_id,
                        requested_model: res.void_call?.requested_model,
                    }),
                );
            }
            st.outcome?.winner_faction
        };
        if (winner != "VOID") {
            return played;
        }
        attempt += 1;
    }
    throw baml.errors.InvalidArgument {
        message: `slot ${plan.set_id}-${plan.arm}-g${gp.game_index} voided ${MAX_SLOT_ATTEMPTS} times; block stopped`,
    };
}

// Plays the planned slots in order. max_games > 0 stops after that many slots (finished or not).
function run_block_with(
    out_dir: string,
    arm: string,
    caller: ModelCaller,
    max_games: int = 0,
    retry_waits_ms: int[] = NO_ANSWER_WAITS_MS,
    // The limit the caller enforces; must equal the plan's.
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string {
    let plan = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out_dir}/${arm}/plan.json`));
    if (time_limit_s != plan.time_limit_s) {
        throw baml.errors.InvalidArgument {
            message: `time_limit_s ${time_limit_s} differs from the plan's ${plan.time_limit_s}; block refuses to run`,
        };
    }
    let plan_local = plan.local_url ?? "";
    if (local_url != plan_local) {
        throw baml.errors.InvalidArgument {
            message: `local_url "${local_url}" differs from the plan's "${plan_local}"; block refuses to run`,
        };
    }
    check_local_url(plan.models, local_url);
    let pinned = pinned_from_preflight(out_dir, plan.models);
    let slots = if (max_games > 0) {
        plan.games.slice(0, max_games)
    } else {
        plan.games
    };
    let played = 0;
    for (let gp in slots) {
        if (run_slot(out_dir, plan, gp, pinned, caller, retry_waits_ms)) {
            played += 1;
        }
    }
    `${out_dir}/${arm}: ${slots.length()} slots, ${played} played in this run`
}

//# Run
function run_block(
    out_dir: string,
    arm: string,
    gateway_url: string = "",
    max_games: int = 0,
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
    local_url: string = "",
) -> string {
    run_block_with(
        out_dir,
        arm,
        gateway_caller(
            live_gateway(resolve_gateway_url(gateway_url), time_limit_s, local_url),
        ),
        max_games = max_games,
        time_limit_s = time_limit_s,
        local_url = local_url,
    )
}
