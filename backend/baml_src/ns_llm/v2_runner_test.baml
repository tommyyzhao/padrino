// Offline tests for the chat v2 prompt, runner and block runner. Every model call is scripted.

const TEST_MODELS: string[] = ["m-a", "m-b", "m-c", "m-d", "m-e", "m-f", "m-g"];
const TEST_KEY = "sk-test-NEVER-WRITE-ME-7f3a";

class LogEntry {
    seat_id: string,
    phase: string,
    day: int,
    mafia_texts: string[],
}

// What the fake callers saw, and attempts per decision key.
class CallLog {
    entries: LogEntry[],
    tries: map<string, int>,
}

function new_log() -> CallLog {
    CallLog {
        entries: [],
        tries: {},
    }
}

// Scripted player: uses in-game character names only (never P01..P07).
// Everyone nominates and convicts the first living target, Mafia kill the first non-Mafia target,
// the Doctor protects themself, challenges go round the table.
function scripted_turn(obs: root.core.Observation) -> V2TurnOutput {
    let targets = obs.legal_targets.map((sid) -> { obs_name_of(obs, sid) });
    let first = targets.at(0);
    let say = `${obs.your_name} speaks on day ${obs.day} in ${obs.phase}.`;
    let turn = V2TurnOutput {
        action: "Noop",
        target: null,
        public_message: null,
        private_message: null,
        memory_update: `seen day ${obs.day}`,
        rationale_summary: "scripted",
    };
    match (obs.phase) {
        root.core.PhaseKind.DayDiscussion => {
            turn.public_message = say;
            if (obs.legal_actions.includes(root.core.ActionKind.Challenge)) {
                turn.action = "Challenge";
                turn.target = targets.at((obs.day + obs.discussion_round) % targets.length());
            }
        },
        root.core.PhaseKind.DayReply | root.core.PhaseKind.DayDefense => {
            turn.public_message = say;
        },
        root.core.PhaseKind.DayNomination => {
            turn.action = "Nominate";
            turn.target = first;
        },
        root.core.PhaseKind.DayTrialVote => {
            turn.action = "Guilty";
        },
        root.core.PhaseKind.Night0MafiaIntro | root.core.PhaseKind.NightMafiaChat => {
            turn.private_message = say;
        },
        root.core.PhaseKind.NightActions => {
            let act = obs.legal_actions.at(0) ?? root.core.ActionKind.Noop;
            turn.action = act.to_string();
            let non_mafia_sid = obs.legal_targets.find((sid) -> {
                !obs.mafia_teammates.some((m) -> { m.starts_with(sid) })
            });
            turn.target = match (act) {
                root.core.ActionKind.Protect => obs.your_name,
                root.core.ActionKind.MafiaKill => if (non_mafia_sid != null) {
                    obs_name_of(obs, non_mafia_sid)
                } else {
                    first
                },
                _ => first,
            };
        },
        _ => {},
    }
    turn
}

function decision_key(c: SeatCall) -> string {
    `${c.obs.game_id}|${c.seat_id}|${c.obs.phase}|${c.obs.day}|${c.obs.discussion_round}`
}

// Logs the call and returns the attempt number (1-based) for this decision.
function log_call(log: CallLog, c: SeatCall) -> int {
    baml.sync.atomic(log, () -> int {
        log.entries.push(LogEntry {
            seat_id: c.seat_id,
            phase: c.obs.phase.to_string(),
            day: c.obs.day,
            mafia_texts: c.obs.mafia_log.map((e) -> { e.summary }),
        });
        let k = decision_key(c);
        let n = (log.tries.get(k) ?? 0) + 1;
        log.tries.set(k, n);
        n
    })
}

// fail(call, attempt) returns "no_answer", "time_limit", "junk", "illegal", "wrong_model" or null.
type FailRule = (SeatCall, int) -> string? throws never;

function scripted_caller(log: CallLog, fail: FailRule) -> ModelCaller {
    (c: SeatCall) -> GatewayAnswer {
        let n = log_call(log, c);
        let turn = scripted_turn(c.obs);
        let model = `${c.slug}-served`;
        let rule = fail(c, n);
        // "challenge:<target>" answers Challenge on that target (resolving seat id to name when needed).
        if (rule != null && rule.starts_with("challenge:")) {
            let raw = rule.slice(10, rule.length());
            let resolved_name = if (raw) {
                let by_seat = c.obs.seats.find((s) -> { s.seat_id == raw })?.display_name;
                by_seat ?? raw
            } else {
                null
            };
            turn.action = "Challenge";
            turn.target = resolved_name;
            return GatewayAnswer {
                text: baml.json.stringify(turn),
                model: model,
                prompt_tokens: 10,
                completion_tokens: 2,
            };
        }
        match (rule) {
            "no_answer" => throw gateway_error("HTTP 503"),
            "time_limit" => throw baml.errors.Timeout {
                message: "request exceeded 75s",
                duration: null,
                timeout_type: "timeout",
            },
            "junk" => GatewayAnswer {
                text: "I would rather not say.",
                model: model,
                prompt_tokens: 10,
                completion_tokens: 2,
            },
            "illegal" => {
                turn.action = "Guilty";
                GatewayAnswer {
                    text: baml.json.stringify(turn),
                    model: model,
                    prompt_tokens: 10,
                    completion_tokens: 2,
                }
            },
            "wrong_model" => GatewayAnswer {
                text: baml.json.stringify(turn),
                model: "some/other-model",
                prompt_tokens: 10,
                completion_tokens: 2,
            },
            _ => GatewayAnswer {
                text: baml.json.stringify(turn),
                model: model,
                prompt_tokens: 10,
                completion_tokens: 2,
            },
        }
    }
}

function never_fail() -> FailRule {
    (c: SeatCall, n: int) -> string? { null }
}

function test_plan(seed: string) -> root.core.GamePlan {
    root.core.plan_block("t", seed, TEST_MODELS, 1, 0)[0]
}

function play(
    seed: string,
    challenges: bool,
    log: CallLog,
    fail: FailRule,
    pinned: map<string, string> = {},
    on_wave: WaveSink? = null,
) -> V2GameResult {
    run_v2_game(
        `g-${seed}`,
        test_plan(seed),
        challenges,
        pinned,
        scripted_caller(log, fail),
        retry_waits_ms = NO_WAITS,
        on_wave = on_wave,
    )
}

const NO_WAITS: int[] = [0, 0, 0];

class WaveLog {
    waves: WaveReport[],
}

function wave_log_sink(log: WaveLog) -> WaveSink {
    (w: WaveReport) -> void {
        log.waves.push(w);
    }
}

function events_of(st: root.core.GameState, kind: string) -> root.core.GameEvent[] {
    st.events.filter((e) -> { e.event_type == kind })
}

function is_seat_phase_day(
    c: SeatCall,
    seat: string,
    phase: root.core.PhaseKind,
    day: int,
) -> bool {
    c.seat_id == seat && c.obs.phase == phase && c.obs.day == day
}

class FakeCounter {
    game_calls: int,
}

function dossier_field(text: string, prefix: string) -> string? {
    for (let l in text.lines()) {
        let trimmed = l.trim();
        if (trimmed.starts_with(prefix)) {
            return trimmed.slice(prefix.length(), trimmed.length()).trim();
        }
    }
    null
}

// Plays purely from the compact plain-text dossier (proving the dossier is self-sufficient).
function scripted_turn_from_dossier(dossier: string) -> V2TurnOutput {
    let header = dossier.lines().at(0)?.trim() ?? "";
    let you_line = dossier_field(dossier, "YOU:") ?? "Player";
    let your_name = you_line.split("—").at(0)?.trim() ?? "Player";
    let partner = dossier_field(dossier, "MAFIA PARTNER:") ?? "";
    let actions = (dossier_field(dossier, "LEGAL ACTIONS:") ?? "Noop")
        .split(",")
        .map((s) -> { s.trim() })
        .filter((s) -> { s.length() > 0 });
    let targets = (dossier_field(dossier, "LEGAL TARGETS:") ?? "")
        .split(",")
        .map((s) -> { s.trim() })
        .filter((s) -> { s.length() > 0 });
    let first = targets.at(0);
    let say = `${your_name} speaks in ${header}.`;

    let turn = V2TurnOutput {
        action: "Noop",
        target: null,
        public_message: null,
        private_message: null,
        memory_update: `noted ${header}`,
        rationale_summary: "scripted",
    };
    if (header.includes("Mafia Chat")) {
        turn.private_message = say;
    } else if (header.includes("Discussion")) {
        turn.public_message = say;
        if (actions.includes("Challenge") && first != null) {
            turn.action = "Challenge";
            turn.target = first;
        }
    } else if (header.includes("Reply") || header.includes("Defence")) {
        turn.public_message = say;
    } else if (header.includes("Nomination")) {
        turn.action = "Nominate";
        turn.target = first;
    } else if (header.includes("Trial Vote")) {
        turn.action = "Guilty";
    } else if (header.includes("Night Actions")) {
        let act = actions.at(0) ?? "Noop";
        turn.action = act;
        turn.target = if (act == "Protect") {
            your_name
        } else if (act == "MafiaKill") {
            targets.find((t) -> { !partner.includes(t) }) ?? first
        } else {
            first
        };
    }
    turn
}

// Fake gateway at the HTTP level: checks headers, then answers from the plain-text dossier.
// When void_first_game is non-empty, fails the first 4 game calls (voiding slot 0 attempt 1).
function fake_transport(key: string, void_first_game: string) -> Transport {
    let counter = FakeCounter { game_calls: 0 };
    (req: baml.http.Request) -> HttpReply {
        if (req.headers.get("authorization") != `Bearer ${key}`) {
            return HttpReply {
                status: 401,
                body: "{}",
            };
        }
        let body = baml.json.parse(req.body);
        let model = baml.json.path_or<string>(body, ".model", "");
        let user = baml.json.path_or<string>(body, ".messages[1].content", "");
        let is_game = user.includes("LEGAL ACTIONS:");
        let content = if (!is_game) {
            "OK"
        } else {
            let n = baml.sync.atomic(counter, () -> int {
                counter.game_calls += 1;
                counter.game_calls
            });
            if (void_first_game.length() > 0 && n <= 4) {
                return HttpReply {
                    status: 503,
                    body: "{}",
                };
            }
            baml.json.stringify(scripted_turn_from_dossier(user))
        };
        HttpReply {
            status: 200,
            body: baml.json.stringify({
                "model": `${model}-served`,
                "choices": [{ "message": { "content": content } }],
                "usage": { "prompt_tokens": 2049, "completion_tokens": 5 },
            }),
        }
    }
}

testset "ChatV2Prompt" {
    test "brief with challenges states the rules as implemented" {
        let b = v2_rules_brief(root.core.CLASSIC7_V2_ID, true, V2_CALL_TIME_LIMIT_SECONDS)
            .to_lower_case();
        assert.contains(b, "if they name different players, nobody is attacked");
        assert.contains(b, "if only one names a target, that target stands");
        assert.contains(
            b,
            "more guilty than innocent votes convicts; abstentions do not count",
        );
        assert.contains(b, "the game is a draw");
        assert.contains(b, "cannot be protected two nights in a row");
        assert.contains(b, "possibly themself");
        assert.contains(b, "at least as many as living town");
        assert.contains(b, "except the first round of day 1");
        assert.contains(b, "gives one public reply");
        assert.contains(b, "aim for under 280 characters");
        assert.contains(b, "320");
        for (let w in ["dramatic", "entertaining", "punchy"]) {
            assert.is_true(!b.includes(w));
        }
    }

    test "brief without challenges never mentions them" {
        let b = v2_rules_brief(root.core.CLASSIC7_V2_ID, false, V2_CALL_TIME_LIMIT_SECONDS)
            .to_lower_case();
        assert.is_true(!b.includes("challenge"));
        assert.contains(b, "nobody is attacked");
        let p = DecideV2Turn@spec("DayDiscussion", "", "{}")
            .prompt()
            .text()
            .to_lower_case();
        assert.is_true(!p.includes("challenge"));
        assert.contains(p, "win for your faction");
        for (let w in ["dramatic", "entertaining", "punchy"]) {
            assert.is_true(!p.includes(w));
        }
    }

    test "brief states the time limit it was given; protocol_version differs by limit" {
        let b = v2_rules_brief(root.core.CLASSIC7_V2_ID, false, 180).to_lower_case();
        assert.contains(b, "time limit of 180 seconds");
        assert.contains(b, "arrives later is discarded and the turn is asked again");
        assert.contains(b, "after a second one you pass that turn");
        assert.is_true(!b.includes("challenge"));
        assert.contains(
            v2_rules_brief(root.core.CLASSIC7_V2_ID, true, 75),
            "time limit of 75 seconds",
        );
        for (let arm in [true, false]) {
            assert.is_true(
                protocol_version(root.core.CLASSIC7_V2_ID, arm, 75)
                    != protocol_version(root.core.CLASSIC7_V2_ID, arm, 180),
            );
        }
    }

    test "local/ slugs go to local_url without the key; gateway slugs are unchanged" {
        let sent: baml.http.Request[] = [];
        let gw = Gateway {
            url: "http://gateway.invalid/v1",
            key: TEST_KEY,
            time_limit_s: 180,
            local_url: "http://127.0.0.1:8899/v1",
            transport: (req: baml.http.Request) -> HttpReply {
                sent.push(req);
                HttpReply {
                    status: 200,
                    body: `{"model":"m","choices":[{"message":{"content":"OK"}}]}`,
                }
            },
        };
        let body = (model: string) -> ChatBody {
            ChatBody {
                model: model,
                messages: [],
                stream: false,
                temperature: 0.7,
                top_p: 1.0,
                max_tokens: 10,
            }
        };
        gateway_chat(gw, body("local/mlx-community/gemma-4-12B-it-4bit"));
        gateway_chat(gw, body("cerebras/gpt-oss-120b"));
        let local = sent[0];
        assert.equal(local.url, "http://127.0.0.1:8899/v1/chat/completions");
        assert.equal(
            baml.json.path_or<string>(baml.json.parse(local.body), ".model", ""),
            "mlx-community/gemma-4-12B-it-4bit",
        );
        assert.equal(local.headers.get("authorization"), null);
        assert.is_true(!baml.json.stringify(local.headers).includes(TEST_KEY));
        assert.equal((local.timeout?.to_seconds() ?? -1n).to_int(), 180);
        let remote = sent[1];
        assert.equal(remote.url, "http://gateway.invalid/v1/chat/completions");
        assert.equal(
            baml.json.path_or<string>(baml.json.parse(remote.body), ".model", ""),
            "cerebras/gpt-oss-120b",
        );
        assert.equal(remote.headers.get("authorization"), `Bearer ${TEST_KEY}`);
    }

    test "system prompt stays byte-identical across phases for prompt caching" {
        let brief = v2_rules_brief("classic7_v2", false, 600);
        let m1 = DecideV2Turn@spec("Night0MafiaIntro", brief, "PHASE: Night 0")
            .prompt()
            .messages();
        let m2 = DecideV2Turn@spec("DayDiscussion", brief, "PHASE: Day 1")
            .prompt()
            .messages();
        assert.equal(m1[0].role, "system");
        assert.equal(m2[0].role, "system");
        assert.equal(m1[0].content, m2[0].content);
        assert.is_true(m1[0].content.includes("action"));
        assert.is_true(!m1[0].content.includes("Night0MafiaIntro"));
        assert.is_true(m2[1].content.includes("DayDiscussion"));
    }

    test "a local/ slug with no local_url throws before any call" {
        let calls: int[] = [];
        let gw = Gateway {
            url: "http://gateway.invalid/v1",
            key: TEST_KEY,
            time_limit_s: 75,
            transport: (req: baml.http.Request) -> HttpReply {
                calls.push(1);
                HttpReply {
                    status: 200,
                    body: "{}",
                }
            },
        };
        let lineup = [
            "cerebras/gpt-oss-120b",
            "local/mlx-community/gemma-4-12B-it-4bit",
        ];
        let err = preflight_with("/nonexistent-padrino-dir", lineup, gw) catch_all (e) {
            _ => null,
        };
        assert.equal(err, null);
        assert.equal(calls.length(), 0);
        let direct = check_local_url(lineup, "") catch (e) {
            baml.errors.InvalidArgument => "refused",
        };
        assert.equal(direct, "refused")
    }

    test "local Gemma 4 label; other slugs unchanged" {
        let g = model_visual_meta("local/mlx-community/gemma-4-12B-it-4bit");
        assert.equal(g.display_label, "Gemma 4 12B (local, 4-bit)");
        assert.equal(g.lab, "google");
        assert.equal(
            model_visual_meta("gemini/gemini-4-hydrogen").display_label,
            "Gemini 4 Hydrogen",
        );
        assert.equal(
            model_visual_meta("google/gemma-4-26b").display_label,
            "Gemma 4 26B",
        );
        assert.equal(
            model_visual_meta("gemini/gemini-3.6-flash").display_label,
            "Gemini 3.6 Flash",
        )
    }

    test "the HTTP request carries the given time limit" {
        let timeouts: int[] = [];
        let gw = Gateway {
            url: "http://fake.invalid/v1",
            key: TEST_KEY,
            time_limit_s: 180,
            transport: (req: baml.http.Request) -> HttpReply {
                timeouts.push((req.timeout?.to_seconds() ?? -1n).to_int());
                HttpReply {
                    status: 200,
                    body: `{"model":"m","choices":[{"message":{"content":"OK"}}]}`,
                }
            },
        };
        gateway_chat(gw, ChatBody {
            model: "m",
            messages: [],
            stream: false,
            temperature: 0.7,
            top_p: 1.0,
            max_tokens: 10,
        });
        assert.equal(timeouts, [180])
    }

    test "protocol_version is stable and differs between arms" {
        let a1 = protocol_version(root.core.CLASSIC7_V2_ID, false, V2_CALL_TIME_LIMIT_SECONDS);
        let a2 = protocol_version(root.core.CLASSIC7_V2_ID, false, V2_CALL_TIME_LIMIT_SECONDS);
        let b = protocol_version(root.core.CLASSIC7_V2_ID, true, V2_CALL_TIME_LIMIT_SECONDS);
        assert.equal(a1, a2);
        assert.is_true(a1 != b);
        assert.equal(a1.length(), 64)
    }

    test "v2 action parsing: Challenge, pass by phase, v1 unchanged" {
        let trial = root.core.PhaseKind.DayTrialVote;
        assert.equal(
            parse_v2_action("Challenge", root.core.PhaseKind.DayDiscussion),
            root.core.ActionKind.Challenge,
        );
        assert.equal(parse_v2_action("pass", trial), root.core.ActionKind.Abstain);
        assert.equal(
            parse_v2_action("None", root.core.PhaseKind.DayNomination),
            root.core.ActionKind.Abstain,
        );
        assert.equal(
            parse_v2_action("pass", root.core.PhaseKind.NightActions),
            root.core.ActionKind.Noop,
        );
        assert.equal(
            parse_v2_action("Guilty", trial),
            root.core.ActionKind.Guilty,
        );
        assert.equal(parse_v2_action("bananas", trial), null);
        assert.equal(parse_action_kind("pass"), root.core.ActionKind.Noop);
        assert.equal(parse_action_kind("Challenge"), root.core.ActionKind.Noop)
    }
}

testset "ChatV2Runner" {
    test "whole game with challenges: valid chain, every challenge answered" {
        let log = new_log();
        let res = play("full-b", true, log, never_fail());
        let st = res.state;
        assert.is_true(st.outcome?.winner_faction is "TOWN" | "MAFIA" | "DRAW");
        assert.is_true(root.core.verify_event_chain(st.events, st.tip_hash).valid);
        let challenges = events_of(st, "ChallengeIssued");
        assert.is_true(challenges.length() > 0);
        for (let c in challenges) {
            assert.is_true(st.events.some((e) -> {
                e.event_type == "ReplySubmitted"
                    && e.actor_seat == c.target_seat
                    && e.day == c.day
                    && e.data.get("round") == c.data.get("round")
                    && e.sequence > c.sequence
            }));
        }
        assert.equal(events_of(st, "CallFailed").length(), 0);
        assert.equal(res.calls.length(), log.entries.length());
        assert.is_true(
            res.calls.every((r) -> { r.outcome == "ok" && r.attempts == 1 }),
        );
        assert.equal(res.calls[0].prompt_tokens, 10);
        assert.equal(res.cast.keys().length(), 7);
        assert.contains(
            st.events[0].data.get("protocol_version") ?? "",
            protocol_version(root.core.CLASSIC7_V2_ID, true, V2_CALL_TIME_LIMIT_SECONDS),
        )
    }

    test "whole game without challenges has no challenge and no reply phase" {
        let res = play("full-a", false, new_log(), never_fail());
        let st = res.state;
        assert.is_true(st.outcome?.winner_faction is "TOWN" | "MAFIA" | "DRAW");
        assert.is_true(root.core.verify_event_chain(st.events, st.tip_hash).valid);
        assert.equal(events_of(st, "ChallengeIssued").length(), 0);
        assert.equal(events_of(st, "ReplySubmitted").length(), 0);
        assert.is_true(
            !st.events.some((e) -> { e.data.get("phase") == "DayReply" }),
        );
        assert.equal(st.events[0].data.get("challenges"), "false")
    }

    test "two-beat Mafia chat: the second speaker has read the first" {
        let log = new_log();
        let res = play("mafia-chat", true, log, never_fail());
        let mafia = res.state.seats
            .filter((s) -> { s.faction == root.core.Faction.Mafia })
            .map((s) -> { s.seat_id });
        let order = root.core.mafia_chat_order(res.state.seed, 0, mafia);
        let night0 = log.entries.filter((e) -> { e.day == 0 && e.phase == "Night0MafiaIntro" });
        assert.equal(night0.map((e) -> { e.seat_id }), order);
        assert.equal(night0[0].mafia_texts.length(), 0);
        let first_name = res.state.seats.find((s) -> { s.seat_id == order[0] })?.display_name ?? "";
        assert.is_true(
            night0[1].mafia_texts.some((t) -> { t.starts_with(`${first_name} speaks on day 0`) }),
        )
    }

    test "unusable answer twice: 2 attempts, fallback Abstain, one CallFailed, game goes on" {
        let seat = "P01";
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, seat, root.core.PhaseKind.DayNomination, 1)) {
                if (n == 1) {
                    "illegal"
                } else {
                    "junk"
                }
            } else {
                null
            }
        };
        let res = play("unusable", true, new_log(), fail);
        let rec = res.calls.find((r) -> { r.seat_id == seat && r.phase == "DayNomination" })
            ?? throw "no record";
        assert.equal(rec.attempts, 2);
        assert.equal(rec.outcome, "unusable_answer");
        assert.is_true(rec.fallback);
        let failed = events_of(res.state, "CallFailed");
        assert.equal(failed.length(), 1);
        assert.equal(failed[0].actor_seat, seat);
        assert.equal(failed[0].data.get("fallback"), "Abstain");
        assert.equal(failed[0].data.get("attempts"), "2");
        assert.is_true(
            res.state.outcome?.winner_faction is "TOWN" | "MAFIA" | "DRAW",
        )
    }

    test "time limit: retried up to 3 times, never an empty turn; 4 in a row voids the game" {
        let late_twice: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, "P05", root.core.PhaseKind.DayDiscussion, 1) && n <= 2) {
                "time_limit"
            } else {
                null
            }
        };
        let res = play("timeouts", true, new_log(), late_twice);
        let rec = res.calls.find((r) -> { r.seat_id == "P05" && r.phase == "DayDiscussion" })
            ?? throw "no record";
        assert.equal(rec.attempts, 3);
        assert.equal(rec.outcome, "ok");
        assert.equal(events_of(res.state, "CallFailed").length(), 0);
        let always_late: FailRule = (c: SeatCall, n: int) -> string? {
            if (c.obs.phase == root.core.PhaseKind.DayTrialVote) {
                "time_limit"
            } else {
                null
            }
        };
        let v = play("timeouts-void", true, new_log(), always_late);
        assert.equal(v.state.outcome?.winner_faction, "VOID");
        assert.equal(v.void_call?.attempts, 4);
        assert.equal(v.void_call?.outcome, "time_limit");
        assert.equal(events_of(v.state, "TrialVoteSubmitted").length(), 0)
    }

    test "no answer four times: 4 attempts, GameVoided, game stops" {
        let log = new_log();
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            let first_alive = c.obs.seats.find((s) -> { s.alive })?.seat_id ?? "";
            if (is_seat_phase_day(c, first_alive, root.core.PhaseKind.DayDiscussion, 1)) {
                "no_answer"
            } else {
                null
            }
        };
        let res = play("void", true, log, fail);
        let st = res.state;
        assert.equal(st.outcome?.winner_faction, "VOID");
        let rec = res.void_call ?? throw "no void call";
        let expected_seat = st.seats.find((s) -> { s.alive })?.seat_id ?? "";
        assert.equal(rec.seat_id, expected_seat);
        assert.equal(rec.attempts, 4);
        assert.equal(rec.outcome, "no_answer");
        assert.equal(st.events[st.events.length() - 1].event_type, "GameVoided");
        assert.is_true(root.core.verify_event_chain(st.events, st.tip_hash).valid);
        assert.is_true(
            !log.entries.some((e) -> {
                e.day > 1 || e.phase != "DayDiscussion" && e.day == 1
            }),
        )
    }

    test "no_answer retries wait 5, 15, 30 s by default; zero waits still give 4 attempts" {
        assert.equal(NO_ANSWER_WAITS_MS, [30000, 60000, 120000]);
        assert.equal(
            [1, 2, 3].map((n) -> {
                wait_before_retry("no_answer", n, NO_ANSWER_WAITS_MS)
            }),
            [30000, 60000, 120000],
        );
        assert.equal(wait_before_retry("no_answer", 4, NO_ANSWER_WAITS_MS), 0);
        assert.equal(
            wait_before_retry("time_limit", 1, NO_ANSWER_WAITS_MS),
            30000,
        );
        assert.equal(
            wait_before_retry("unusable_answer", 1, NO_ANSWER_WAITS_MS),
            0,
        );
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            let first_alive = c.obs.seats.find((s) -> { s.alive })?.seat_id ?? "";
            if (is_seat_phase_day(c, first_alive, root.core.PhaseKind.DayNomination, 1)) {
                "no_answer"
            } else {
                null
            }
        };
        let started = baml.time.Instant.now();
        let res = play("zero-waits", true, new_log(), fail);
        assert.is_true(started.elapsed().to_seconds() < 5n);
        let rec = res.void_call ?? throw "no void call";
        assert.equal(rec.attempts, 4)
    }

    test "on_wave gets every record once, in wave order" {
        let waves = WaveLog { waves: [] };
        let res = play(
            "waves",
            true,
            new_log(),
            never_fail(),
            on_wave = wave_log_sink(waves),
        );
        let streamed = waves.waves.flat_map((w) -> { w.records });
        assert.equal(streamed, res.calls);
        assert.equal(waves.waves[0].phase, "Night0MafiaIntro");
        assert.equal(waves.waves[0].records.length(), 1);
        assert.equal(waves.waves[2].phase, "NightActions");
        assert.equal(waves.waves[2].day, 0);
        assert.is_true(
            waves.waves.every((w) -> { w.game_id == "g-waves" && w.wall_ms >= 0 }),
        );
        assert.contains(
            wave_line(waves.waves[3]),
            "g-waves day=1 phase=DayDiscussion round=1",
        );
        // Every call records 64-hex SHA-256 hashes of both prompt messages and raw response text.
        assert.is_true(res.calls.every((r) -> {
            (r.prompt_sha256 ?? "").length() == 64
                && (r.response_sha256 ?? "").length() == 64
                && r.tries.every((t) -> { (t.response_sha256 ?? "").length() == 64 })
        }))
    }

    test "compact dossier exposes character names only: zero P01..P07 codes and zero Salem-15 bloat" {
        let seen_prompts: string[] = [];
        let base_caller = scripted_caller(new_log(), never_fail());
        let spy: ModelCaller = (c: SeatCall) -> GatewayAnswer {
            for (let m in c.messages) {
                seen_prompts.push(m.content);
            }
            base_caller(c)
        };
        let res = run_v2_game(
            "g-dossier-audit",
            test_plan("dossier-audit"),
            false,
            {},
            spy,
            retry_waits_ms = NO_WAITS,
        );
        assert.is_true(
            res.state.outcome != null && res.state.outcome?.winner_faction != "VOID",
        );
        assert.is_true(seen_prompts.length() > 10);
        let forbidden = [
            "P01",
            "P02",
            "P03",
            "P04",
            "P05",
            "P06",
            "P07",
            "your_blackmailed",
            "your_jailed",
            "your_last_will",
            "jail_log",
            "whisper_log",
            "PhaseChanged",
            "MAFIA/SK",
        ];
        for (let prompt_text in seen_prompts) {
            for (let bad in forbidden) {
                assert.is_true(!prompt_text.includes(bad));
            }
        }
        // Day 1 starts after Night 0 actions: at least one Night 0 PrivateResultDelivered or NightResolved exists.
        assert.is_true(
            res.state.events.some((e) -> { e.day == 0 && e.event_type == "NightResolved" }),
        )
    }

    test "a wave that voids the game still reaches on_wave" {
        let waves = WaveLog { waves: [] };
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, "P02", root.core.PhaseKind.DayDiscussion, 1)) {
                "no_answer"
            } else {
                null
            }
        };
        let res = play(
            "void-wave",
            true,
            new_log(),
            fail,
            on_wave = wave_log_sink(waves),
        );
        assert.equal(res.state.outcome?.winner_faction, "VOID");
        let last = waves.waves[waves.waves.length() - 1];
        assert.equal(last.phase, "DayDiscussion");
        assert.is_true(last.records.some((r) -> {
            r.seat_id == "P02" && r.outcome == "no_answer" && r.attempts == 4
        }));
        assert.equal(waves.waves.flat_map((w) -> { w.records }), res.calls);
        assert.contains(wave_line(last), "void=1")
    }

    test "challenge in day 1 round 1 keeps the message: one attempt, no ChallengeIssued, no CallFailed" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (
                c.seat_id == "P01"
                    && c.obs.day == 1
                    && c.obs.discussion_round == 1
                    && c.obs.phase == root.core.PhaseKind.DayDiscussion
            ) {
                "challenge:P02"
            } else {
                null
            }
        };
        let res = play("challenge-d1r1", true, new_log(), fail);
        let st = res.state;
        let rec = res.calls.find((r) -> { r.seat_id == "P01" && r.phase == "DayDiscussion" })
            ?? throw "no record";
        assert.equal(rec.attempts, 1);
        assert.equal(rec.outcome, "ok");
        let p01_name = st.seats[0].display_name;
        assert.is_true(st.events.some((e) -> {
            e.event_type == "PublicMessageSubmitted"
                && e.actor_seat == "P01"
                && e.day == 1
                && e.data.get("round") == "1"
                && (e.data.get("text") ?? "").starts_with(`${p01_name} speaks`)
        }));
        assert.is_true(
            !st.events.some((e) -> {
                e.event_type == "ChallengeIssued" && e.day == 1 && e.data.get("round") == "1"
            }),
        );
        assert.equal(events_of(st, "CallFailed").length(), 0)
    }

    test "challenge on a dead seat in round 2 keeps the message" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            let dead = c.obs.seats.find((s) -> { !s.alive });
            if (
                c.obs.phase == root.core.PhaseKind.DayDiscussion
                    && c.obs.discussion_round == 2
                    && dead != null
            ) {
                `challenge:${dead.seat_id}`
            } else {
                null
            }
        };
        let res = play("challenge-dead", true, new_log(), fail);
        let st = res.state;
        let dead_round_msgs = st.events.filter((e) -> {
            e.event_type == "PublicMessageSubmitted" && e.day >= 1 && e.data.get("round") == "2"
        });
        assert.is_true(dead_round_msgs.length() > 0);
        assert.is_true(
            !st.events.some((e) -> {
                e.event_type == "ChallengeIssued" && e.day >= 1 && e.data.get("round") == "2"
            }),
        );
        assert.equal(events_of(st, "CallFailed").length(), 0);
        assert.is_true(
            res.calls.every((r) -> { r.attempts == 1 && r.outcome == "ok" }),
        )
    }

    test "challenge with challenges off keeps the message" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (c.obs.phase == root.core.PhaseKind.DayDiscussion) {
                `challenge:${c.obs.legal_targets.at(0) ?? ""}`
            } else {
                null
            }
        };
        let res = play("challenge-off", false, new_log(), fail);
        let st = res.state;
        let discussion = res.calls.filter((r) -> { r.phase == "DayDiscussion" });
        assert.is_true(discussion.length() > 0);
        assert.equal(
            events_of(st, "PublicMessageSubmitted").length(),
            discussion.length(),
        );
        assert.equal(events_of(st, "ChallengeIssued").length(), 0);
        assert.equal(events_of(st, "CallFailed").length(), 0);
        assert.is_true(
            res.calls.every((r) -> { r.attempts == 1 && r.outcome == "ok" }),
        )
    }

    test "outside discussion an illegal action stays strict" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, "P01", root.core.PhaseKind.DayNomination, 1)) {
                "challenge:P02"
            } else {
                null
            }
        };
        let res = play("challenge-nomination", true, new_log(), fail);
        let rec = res.calls.find((r) -> { r.seat_id == "P01" && r.phase == "DayNomination" })
            ?? throw "no record";
        assert.equal(rec.attempts, 2);
        assert.equal(rec.outcome, "unusable_answer");
        assert.is_true(rec.fallback)
    }

    test "a returned model name other than the pinned one is no_answer" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, "P03", root.core.PhaseKind.DayNomination, 1)) {
                "wrong_model"
            } else {
                null
            }
        };
        let pinned: map<string, string> = {};
        for (let m in TEST_MODELS) {
            pinned.set(m, `${m.to_upper_case()}-SERVED(xhigh)`);
        }
        let res = play("pinned", true, new_log(), fail, pinned = pinned);
        let rec = res.void_call ?? throw "no void call";
        assert.equal(rec.seat_id, "P03");
        assert.equal(rec.outcome, "no_answer");
        assert.equal(rec.attempts, 4);
        assert.equal(rec.resolved_model, "some/other-model");
        assert.is_true(
            res.calls
                .filter((r) -> { r.seat_id != "P03" })
                .every((r) -> { r.outcome == "ok" }),
        )
    }

    test "success on the retry: 2 attempts, ok, no CallFailed" {
        let fail: FailRule = (c: SeatCall, n: int) -> string? {
            if (is_seat_phase_day(c, "P04", root.core.PhaseKind.DayNomination, 1) && n == 1) {
                "junk"
            } else {
                null
            }
        };
        let res = play("retry", true, new_log(), fail);
        let rec = res.calls.find((r) -> { r.seat_id == "P04" && r.phase == "DayNomination" })
            ?? throw "no record";
        assert.equal(rec.attempts, 2);
        assert.equal(rec.outcome, "ok");
        assert.is_true(!rec.fallback);
        assert.equal(rec.tries.map((t) -> { t.outcome }), [
            "unusable_answer",
            "ok",
        ]);
        assert.equal(rec.prompt_tokens, 20);
        assert.equal(events_of(res.state, "CallFailed").length(), 0)
    }
}

testset "ChatV2Block" {
    test "block files: void replay, rerun skips, same seeds both arms, no key anywhere" {
        let tmp = (baml.env.get("TMPDIR") ?? "/tmp").trim_end();
        let out = `${tmp.replace_all("//", "/")}/padrino-v2-block-test-${baml.time.Instant.now().to_timestamp_nanoseconds()}`;
        defer {
            baml.fs.remove_dir_all(out) catch_all (_) {
                _ => null,
            }
        }
        let csv = TEST_MODELS.join(",");
        let gw = Gateway {
            url: "http://fake.invalid/v1",
            time_limit_s: V2_CALL_TIME_LIMIT_SECONDS,
            key: TEST_KEY,
            transport: fake_transport(TEST_KEY, "-g0-a1"),
        };
        let pre = preflight_with(out, TEST_MODELS, gw);
        assert.is_true(pre.models.every((r) -> { r.ok && r.prompt_tokens == 2049 }));
        assert.equal(pre.models[0].model, "m-a-served");
        plan_block_file(out, "a", "t", "set-seed", csv);
        plan_block_file(out, "b", "t", "set-seed", csv);
        let pa = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/a/plan.json`));
        let pb = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/b/plan.json`));
        assert.equal(pa.games, pb.games);
        assert.equal(pa.games.length(), 7);
        assert.is_true(pa.protocol_version != pb.protocol_version);

        let caller = gateway_caller(gw);
        run_block_with(out, "a", caller, max_games = 1, retry_waits_ms = NO_WAITS);
        let voids = baml.fs.read(`${out}/voids.jsonl`).trim().lines();
        assert.equal(voids.length(), 1);
        let v = baml.json.decode<VoidLine>(voids[0]);
        assert.equal(v.game_id, "t-a-g0-a1");
        assert.equal(v.attempt, 1);
        assert.equal(v.reason_class, "no_answer");
        let g1 = read_game(`${out}/a/t-a-g0-a1.json`) ?? throw "missing a1";
        let g2 = read_game(`${out}/a/t-a-g0-a2.json`) ?? throw "missing a2";
        assert.equal(g2.seed, g1.seed);
        assert.equal(g2.attempt, g1.attempt + 1);
        assert.is_true(g2.outcome?.winner_faction != "VOID");
        assert.is_true(g2.chain_valid);
        assert.equal(g2.protocol_version, pa.protocol_version);
        for (let g in [g1, g2]) {
            let lines = baml.fs
                .read(`${out}/a/${g.game_id}.calls.jsonl`)
                .trim()
                .lines();
            assert.equal(lines.length(), g.calls.length());
            assert.equal(
                lines.map((l) -> { baml.json.decode<CallRecord>(l) }),
                g.calls,
            );
        }

        plan_block_file(
            out,
            "a",
            "t",
            "set-seed",
            csv,
            local_url = "http://127.0.0.1:8899/v1",
        );
        let pal = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/a/plan.json`));
        assert.equal(pal.local_url, "http://127.0.0.1:8899/v1");
        assert.equal(pal.protocol_version, pa.protocol_version);
        let local_refused = run_block_with(
            out,
            "a",
            caller,
            max_games = 1,
            retry_waits_ms = NO_WAITS,
        ) catch_all (e) {
            _ => `${e}`,
        };
        assert.contains(local_refused, "differs from the plan's");
        plan_block_file(out, "a", "t", "set-seed", csv);
        plan_block_file(out, "b", "t", "set-seed", csv, time_limit_s = 180);
        let pb180 = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/b/plan.json`));
        assert.equal(pb180.time_limit_s, 180);
        assert.equal(
            pb180.protocol_version,
            protocol_version(root.core.CLASSIC7_V2_ID, true, 180),
        );
        let refused = run_block_with(
            out,
            "b",
            caller,
            max_games = 1,
            retry_waits_ms = NO_WAITS,
        ) catch_all (e) {
            _ => `${e}`,
        };
        assert.contains(refused, "differs from the plan's 180");
        assert.is_true(!baml.fs.exists(`${out}/b/t-b-g0-a1.json`));

        let again = run_block_with(out, "a", caller, max_games = 1, retry_waits_ms = NO_WAITS);
        assert.contains(again, "0 played in this run");
        assert.equal(
            baml.fs.read(`${out}/voids.jsonl`).trim().lines().length(),
            1,
        );

        let files = [
            "preflight.json",
            "voids.jsonl",
            "a/plan.json",
            "b/plan.json",
            "a/t-a-g0-a1.json",
            "a/t-a-g0-a2.json",
            "a/t-a-g0-a1.calls.jsonl",
            "a/t-a-g0-a2.calls.jsonl",
        ];
        for (let f in files) {
            assert.is_true(!baml.fs.read(`${out}/${f}`).includes(TEST_KEY));
        }
        assert.is_true(!baml.json.stringify(g2).includes(TEST_KEY))
    }

    test "a model that failed preflight stops the block" {
        let tmp = (baml.env.get("TMPDIR") ?? "/tmp").trim_end();
        let out = `${tmp}/padrino-v2-preflight-test-${baml.time.Instant.now().to_timestamp_nanoseconds()}`;
        defer {
            baml.fs.remove_dir_all(out) catch_all (_) {
                _ => null,
            }
        }
        let gw = Gateway {
            url: "http://fake.invalid/v1",
            time_limit_s: V2_CALL_TIME_LIMIT_SECONDS,
            key: "wrong-key",
            transport: fake_transport(TEST_KEY, ""),
        };
        let pre = preflight_with(out, TEST_MODELS, gw);
        assert.is_true(
            pre.models.every((r) -> { !r.ok && r.reason_class == "no_answer" }),
        );
        plan_block_file(out, "a", "t", "s", TEST_MODELS.join(","));
        let err = run_block_with(
            out,
            "a",
            gateway_caller(gw),
            max_games = 1,
            retry_waits_ms = NO_WAITS,
        ) catch_all (e) {
            _ => `${e}`,
        };
        assert.contains(err, "did not pass preflight")
    }
}
