// Chat v2 game loop (classic7_v2) with the failed-call rule (PLAN.md section 8, owner 2026-12-04):
// no_answer / time_limit: up to 3 retries, then the game is void and the slot replayed.
// unusable_answer: one retry, then the engine's fallback action. One attempt is one model call.

// Per-call time limit, owner 2026-12-04: catches hung calls only, never a working slow model.
// 16,384 tokens at the slowest steady rate seen in the pilot (about 30 tokens/s) is about 550 s.
const V2_CALL_TIME_LIMIT_SECONDS = 600;
const V2_MAX_IN_FLIGHT = 8;
const V2_MAX_TOKENS = 16384;
const NO_ANSWER_RETRIES = 3;
const OTHER_RETRIES = 1;
// Wait before retries 1, 2, 3 of a provider failure, so a short outage does not void the game.
const NO_ANSWER_WAITS_MS: int[] = [30000, 60000, 120000];

// Milliseconds to wait before the next attempt, after `no_answers` provider failures so far and
// a last outcome of `outcome`. Only provider-failure retries wait.
function wait_before_retry(outcome: string, no_answers: int, waits_ms: int[]) -> int {
    if (!is_provider_failure(outcome) || no_answers > NO_ANSWER_RETRIES) {
        return 0;
    }
    waits_ms.at(no_answers - 1) ?? 0
}

// One finished wave of seat decisions, handed to the game's on_wave callback.
class WaveReport {
    game_id: string,
    day: int,
    phase: string,
    round: int,
    wall_ms: int,
    records: CallRecord[],
}

type WaveSink = (WaveReport) -> void throws unknown;

const DEFAULT_GATEWAY_URL = "http://127.0.0.1:20130/v1";

function resolve_gateway_url(explicit_url: string) -> string throws never {
    if (explicit_url.trim().length() > 0) {
        explicit_url.trim()
    } else {
        root.storage.safe_env("PADRINO_GATEWAY_URL") ?? DEFAULT_GATEWAY_URL
    }
}

// What a model caller gets for one attempt.
class SeatCall {
    slug: string,
    seat_id: string,
    obs: root.core.Observation,
    messages: ai.PromptMessage[],
    temperature: float,
    top_p: float,
}

type ModelCaller = (SeatCall) -> GatewayAnswer throws unknown;

class HttpReply {
    status: int,
    body: string,
}

type Transport = (baml.http.Request) -> HttpReply throws unknown;

// The gateway: base URL ending in /v1, key, per-call time limit, and how requests are sent
// (injectable for tests). Slugs starting with LOCAL_PREFIX go to local_url instead, without the
// key or the gateway header; the model field is the slug after the prefix.
class Gateway {
    url: string,
    key: string @trace.redact,
    time_limit_s: int,
    transport: Transport,
    // Base URL for local/ slugs; null or "" when the lineup has none.
    local_url: string?,
}

const LOCAL_PREFIX = "local/";

// Throws before any call when a local slug has nowhere to go.
function check_local_url(slugs: string[], local_url: string?) -> void
    throws baml.errors.InvalidArgument
{
    let local = slugs.filter((s) -> { s.starts_with(LOCAL_PREFIX) });
    if (local.length() > 0 && !local_url) {
        throw baml.errors.InvalidArgument {
            message: `local_url is empty but the lineup has local slugs: ${local.join(", ")}`,
        };
    }
}

class ChatMessage {
    role: string,
    content: string,
}

class ChatBody {
    model: string,
    messages: ChatMessage[],
    stream: bool,
    temperature: float,
    top_p: float,
    max_tokens: int,
}

function http_transport(req: baml.http.Request) -> HttpReply
    throws baml.errors.Io | baml.errors.Timeout | baml.errors.InvalidArgument
{
    let resp = baml.http.send(req);
    HttpReply {
        status: resp.status_code,
        body: resp.text(),
    }
}

function live_gateway(url: string, time_limit_s: int, local_url: string) -> Gateway
    throws baml.errors.InvalidArgument
{
    let key = root.storage.safe_env("PADRINO_GATEWAY_API_KEY")
        ?? throw baml.errors.InvalidArgument {
            message: "PADRINO_GATEWAY_API_KEY is not set",
        };
    Gateway {
        url: url,
        key: key,
        time_limit_s: time_limit_s,
        transport: (req) -> { http_transport(req) },
        local_url: local_url,
    }
}

// One chat-completions call. Throws on HTTP errors (no_answer) and bodies that are not a
// chat-completions answer; the time limit surfaces as baml.errors.Timeout (time_limit).
function gateway_chat(gw: Gateway, body: ChatBody) -> GatewayAnswer throws unknown {
    let local = body.model.starts_with(LOCAL_PREFIX);
    check_local_url([body.model], gw.local_url);
    let url = if (local) { gw.local_url ?? "" } else { gw.url };
    let headers: map<string, string> = if (local) {
        { "content-type": "application/json" }
    } else {
        {
            "content-type": "application/json",
            "authorization": `Bearer ${gw.key}`,
        }
    };
    let sent = if (local) {
        ChatBody {
            ...body,
            model: body.model.slice(LOCAL_PREFIX.length(), body.model.length()),
        }
    } else {
        body
    };
    let req = baml.http.Request.from_url(`${url}/chat/completions`)
        .set_method("POST")
        .set_headers(headers)
        .set_body(baml.json.stringify(sent))
        .set_timeout(baml.time.Duration.from_seconds(gw.time_limit_s));
    let reply = (gw.transport)(req);
    if (reply.status < 200 || reply.status > 299) {
        throw ai.errors.ProviderError {
            provider: "gateway",
            message: `HTTP ${reply.status}`,
            error_type: null,
            error_code: null,
            raw_body: null,
            status_code: reply.status,
        };
    }
    parse_gateway_body(reply.body)
}

// SSE streaming keeps HTTP headers flowing during long reasoning turns (avoiding upstream
// 60s header timeouts) while parse_gateway_body reassembles text, model, and usage cleanly.
function use_sse_stream(slug: string) -> bool throws never {
    !slug.starts_with(LOCAL_PREFIX) && !slug.starts_with("muse/")
}

function gateway_caller(gw: Gateway) -> ModelCaller {
    (c: SeatCall) -> GatewayAnswer {
        gateway_chat(gw, ChatBody {
            model: c.slug,
            messages: c.messages.map((m) -> {
                ChatMessage {
                    role: m.role,
                    content: m.content,
                }
            }),
            stream: use_sse_stream(c.slug),
            temperature: c.temperature,
            top_p: c.top_p,
            max_tokens: V2_MAX_TOKENS,
        })
    }
}

class TryResult {
    attempt: CallTry,
    out: V2TurnOutput?,
    action: root.core.ActionKind?,
    target_seat: string?,
}

function hash_messages(msgs: ai.PromptMessage[]) -> string throws never {
    let serialized = msgs
        .map((m) -> {
            `${root.core.escape_json_str(m.role)}:${root.core.escape_json_str(m.content)}`
        })
        .join(",");
    root.core.sha256_hex(`[${serialized}]`)
}

function failed_try(outcome: string, answer: GatewayAnswer?, latency_ms: int) -> TryResult {
    TryResult {
        attempt: CallTry {
            outcome: outcome,
            resolved_model: answer?.model,
            prompt_tokens: answer?.prompt_tokens,
            completion_tokens: answer?.completion_tokens,
            latency_ms: latency_ms,
            response_sha256: if (answer != null) {
                root.core.sha256_hex(answer.text)
            } else {
                null
            },
        },
        out: null,
        action: null,
        target_seat: null,
    }
}

// Action and target are legal for this seat. The Doctor may protect themself.
function v2_answer_legal(
    obs: root.core.Observation,
    kind: root.core.ActionKind,
    target: string?,
) -> bool {
    if (!obs.legal_actions.includes(kind)) {
        return false;
    }
    if (!v2_needs_target(kind)) {
        return true;
    }
    match (target) {
        null => false,
        let t: string => obs.legal_targets.includes(t)
            || (kind == root.core.ActionKind.Protect && t == obs.your_seat),
    }
}

// One attempt: one model call, then the checks that decide its outcome class.
function try_once(
    call: SeatCall,
    caller: ModelCaller,
    spec: ai.FunctionSpec<V2TurnOutput>,
    pinned: string?,
) -> TryResult {
    let started = baml.time.Instant.now();
    let elapsed = () -> int {
        started.elapsed().to_milliseconds().to_int() catch_all (_) {
            _ => -1,
        }
    };
    let answer = caller(call) catch_all (e) {
        _ => {
            return failed_try(classify_call_error(e), null, elapsed());
        },
    };
    let ms = elapsed();
    if (!matches_pinned(pinned, answer.model)) {
        return failed_try("no_answer", answer, ms);
    }
    let out = spec.parse(answer.text) catch_all (_) {
        _ => {
            return failed_try("unusable_answer", answer, ms);
        },
    };
    let kind: root.core.ActionKind? = parse_v2_action(out.action, call.obs.phase);
    let resolved_target = resolve_v2_target_seat(call.obs, out.target);
    // A challenge that is not allowed (closed round, challenges off, bad or missing target) is
    // ignored as the engine would: the message stands, as Noop with no target.
    if (
        kind == root.core.ActionKind.Challenge
            && call.obs.phase == root.core.PhaseKind.DayDiscussion
            && !v2_answer_legal(call.obs, root.core.ActionKind.Challenge, resolved_target)
    ) {
        kind = root.core.ActionKind.Noop;
        resolved_target = null;
    }
    if (kind == null || !v2_answer_legal(call.obs, kind, resolved_target)) {
        return failed_try("unusable_answer", answer, ms);
    }
    TryResult {
        attempt: CallTry {
            outcome: "ok",
            resolved_model: answer.model,
            prompt_tokens: answer.prompt_tokens,
            completion_tokens: answer.completion_tokens,
            latency_ms: ms,
            response_sha256: root.core.sha256_hex(answer.text),
        },
        out: out,
        action: kind,
        target_seat: resolved_target,
    }
}

function v2_submission(
    seat_id: string,
    action: root.core.ActionKind,
    target_seat: string?,
    out: V2TurnOutput?,
    reason: string?,
) -> root.core.TurnSubmission {
    root.core.TurnSubmission {
        actor_seat: seat_id,
        action: action,
        target_seat: target_seat,
        secondary_target: null,
        public_message: out?.public_message ?? "",
        private_message: out?.private_message ?? "",
        whisper_target: null,
        whisper_text: "",
        last_will_update: null,
        death_note: null,
        rationale_summary: out?.rationale_summary ?? "",
        forged_will_text: null,
        forged_role: null,
        coerced: reason != null,
        coercion_reason: reason,
    }
}

// Result of one seat decision (all its attempts).
class SeatDecision {
    seat_id: string,
    submission: root.core.TurnSubmission,
    memory: string,
    record: CallRecord,
    // "ok", "fallback" or "void".
    result: string,
}

class V2Game {
    state: root.core.GameState,
    spec: root.core.RulesetSpec,
    brief: string,
    cast: map<string, string>,
    pinned: map<string, string>,
    caller: ModelCaller,
    sem: baml.sync.Semaphore,
    memory: map<string, string>,
    calls: CallRecord[],
    void_call: CallRecord?,
    retry_waits_ms: int[],
    on_wave: WaveSink?,

    function over(self) -> bool {
        self.state.outcome != null
    }

    // All attempts for one seat. Reads state only; the caller applies the results.
    function decide_seat(self, seat_id: string) -> SeatDecision
        throws baml.errors.InvalidArgument
            | reflect.errors.CompilationError
            | ai.errors.PromptRenderError
    {
        let mem = self.memory.get(seat_id) ?? "";
        let obs = root.core.build_observation(self.state, seat_id, memory = mem);
        let dossier = render_v2_observation(obs);
        if (!root.core.assert_payload_identity_safe(dossier)) {
            throw baml.errors.InvalidArgument {
                message: `observation for ${seat_id} carries identity keys`,
            };
        }
        let spec = DecideV2Turn@spec(obs.phase.to_string(), self.brief, dossier);
        let slug = self.cast.get(seat_id) ?? "";
        let call = SeatCall {
            slug: slug,
            seat_id: seat_id,
            obs: obs,
            messages: spec.prompt().messages(),
            temperature: self.spec.temperature,
            top_p: self.spec.top_p,
        };
        let pinned = self.pinned.get(slug);
        let tries: TryResult[] = [];
        let no_answer = 0;
        let other = 0;
        while (no_answer <= NO_ANSWER_RETRIES && other <= OTHER_RETRIES) {
            let t = try_once(call, self.caller, spec, pinned);
            tries.push(t);
            match (t.attempt.outcome) {
                "ok" => break,
                "no_answer" | "time_limit" => {
                    no_answer += 1;
                },
                _ => {
                    other += 1;
                },
            }
            // ponytail: the waiting seat keeps its concurrency slot; fine at 7 seats and 8 slots.
            let wait = wait_before_retry(t.attempt.outcome, no_answer, self.retry_waits_ms);
            if (wait > 0 && other <= OTHER_RETRIES) {
                baml.sys.sleep(baml.time.Duration.from_milliseconds(wait));
            }
        }
        let last = tries[tries.length() - 1];
        let outcome = last.attempt.outcome;
        let result = match (outcome) {
            "ok" => "ok",
            _ => after_retries(outcome),
        };
        let record = CallRecord {
            seat_id: seat_id,
            phase: obs.phase.to_string(),
            requested_model: slug,
            resolved_model: last.attempt.resolved_model,
            attempts: tries.length(),
            outcome: outcome,
            fallback: result == "fallback",
            prompt_tokens: sum_reported(tries.map((t) -> { t.attempt.prompt_tokens })),
            completion_tokens: sum_reported(tries.map((t) -> { t.attempt.completion_tokens })),
            latency_ms: tries.reduce((a, t) -> { a + t.attempt.latency_ms }, 0),
            prompt_sha256: hash_messages(call.messages),
            response_sha256: last.attempt.response_sha256,
            tries: tries.map((t) -> { t.attempt }),
        };
        let kind = last.action;
        let submission = if (kind != null) {
            v2_submission(seat_id, kind, last.target_seat, last.out, null)
        } else {
            v2_submission(
                seat_id,
                root.core.fallback_action(obs.phase),
                null,
                null,
                outcome,
            )
        };
        let next_mem = match (last.out) {
            null => mem,
            let o: V2TurnOutput =>
                root.core.truncate_text(o.memory_update, self.spec.memory_max_chars),
        };
        SeatDecision {
            seat_id: seat_id,
            submission: submission,
            memory: next_mem,
            record: record,
            result: result,
        }
    }

    // Decides the seats at once (at most V2_MAX_IN_FLIGHT calls in flight), hands the wave's
    // records to on_wave, then records CallFailed for each fallback and GameVoided when a seat got
    // no answer. Empty when void.
    function decide(self, seat_ids: string[]) -> root.core.TurnSubmission[] {
        let started = baml.time.Instant.now();
        let sem = self.sem;
        let futures = seat_ids.map((sid) -> {
            spawn with sem {
                self.decide_seat(sid)
            }
        });
        let decisions: SeatDecision[] = await baml.future.all(futures);
        let phase = self.state.phase;
        let sink = self.on_wave;
        if (sink != null) {
            sink(WaveReport {
                game_id: self.state.game_id,
                day: self.state.day,
                phase: phase.to_string(),
                round: self.state.discussion_round,
                wall_ms: started.elapsed().to_milliseconds().to_int() catch_all (_) {
                    _ => -1,
                },
                records: decisions.map((d) -> { d.record }),
            });
        }
        for (let d in decisions) {
            self.calls.push(d.record);
            self.memory.set(d.seat_id, d.memory);
            if (d.result == "fallback") {
                root.core.record_call_failed(
                    self.state,
                    d.seat_id,
                    phase,
                    d.record.outcome,
                    d.record.attempts,
                    d.submission.action,
                );
            }
        }
        let voided = decisions.find((d) -> { d.result == "void" });
        if (voided != null) {
            self.void_call = voided.record;
            root.core.record_game_voided(self.state, voided.record.outcome);
            return [];
        }
        decisions.map((d) -> { d.submission })
    }

    function living(self) -> string[] {
        self.state.seats.filter((s) -> { s.alive }).map((s) -> {
            s.seat_id
        })
    }

    // Mafia chat: each living Mafia speaks in seeded order, after the previous message is applied.
    function mafia_chat(self, day: int) -> void {
        let mafia = self.state.seats
            .filter((s) -> { s.alive && s.faction == root.core.Faction.Mafia })
            .map((s) -> { s.seat_id });
        for (let sid in root.core.mafia_chat_order(self.state.seed, day, mafia)) {
            let subs = self.decide([sid]);
            if (self.over()) {
                return;
            }
            root.core.apply_mafia_chat(self.state, self.spec, subs);
        }
    }

    function discussion(self, day: int) -> void {
        let round = 1;
        while (round <= self.spec.discussion_rounds_per_day) {
            root.core.advance_phase(
                self.state,
                root.core.PhaseKind.DayDiscussion,
                day,
                next_round = round,
            );
            let subs = self.decide(self.living());
            if (self.over()) {
                return;
            }
            root.core.apply_day_discussion_round(self.state, self.spec, subs);
            let challenged = root.core.challenged_seats(self.state);
            if (challenged.length() > 0) {
                root.core.advance_phase(
                    self.state,
                    root.core.PhaseKind.DayReply,
                    day,
                    next_round = round,
                );
                let replies = self.decide(challenged);
                if (self.over()) {
                    return;
                }
                root.core.apply_day_reply(self.state, self.spec, replies);
            }
            round += 1;
        }
    }

    // Nomination, defence and vote. Ends the game when the trial is terminal.
    function trial(self, day: int) -> void {
        root.core.advance_phase(self.state, root.core.PhaseKind.DayNomination, day);
        let noms = self.decide(self.living());
        if (self.over()) {
            return;
        }
        let nominee = root.core.apply_day_nomination(self.state, self.spec, noms);
        if let nom: string = nominee {
            root.core.advance_phase(self.state, root.core.PhaseKind.DayDefense, day);
            let def = self.decide([nom]);
            if (self.over()) {
                return;
            }
            root.core.apply_day_defense(self.state, self.spec, def[0]);
            root.core.advance_phase(self.state, root.core.PhaseKind.DayTrialVote, day);
            let votes = self.decide(self.living().filter((s) -> { s != nom }));
            if (self.over()) {
                return;
            }
            root.core.apply_day_trial_vote(self.state, self.spec, votes);
            root.core.finalize_if_terminal(self.state, self.spec);
        }
    }

    function night_actions(self, day: int, rng: root.core.SeededRng) -> void {
        root.core.advance_phase(self.state, root.core.PhaseKind.NightActions, day);
        let actors = self.state.seats
            .filter((s) -> {
                root.core
                    .legal_actions_for_seat(self.state, s)
                    .some((a) -> { a != root.core.ActionKind.Noop })
            })
            .map((s) -> { s.seat_id });
        let subs = self.decide(actors);
        if (self.over()) {
            return;
        }
        let by_seat: map<string, root.core.TurnSubmission> = {};
        for (let sub in subs) {
            by_seat.set(sub.actor_seat, sub);
        }
        root.core.commit_night_resolution(self.state, self.spec, by_seat, rng);
    }

    function night(self, day: int, rng: root.core.SeededRng) -> void {
        root.core.advance_phase(self.state, root.core.PhaseKind.NightMafiaChat, day);
        self.mafia_chat(day);
        if (self.over()) {
            return;
        }
        self.night_actions(day, rng);
    }
}

class V2GameResult {
    state: root.core.GameState,
    // seat id -> requested model slug
    cast: map<string, string>,
    calls: CallRecord[],
    // The decision that voided the game, if any.
    void_call: CallRecord?,
}

// Plays one classic7_v2 game. `pinned` maps slug -> model name pinned at the test call.
// `on_wave` receives each wave's call records as soon as the wave ends.
function run_v2_game(
    game_id: string,
    plan: root.core.GamePlan,
    challenges: bool,
    pinned: map<string, string>,
    caller: ModelCaller,
    retry_waits_ms: int[] = NO_ANSWER_WAITS_MS,
    on_wave: WaveSink? = null,
    // Stated in the brief; the caller enforces it.
    time_limit_s: int = V2_CALL_TIME_LIMIT_SECONDS,
) -> V2GameResult {
    let ruleset_id = root.core.CLASSIC7_V2_ID;
    let state = root.core.create_game(
        game_id,
        ruleset_id,
        plan.seed,
        challenges = challenges,
        protocol_version = protocol_version(ruleset_id, challenges, time_limit_s),
    );
    let slugs = root.core.seat_order_for(state.seats.map((s) -> { s.role }), plan);
    let cast: map<string, string> = {};
    for (let s in state.seats) {
        cast.set(s.seat_id, slugs[s.seat_index]);
    }
    let g = V2Game {
        state: state,
        spec: root.core.get_ruleset(ruleset_id),
        brief: v2_rules_brief(ruleset_id, challenges, time_limit_s),
        cast: cast,
        pinned: pinned,
        caller: caller,
        sem: baml.sync.Semaphore.new(V2_MAX_IN_FLIGHT),
        memory: {},
        calls: [],
        void_call: null,
        retry_waits_ms: retry_waits_ms,
        on_wave: on_wave,
    };
    let rng = root.core.SeededRng.new(`${plan.seed}:night_rng`);

    //# Opening Night (Night 0): Mafia chat, then opening night actions (kill, protect, check)
    // so Day 1 opens with a real night result and Sheriff clue instead of blind greetings.
    g.mafia_chat(0);
    if (!g.over()) {
        g.night_actions(0, rng);
    }
    let day = 1;
    state.day = day;
    if (!g.over()) {
        root.core.finalize_if_terminal(state, g.spec);
    }
    while (day <= g.spec.max_days && !g.over()) {
        //# Day: discussion rounds with replies, then the trial
        g.discussion(day);
        if (!g.over()) {
            g.trial(day);
        }
        if (g.over()) {
            break;
        }
        //# Night: two-beat Mafia chat, then all night actions
        g.night(day, rng);
        if (g.over()) {
            break;
        }
        day += 1;
        state.day = day;
        root.core.finalize_if_terminal(state, g.spec);
    }
    if (!g.over()) {
        root.core.finalize_if_terminal(state, g.spec);
    }
    V2GameResult {
        state: state,
        cast: cast,
        calls: g.calls,
        void_call: g.void_call,
    }
}
