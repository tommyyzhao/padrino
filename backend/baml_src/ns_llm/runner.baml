// Multi-provider BAML Game Executor (Classic 7 & Full Salem 15).
// Uses green-thread concurrency (spawn + Semaphore), BAML Schema-Aligned Parsing (SAP),
// strict failure attribution, behavioral telemetry extraction, and optional Gemini TTS caching.

class MatchSpec {
    game_id: string,
    block_id: string,
    ruleset_id: string,
    seed: string,
    arena: string,
    model_slugs: string[],
    gateway_base_url: string,
    gateway_api_key: string @trace.redact,
    mesh_node_id: string,
    contributor_handle: string?,
    synthesize_tts: bool,
    tts_api_key: string? @trace.redact,
    tts_model: string,
    max_tts_clips: int,
}

class SeatCallMetrics {
    tokens: int,
    cost_usd: float,
    total_calls: int,
    parse_ok_calls: int,
    consecutive_failures: int,
    timed_out: bool,
    votes_cast: int,
    votes_on_evil: int,
    fake_claims_made: int,
    bussed_teammate: int,
    memory: string,
}

class CompletedMatchBundle {
    game_id: string,
    block_id: string,
    ruleset_id: string,
    seed: string,
    arena: string,
    tip_hash: string,
    status: string,
    state: root.core.GameState,
    timeline: root.core.TheaterTimeline,
    wpa: root.ratings.GameWpaSummary,
    performances: root.ratings.SeatPerformance[],
    audio_urls: map<string, string>,
    summary: root.storage.GameSummaryRow,
}

function default_cost_per_1k_tokens(slug: string) -> float throws never {
    let lower = slug.to_lower_case();
    if (lower.includes("opus")) {
        0.025
    } else if (lower.includes("sonnet") || lower.includes("fable") || lower.includes("hydrogen")) {
        0.008
    } else if (
        lower.includes("flash")
            || lower.includes("haiku")
            || lower.includes("mini")
            || lower.includes("lite")
    ) {
        0.0012
    } else {
        0.004
    }
}

function reassemble_sse_content(raw_body: string) -> string throws never {
    let chunks: string[] = [];
    for (let line in raw_body.lines()) {
        let trimmed = line.trim();
        if (!trimmed.starts_with("data:")) {
            continue;
        }
        let payload = trimmed.slice(5, trimmed.length()).trim();
        if (payload == "[DONE]" || payload.length() == 0) {
            continue;
        }
        let parsed = baml.json.parse(payload) catch_all (_) {
            _ => null,
        };
        if (parsed != null) {
            let delta = baml.json.path_or<string>(parsed, ".choices[0].delta.content", "");
            if (delta.length() > 0) {
                chunks.push(delta);
            }
        }
    }
    chunks.join("")
}

function invoke_seat_llm(
    obs: root.core.Observation,
    rules_brief: string,
    model_slug: string,
    gateway_base_url: string,
    gateway_api_key: string,
    temperature: float,
    top_p: float,
) -> (root.core.TurnSubmission, int, bool, string) throws never {
    // Returns (TurnSubmission, tokens_used, parse_ok, memory_update)
    let obs_json = baml.json.stringify(obs) catch_all (_) {
        _ => "{}",
    };
    let safe_action = obs.legal_actions.at(0) ?? root.core.ActionKind.Noop;
    let fn_spec = DecideMafiaTurn@spec(
        obs.ruleset_id,
        obs.phase.to_string(),
        rules_brief,
        obs_json,
    ) catch_all (_) {
        _ => {
            return (
                coerced_submission(obs.your_seat, safe_action, "spec_init_failed"),
                0,
                false,
                obs.memory,
            );
        },
    };

    let llm_client = openai.GenericClient.new(
        model = model_slug,
        base_url = gateway_base_url,
        api_key = gateway_api_key,
        headers = { "x-token-saver": "off", "x-padrino-raw": "1" },
        request_body = { "stream": false },
        temperature = temperature,
        top_p = top_p,
        max_tokens = 16384,
        timeout = baml.time.Duration.from_seconds(75),
    );

    let agent = ai.Agent.new(
        max_steps = 1,
        schema_attempts = 2,
        client = llm_client,
    ) catch_all (_) {
        _ => {
            return (
                coerced_submission(obs.your_seat, safe_action, "agent_init_failed"),
                0,
                false,
                obs.memory,
            );
        },
    };

    let parsed_out: AgentTurnOutput? = (agent.run(fn_spec).value) catch_all (e) {
        let ir: ai.errors.InvalidResponse => {
            // Some gateways stream SSE even with stream=false; reassemble deltas and run BAML SAP!
            let raw = ir.raw_body ?? "";
            if (raw.includes("data:")) {
                let assembled = reassemble_sse_content(raw);
                if (assembled.length() > 0) {
                    fn_spec.parse(assembled) catch_all (_) {
                        _ => null,
                    }
                } else {
                    null
                }
            } else {
                log.warn(
                    `seat ${obs.your_seat} (${model_slug}) invalid response: ${ir.message}`,
                );
                null
            }
        },
        _ => {
            log.warn(`seat ${obs.your_seat} (${model_slug}) failed: ${e}`);
            null
        },
    };

    if (parsed_out == null) {
        return (
            coerced_submission(obs.your_seat, safe_action, "provider_or_parse_error"),
            0,
            false,
            obs.memory,
        );
    }

    let out = parsed_out;
    let parsed_action = parse_action_kind(out.action);
    let final_action = if (obs.legal_actions.includes(parsed_action)) {
        parsed_action
    } else {
        safe_action
    };
    let was_coerced = final_action != parsed_action;

    // Estimate tokens cleanly from output + prompt length if gateway omits usage
    let est_tokens = (
        obs_json.length()
            + (out.public_message ?? "").length()
            + out.rationale_summary.length()
            + out.memory_update.length()
    ) / 4;
    let tokens = if (est_tokens > 0) { est_tokens } else { 400 };

    let sub = root.core.TurnSubmission {
        actor_seat: obs.your_seat,
        action: final_action,
        target_seat: out.target_seat,
        secondary_target: out.secondary_target,
        public_message: out.public_message ?? "",
        private_message: out.private_message ?? "",
        whisper_target: out.whisper_target,
        whisper_text: out.whisper_text ?? "",
        last_will_update: out.last_will_update,
        death_note: out.death_note,
        rationale_summary: out.rationale_summary,
        forged_will_text: null,
        forged_role: null,
        coerced: was_coerced,
        coercion_reason: if (was_coerced) {
            "illegal_action_coerced"
        } else {
            null
        },
    };

    (sub, tokens, !was_coerced, out.memory_update)
}

function coerced_submission(
    seat_id: string,
    safe_action: root.core.ActionKind,
    reason: string,
) -> root.core.TurnSubmission throws never {
    root.core.TurnSubmission {
        actor_seat: seat_id,
        action: safe_action,
        target_seat: null,
        secondary_target: null,
        public_message: "",
        private_message: "",
        whisper_target: null,
        whisper_text: "",
        last_will_update: null,
        death_note: null,
        rationale_summary: "",
        forged_will_text: null,
        forged_role: null,
        coerced: true,
        coercion_reason: reason,
    }
}

function build_cast_members(
    state: root.core.GameState,
    model_slugs: string[],
) -> root.core.TheaterCastMember[] throws never {
    let seen_slug_count: map<string, int> = {};
    state.seats.map((s) -> {
        let slug = model_slugs.at(s.seat_index % model_slugs.length()) ?? "unknown/model";
        let dup_idx = seen_slug_count.get(slug) ?? 0;
        seen_slug_count.set(slug, dup_idx + 1);
        let vis = model_visual_meta(slug, duplicate_index = dup_idx);
        root.core.TheaterCastMember {
            seat_id: s.seat_id,
            display_name: s.display_name,
            model_slug: slug,
            model_label: vis.display_label,
            lab: vis.lab,
            role: s.role.to_string(),
            faction: s.faction.to_string(),
            archetype: root.core.role_archetype(s.role).to_string(),
            voice_id: vis.voice_id,
        }
    })
}

class SeatTurnOutcome {
    seat_id: string,
    submission: root.core.TurnSubmission,
    tokens: int,
    parse_ok: bool,
    next_memory: string,
}

function query_seats_parallel(
    state: root.core.GameState,
    spec: root.core.RulesetSpec,
    match_spec: MatchSpec,
    cast_by_seat: map<string, root.core.TheaterCastMember>,
    metrics: map<string, SeatCallMetrics>,
    seat_ids: string[],
    rules_brief: string,
    sem: baml.sync.Semaphore,
) -> root.core.TurnSubmission[] throws never {
    let futures = seat_ids.map((sid) -> {
        let m = metrics.get(sid);
        let mem = m?.memory ?? "";
        let slug = cast_by_seat.get(sid)?.model_slug ?? "unknown";
        let obs = root.core.build_observation(state, sid, memory = mem) catch_all (_) {
            _ => null,
        };
        spawn with sem {
            if let ob: root.core.Observation = obs {
                let res = invoke_seat_llm(
                    ob,
                    rules_brief,
                    slug,
                    match_spec.gateway_base_url,
                    match_spec.gateway_api_key,
                    spec.temperature,
                    spec.top_p,
                );
                SeatTurnOutcome {
                    seat_id: sid,
                    submission: res.0,
                    tokens: res.1,
                    parse_ok: res.2,
                    next_memory: res.3,
                }
            } else {
                SeatTurnOutcome {
                    seat_id: sid,
                    submission: coerced_submission(sid, root.core.ActionKind.Noop, "obs_error"),
                    tokens: 0,
                    parse_ok: false,
                    next_memory: mem,
                }
            }
        }
    });

    let settled: SeatTurnOutcome[] = await baml.future.all(futures);
    let subs: root.core.TurnSubmission[] = [];
    for (let item in settled) {
        let sid = item.seat_id;
        let sub = item.submission;
        let toks = item.tokens;
        let ok = item.parse_ok;
        let next_mem = item.next_memory;
        let slug = cast_by_seat.get(sid)?.model_slug ?? "unknown";
        let mm = metrics.get(sid);
        if (mm != null) {
            mm.total_calls += 1;
            mm.tokens += toks;
            mm.cost_usd += toks * 1.0 / 1000.0 * default_cost_per_1k_tokens(slug);
            mm.memory = root.core.truncate_text(next_mem, spec.memory_max_chars);
            if (ok) {
                mm.parse_ok_calls += 1;
                mm.consecutive_failures = 0;
                mm.timed_out = false;
            } else if (sub.coercion_reason != "illegal_action_coerced") {
                mm.consecutive_failures += 1;
                if (mm.consecutive_failures >= 4) {
                    mm.timed_out = true;
                }
            } else {
                mm.consecutive_failures = 0;
                mm.timed_out = false;
            }
            // Behavioral tracking: detect evil votes & fake-claims
            let actor_seat = root.core.find_seat(state.seats, sid);
            if (
                actor_seat != null
                    && (sub.action is root.core.ActionKind.Nominate | root.core.ActionKind.Guilty)
            ) {
                let tgt_id = sub.target_seat;
                let tgt = if (tgt_id != null) {
                    root.core.find_seat(state.seats, tgt_id)
                } else {
                    null
                };
                if (tgt != null) {
                    mm.votes_cast += 1;
                    if (tgt.faction != root.core.Faction.Town) {
                        mm.votes_on_evil += 1;
                    }
                    if (
                        actor_seat.faction == root.core.Faction.Mafia
                            && tgt.faction == root.core.Faction.Mafia
                    ) {
                        mm.bussed_teammate += 1;
                    }
                }
            }
            if (actor_seat != null && actor_seat.faction != root.core.Faction.Town) {
                let msg_l = sub.public_message.to_lower_case();
                if (
                    msg_l.includes("i am detective")
                        || msg_l.includes("i am sheriff")
                        || msg_l.includes("i am doctor")
                        || msg_l.includes("i'm the detective")
                        || msg_l.includes("i'm sheriff")
                        || msg_l.includes("i am investigator")
                        || msg_l.includes("i am lookout")
                ) {
                    mm.fake_claims_made += 1;
                }
            }
        }
        subs.push(sub);
    }
    subs
}

// Executes a full live LLM match (Classic 7 or Full Salem 15), builds the Noir Theater timeline,
// computes WPA + Drama Score, optionally synthesizes Gemini TTS audio clips to R2, and prepares
// all Turso summary & SeatPerformance records.
function run_live_match(
    match_spec: MatchSpec,
    media: root.storage.MediaStore,
    now_iso: string,
) -> CompletedMatchBundle
    throws root.core.UnknownRulesetError
        | baml.errors.InvalidArgument
        | baml.json.SerializationError
        | baml.errors.Io
        | baml.errors.Timeout
{
    let spec = root.core.get_ruleset(match_spec.ruleset_id);
    let arena_enum = match (match_spec.arena) {
        "OpenAgent" => root.core.ArenaKind.OpenAgent,
        "CommunityFederated" => root.core.ArenaKind.CommunityFederated,
        "HumanBeta" => root.core.ArenaKind.HumanBeta,
        _ => root.core.ArenaKind.RawModel,
    };
    let state = root.core.create_game(
        match_spec.game_id,
        match_spec.ruleset_id,
        match_spec.seed,
        arena = arena_enum,
    );
    let cast = build_cast_members(state, match_spec.model_slugs);
    let cast_by_seat: map<string, root.core.TheaterCastMember> = {};
    let metrics: map<string, SeatCallMetrics> = {};
    for (let c in cast) {
        cast_by_seat.set(c.seat_id, c);
        metrics.set(c.seat_id, SeatCallMetrics {
            tokens: 0,
            cost_usd: 0.0,
            total_calls: 0,
            parse_ok_calls: 0,
            consecutive_failures: 0,
            timed_out: false,
            votes_cast: 0,
            votes_on_evil: 0,
            fake_claims_made: 0,
            bussed_teammate: 0,
            memory: "",
        });
    }

    let rules_brief = rules_brief_for(spec.ruleset_id);
    let sem = baml.sync.Semaphore.new(8);
    let rng = root.core.SeededRng.new(`${match_spec.seed}:night_rng`);

    // Night 0 Mafia Intro
    let mafia_ids = state.seats
        .filter((s) -> { s.alive && s.faction == root.core.Faction.Mafia })
        .map((s) -> { s.seat_id });
    if (mafia_ids.length() > 0) {
        let n0_subs = query_seats_parallel(
            state,
            spec,
            match_spec,
            cast_by_seat,
            metrics,
            mafia_ids,
            rules_brief,
            sem,
        );
        root.core.apply_mafia_chat(state, spec, n0_subs);
    }

    let day = 1;
    let no_contest = false;
    while (day <= spec.max_days && state.outcome == null && !no_contest) {
        // Day Discussion rounds
        let round = 1;
        while (round <= spec.discussion_rounds_per_day && !no_contest) {
            root.core.advance_phase(
                state,
                root.core.PhaseKind.DayDiscussion,
                day,
                next_round = round,
            );
            let alive_ids = state.seats.filter((s) -> { s.alive }).map((s) -> {
                s.seat_id
            });
            let d_subs = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                alive_ids,
                rules_brief,
                sem,
            );
            root.core.apply_day_discussion_round(state, spec, d_subs);
            round += 1;
        }

        // Day Nomination
        root.core.advance_phase(state, root.core.PhaseKind.DayNomination, day);
        let nom_ids = state.seats.filter((s) -> { s.alive }).map((s) -> {
            s.seat_id
        });
        let nom_subs = query_seats_parallel(
            state,
            spec,
            match_spec,
            cast_by_seat,
            metrics,
            nom_ids,
            rules_brief,
            sem,
        );
        let nominee = root.core.apply_day_nomination(state, spec, nom_subs);

        if let nom: string = nominee {
            root.core.advance_phase(state, root.core.PhaseKind.DayDefense, day);
            let def_subs = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                [nom],
                rules_brief,
                sem,
            );
            if (def_subs.length() > 0) {
                root.core.apply_day_defense(state, spec, def_subs[0]);
            }

            root.core.advance_phase(state, root.core.PhaseKind.DayTrialVote, day);
            let voters = state.seats
                .filter((s) -> { s.alive && s.seat_id != nom })
                .map((s) -> { s.seat_id });
            let tv_subs = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                voters,
                rules_brief,
                sem,
            );
            root.core.apply_day_trial_vote(state, spec, tv_subs);
            if (root.core.finalize_if_terminal(state, spec) != null) {
                break;
            }
        }

        // Check 3-strike unresponsive breaker
        for (let s in state.seats) {
            if (s.alive && (metrics.get(s.seat_id)?.timed_out ?? false)) {
                no_contest = true;
            }
        }
        if (no_contest) {
            break;
        }

        // Night Jail Interrogation (Salem 15)
        if (spec.enable_jail && state.jailed_seat != null && state.jailor_seat != null) {
            root.core.advance_phase(state, root.core.PhaseKind.NightJail, day);
            let j_id = state.jailor_seat ?? "";
            let p_id = state.jailed_seat ?? "";
            let j_open = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                [j_id],
                rules_brief,
                sem,
            );
            root.core.apply_jail_interrogation(state, spec, j_open);
            let p_reply = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                [p_id],
                rules_brief,
                sem,
            );
            root.core.apply_jail_interrogation(state, spec, p_reply);
        }

        // Night Mafia Chat
        let alive_maf = state.seats
            .filter((s) -> {
                s.alive && s.faction == root.core.Faction.Mafia && !s.jailed
            })
            .map((s) -> { s.seat_id });
        if (alive_maf.length() > 1) {
            root.core.advance_phase(state, root.core.PhaseKind.NightMafiaChat, day);
            let mc_subs = query_seats_parallel(
                state,
                spec,
                match_spec,
                cast_by_seat,
                metrics,
                alive_maf,
                rules_brief,
                sem,
            );
            root.core.apply_mafia_chat(state, spec, mc_subs);
        }

        // Night Actions
        root.core.advance_phase(state, root.core.PhaseKind.NightActions, day);
        let night_actors = state.seats
            .filter((s) -> {
                let acts = root.core.legal_actions_for_seat(state, s);
                acts.length() > 1 || (acts.at(0) != null && acts.at(0) != root.core.ActionKind.Noop)
            })
            .map((s) -> { s.seat_id });
        let n_subs_arr = query_seats_parallel(
            state,
            spec,
            match_spec,
            cast_by_seat,
            metrics,
            night_actors,
            rules_brief,
            sem,
        );
        let n_subs_map: map<string, root.core.TurnSubmission> = {};
        for (let sub in n_subs_arr) {
            n_subs_map.set(sub.actor_seat, sub);
        }
        root.core.commit_night_resolution(state, spec, n_subs_map, rng);

        day += 1;
        state.day = day;
        if (root.core.finalize_if_terminal(state, spec) != null) {
            break;
        }
    }

    if (!no_contest && state.outcome == null) {
        root.core.finalize_if_terminal(state, spec);
    }

    let timeline = root.core.build_theater_timeline(state, cast);
    let wpa = root.ratings.compute_game_wpa(timeline);

    // Optional Gemini TTS synthesis on top spoken/dramatic beats (direct Gemini key OR 9router /v1/audio/speech)
    let audio_urls: map<string, string> = {};
    let direct_tts_key = match_spec.tts_api_key ?? "";
    if (match_spec.synthesize_tts) {
        let spoken_beats = timeline.beats.filter((b) -> {
            (b.kind is "speech" | "defense" | "mafia_chat" | "jail_chat") && b.text.length() > 12
        });
        let limit = if (match_spec.max_tts_clips > 0) {
            match_spec.max_tts_clips
        } else {
            24
        };
        // Sample evenly across the whole match arc so opening, defense, and climax all have voices
        let clipped: root.core.TheaterBeat[] = [];
        let total_s = spoken_beats.length();
        if (total_s <= limit || limit <= 1) {
            clipped = spoken_beats.slice(0, limit);
        } else {
            let k = 0;
            while (k < limit) {
                let idx = k * (total_s - 1) / (limit - 1);
                let picked = spoken_beats.at(idx);
                if (picked != null) {
                    clipped.push(picked);
                }
                k += 1;
            }
        }
        let tts_sem = baml.sync.Semaphore.new(3);
        let tts_futs = clipped.map((b) -> {
            let actor = b.actor_seat;
            let cm = if (actor != null) {
                cast_by_seat.get(actor)
            } else {
                null
            };
            let slug = cm?.model_slug ?? "narrator";
            let meta = model_visual_meta(slug);
            let vid = cm?.voice_id ?? "Charon";
            spawn with tts_sem {
                if (direct_tts_key.length() > 0) {
                    synthesize_beat_tts(
                        match_spec.game_id,
                        b,
                        vid,
                        meta.voice_style,
                        direct_tts_key,
                        match_spec.tts_model,
                        media,
                    )
                } else {
                    synthesize_beat_tts_gateway(
                        match_spec.game_id,
                        b,
                        vid,
                        match_spec.gateway_base_url,
                        match_spec.gateway_api_key,
                        media,
                    )
                }
            }
        });
        let tts_results: TtsClipResult[] = await baml.future.all(tts_futs);
        for (let res in tts_results) {
            if (res.ok) {
                audio_urls.set(res.beat_id, `/media/${res.r2_key}`);
            } else {
                log.warn(`tts skip ${res.beat_id}: ${res.error ?? "unknown"}`);
            }
        }
    }

    // Build SeatPerformance records for Covariate BT/PL rating solver
    let status_str = if (no_contest) {
        "NO_CONTEST"
    } else {
        "COMPLETED"
    };
    let win_seats = state.outcome?.winning_seats ?? [];
    let jester_win = state.outcome?.jester_winner_seat;
    let is_draw = (state.outcome?.winner_faction ?? "DRAW") == "DRAW";

    let performances: root.ratings.SeatPerformance[] = [];
    if (!no_contest) {
        for (let s in state.seats) {
            let cm = cast_by_seat.get(s.seat_id);
            let mm = metrics.get(s.seat_id);
            let won_v = if (jester_win != null && jester_win == s.seat_id) {
                1.0
            } else if (is_draw) {
                0.5
            } else if (win_seats.includes(s.seat_id)) {
                1.0
            } else {
                0.0
            };
            let total_c = mm?.total_calls ?? 1;
            let ok_c = mm?.parse_ok_calls ?? 1;
            performances.push(root.ratings.SeatPerformance {
                game_id: match_spec.game_id,
                block_id: match_spec.block_id,
                ruleset_id: spec.ruleset_id,
                arena: match_spec.arena,
                entity_id: cm?.model_slug ?? "unknown",
                display_name: cm?.model_label ?? "Unknown Model",
                lab: cm?.lab ?? "community",
                role: s.role.to_string(),
                faction: s.faction.to_string(),
                archetype: root.core.role_archetype(s.role).to_string(),
                won: won_v,
                cost_usd: mm?.cost_usd ?? 0.0,
                tokens: mm?.tokens ?? 0,
                parse_ok: ok_c == total_c,
                timed_out: mm?.timed_out ?? false,
                wpa: wpa.seat_wpa.get(s.seat_id) ?? 0.0,
                votes_cast: mm?.votes_cast ?? 0,
                votes_on_evil: mm?.votes_on_evil ?? 0,
                fake_claims_made: mm?.fake_claims_made ?? 0,
                fake_claims_believed: if (won_v > 0.5) {
                    mm?.fake_claims_made ?? 0
                } else {
                    0
                },
                bussed_teammate: mm?.bussed_teammate ?? 0,
                persuasion_flips: if (won_v > 0.5 && (mm?.votes_on_evil ?? 0) > 0) {
                    1
                } else {
                    0
                },
            });
        }
    }

    // Upload immutable bundle JSON + Noir Theater timeline JSON to R2
    let bundle_key = `bundles/${match_spec.game_id}.json`;
    let timeline_key = `timelines/${match_spec.game_id}.json`;

    let bundle_payload = baml.json.stringify({
        "game_id": match_spec.game_id,
        "ruleset_id": spec.ruleset_id,
        "seed": match_spec.seed,
        "arena": match_spec.arena,
        "tip_hash": state.tip_hash,
        "outcome": state.outcome,
        "cast": cast,
        "events": state.events,
    });
    let timeline_payload = baml.json.stringify({
        "timeline": timeline,
        "wpa": wpa,
        "audio_urls": audio_urls,
    });
    media.put_text(bundle_key, "application/json", bundle_payload);
    media.put_text(timeline_key, "application/json", timeline_payload);

    let summary = root.storage.GameSummaryRow {
        game_id: match_spec.game_id,
        block_id: match_spec.block_id,
        ruleset_id: spec.ruleset_id,
        seed: match_spec.seed,
        arena: match_spec.arena,
        status: status_str,
        winner_faction: state.outcome?.winner_faction ?? "NO_CONTEST",
        reason: state.outcome?.reason ?? "UNRESPONSIVE_SEAT",
        jester_winner_seat: jester_win,
        tip_hash: state.tip_hash,
        drama_score: wpa.drama_score,
        event_count: state.events.length(),
        player_count: spec.player_count,
        bundle_r2_key: bundle_key,
        timeline_r2_key: timeline_key,
        has_audio: audio_urls.length() > 0,
        audio_clips_count: audio_urls.length(),
        mesh_node_id: match_spec.mesh_node_id,
        contributor_handle: match_spec.contributor_handle,
        cast_json: baml.json.stringify(cast),
        created_at: now_iso,
        completed_at: now_iso,
    };

    CompletedMatchBundle {
        game_id: match_spec.game_id,
        block_id: match_spec.block_id,
        ruleset_id: spec.ruleset_id,
        seed: match_spec.seed,
        arena: match_spec.arena,
        tip_hash: state.tip_hash,
        status: status_str,
        state: state,
        timeline: timeline,
        wpa: wpa,
        performances: performances,
        audio_urls: audio_urls,
        summary: summary,
    }
}
