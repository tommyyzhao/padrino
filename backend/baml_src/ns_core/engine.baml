// Pure deterministic state transitions, trial resolver, identity-blind observation builder,
// fail-closed anonymity guards, replay verifier, and Noir Cinema timeline builder.

const FORBIDDEN_OBSERVATION_KEYS: string[] = [
    "model_name",
    "model_slug",
    "model_provider",
    "provider",
    "agent_build_id",
    "elo",
    "rating",
    "clone_index",
    "api_key",
];

// v2 engine hard limit on public messages and replies (the prompt asks for 280).
const V2_MESSAGE_HARD_LIMIT = 320;
// v1 observation window of public events.
const V1_PUBLIC_LOG_WINDOW = 72;

function seat_id_for_index(idx: int) -> string throws never {
    let n = idx + 1;
    if (n < 10) {
        `P0${n}`
    } else {
        `P${n}`
    }
}

function bool_str(b: bool) -> string throws never {
    if (b) {
        "true"
    } else {
        "false"
    }
}

function truncate_text(text: string, max_len: int) -> string throws never {
    if (max_len <= 0) {
        return "";
    }
    let clean = text.trim();
    if (clean.length() <= max_len) {
        clean
    } else {
        clean.slice(0, max_len)
    }
}

function create_game(
    game_id: string,
    ruleset_id: string,
    seed: string,
    arena: ArenaKind = ArenaKind.RawModel,
    identity_mode: IdentityMode = IdentityMode.Anonymous,
    custom_names: string[]? = null,
    // null = ruleset default; ignored (always false) for v1 rulesets.
    challenges: bool? = null,
    // Written to GameCreated for v2 rulesets when not null.
    protocol_version: string? = null,
) -> GameState throws UnknownRulesetError | baml.errors.InvalidArgument {
    let spec = get_ruleset(ruleset_id);
    let challenges_on = spec.chat_v2 && (challenges ?? spec.challenges);
    let rng = SeededRng.new(`${seed}:roles`);
    let shuffled_roles = rng.shuffle(spec.roles);
    let names = custom_names ?? deterministic_seat_names(seed, spec.player_count);

    let seats: Seat[] = [];
    let i = 0;
    while (i < spec.player_count) {
        let role = shuffled_roles.at(i) ?? Role.Villager;
        let sid = seat_id_for_index(i);
        let dname = names.at(i) ?? sid;
        seats.push(Seat {
            seat_id: sid,
            seat_index: i,
            display_name: dname,
            role: role,
            faction: role_faction(role),
            alive: true,
            revealed_role: null,
            revealed_faction: null,
            mayor_revealed: false,
            blackmailed: false,
            jailed: false,
            last_protected_target: null,
            last_will: "",
            forged_will: null,
            forged_role: null,
            cleaned: false,
            shots_remaining: initial_shots_for(role),
            executions_remaining: initial_executions_for(role),
            vigilante_guilty: false,
            jester_haunt_pending: false,
            doused: false,
            modifiers: [],
        });
        i += 1;
    }

    let state = GameState {
        game_id: game_id,
        ruleset_id: spec.ruleset_id,
        seed: seed,
        arena: arena,
        identity_mode: identity_mode,
        day: 0,
        phase: PhaseKind.Setup,
        discussion_round: 0,
        challenges: challenges_on,
        seats: seats,
        nominee_seat: null,
        trial_guilty_voters: [],
        jailed_seat: null,
        jailor_seat: null,
        pending_jester_seat: null,
        pending_jester_candidates: [],
        whispers: [],
        private_results: [],
        events: [],
        tip_hash: GENESIS_HASH,
        outcome: null,
    };

    // Record Genesis GameCreated + RolesAssigned (Private/System visibility)
    let created_data: map<string, string> = {
        "game_id": game_id,
        "ruleset_id": spec.ruleset_id,
        "seed": seed,
        "arena": arena.to_string(),
        "identity_mode": identity_mode.to_string(),
        "player_count": `${spec.player_count}`,
    };
    if (spec.chat_v2) {
        created_data.set("chat_v2", "true");
        created_data.set("challenges", bool_str(challenges_on));
        if (protocol_version != null) {
            created_data.set("protocol_version", protocol_version);
        }
    }
    append_event(
        state,
        "GameCreated",
        EventVisibility.Public,
        null,
        null,
        created_data,
    );

    let role_data: map<string, string> = {};
    for (let s in state.seats) {
        role_data.set(`role_${s.seat_id}`, s.role.to_string());
        role_data.set(`faction_${s.seat_id}`, s.faction.to_string());
        role_data.set(`name_${s.seat_id}`, s.display_name);
    }
    append_event(
        state,
        "RolesAssigned",
        EventVisibility.System,
        null,
        null,
        role_data,
    );

    // Advance straight into Night 0 Mafia Intro
    state.phase = PhaseKind.Night0MafiaIntro;
    append_event(state, "PhaseChanged", EventVisibility.Public, null, null, {
        "phase": `${PhaseKind.Night0MafiaIntro}`,
        "day": "0",
    });

    state
}

function record_rationale(state: GameState, seat_id: string, rationale: string) -> void
    throws never
{
    let clean = truncate_text(rationale, 600);
    if (clean.length() > 0) {
        append_event(
            state,
            "RationaleRecorded",
            EventVisibility.Private,
            seat_id,
            null,
            { "text": clean },
        );
    }
}

function record_last_will_update(
    state: GameState,
    spec: RulesetSpec,
    seat: Seat,
    will: string?,
) -> void throws never {
    if (!spec.enable_last_wills || will == null || !seat.alive) {
        return;
    }
    let clean = truncate_text(will, spec.last_will_max_chars);
    if (clean != seat.last_will) {
        seat.last_will = clean;
        append_event(
            state,
            "LastWillUpdated",
            EventVisibility.Private,
            seat.seat_id,
            null,
            { "text": clean },
        );
    }
}

function handle_whisper(
    state: GameState,
    spec: RulesetSpec,
    sender: Seat,
    target_id: string?,
    text: string,
) -> void throws never {
    if (
        !spec.enable_whispers
            || !sender.alive
            || sender.blackmailed
            || target_id == null
            || target_id == sender.seat_id
    ) {
        return;
    }
    let clean = truncate_text(text, spec.private_message_max_chars);
    if (clean.length() == 0) {
        return;
    }
    let tgt = find_seat(state.seats, target_id);
    if (tgt == null || !tgt.alive) {
        return;
    }
    // Public event announces the whisper occurred WITHOUT leaking its content!
    append_event(
        state,
        "WhisperAnnounced",
        EventVisibility.Public,
        sender.seat_id,
        target_id,
        {
            "from_name": sender.display_name,
            "to_name": tgt.display_name,
        },
    );
    // Whisper content event has Whisper visibility (only sender, recipient, Spy, Blackmailer see it).
    let ev = append_event(
        state,
        "WhisperContent",
        EventVisibility.Whisper,
        sender.seat_id,
        target_id,
        { "text": clean },
    );
    state.whispers.push(WhisperRecord {
        day: state.day,
        from_seat: sender.seat_id,
        to_seat: target_id,
        text: clean,
        sequence: ev.sequence,
    });
}

function handle_mayor_reveal(state: GameState, seat: Seat) -> void throws never {
    if (seat.role == Role.Mayor && seat.alive && !seat.mayor_revealed && !seat.blackmailed) {
        seat.mayor_revealed = true;
        seat.revealed_role = Role.Mayor;
        seat.revealed_faction = Faction.Town;
        append_event(
            state,
            "MayorRevealed",
            EventVisibility.Public,
            seat.seat_id,
            null,
            { "display_name": seat.display_name, "vote_weight": "3" },
        );
    }
}

// Processes a full Mafia backroom chat phase (Night 0 or Night N).
function apply_mafia_chat(
    state: GameState,
    spec: RulesetSpec,
    submissions: TurnSubmission[],
) -> void throws never {
    for (let sub in submissions) {
        let seat = find_seat(state.seats, sub.actor_seat);
        if (seat == null || !seat.alive || seat.faction != Faction.Mafia || seat.jailed) {
            continue;
        }
        record_rationale(state, seat.seat_id, sub.rationale_summary);
        record_last_will_update(state, spec, seat, sub.last_will_update);
        let msg = truncate_text(sub.private_message, spec.private_message_max_chars);
        if (msg.length() > 0) {
            append_event(
                state,
                "MafiaMessageSubmitted",
                EventVisibility.Mafia,
                seat.seat_id,
                null,
                { "text": msg },
            );
        }
    }
}

// Processes one Day Discussion round (public speech, whispers, optional Mayor reveal, Jailor day selection).
function apply_day_discussion_round(
    state: GameState,
    spec: RulesetSpec,
    submissions: TurnSubmission[],
) -> void throws never {
    if (spec.chat_v2) {
        return apply_v2_discussion_round(state, spec, submissions);
    }
    for (let sub in submissions) {
        let seat = find_seat(state.seats, sub.actor_seat);
        if (seat == null || !seat.alive) {
            continue;
        }
        record_rationale(state, seat.seat_id, sub.rationale_summary);
        record_last_will_update(state, spec, seat, sub.last_will_update);

        if (sub.action == ActionKind.RevealMayor) {
            handle_mayor_reveal(state, seat);
        }
        if (sub.action == ActionKind.Jail && seat.role == Role.Jailor && spec.enable_jail) {
            let tgt_id = sub.target_seat;
            if (tgt_id != null && tgt_id != seat.seat_id) {
                let tgt = find_seat(state.seats, tgt_id);
                if (tgt != null && tgt.alive) {
                    state.jailed_seat = tgt_id;
                    state.jailor_seat = seat.seat_id;
                    append_event(
                        state,
                        "JailSelected",
                        EventVisibility.Private,
                        seat.seat_id,
                        tgt_id,
                        { "target_name": tgt.display_name },
                    );
                }
            }
        }

        if (seat.blackmailed) {
            append_event(
                state,
                "BlackmailedSilence",
                EventVisibility.Public,
                seat.seat_id,
                null,
                { "text": "I am blackmailed." },
            );
        } else {
            let msg = truncate_text(sub.public_message, spec.public_message_max_chars);
            if (msg.length() > 0) {
                append_event(
                    state,
                    "PublicMessageSubmitted",
                    EventVisibility.Public,
                    seat.seat_id,
                    null,
                    { "text": msg, "round": `${state.discussion_round}` },
                );
            }
            handle_whisper(state, spec, seat, sub.whisper_target, sub.whisper_text);
        }
    }
}

// === CHAT V2 (classic7_v2) ===

const REASON_CLASSES: string[] = ["no_answer", "time_limit", "unusable_answer"];

class CutText {
    text: string,
    cut: bool,
}

// Trims to max_len at the last sentence end (. ! ?) inside the limit, else at the last space,
// else hard at max_len. `cut` is true when anything was dropped.
function cut_at_sentence(text: string, max_len: int) -> CutText throws never {
    let clean = text.trim();
    if (clean.length() <= max_len) {
        return CutText {
            text: clean,
            cut: false,
        };
    }
    let head = clean.slice(0, max_len);
    let sentence_end = [".", "!", "?"]
        .map((p) -> { head.last_index_of(p) ?? -1 })
        .reduce(
            (a, b) -> {
                if (a > b) {
                    a
                } else {
                    b
                }
            },
            -1,
        );
    let space = head.last_index_of(" ") ?? -1;
    let kept = if (sentence_end > 0) {
        head.slice(0, sentence_end + 1)
    } else if (space > 0) {
        head.slice(0, space).trim_end()
    } else {
        head
    };
    CutText {
        text: kept,
        cut: true,
    }
}

// v2 round: all living seats speak at once. Messages are emitted in the order
// SeededRng("${seed}:d${day}:r${round}:order") gives the living seats, then accepted challenges
// in that same order. A challenge is accepted only when challenge_open(state) and its target is
// another living seat; anything else is ignored with no event.
function apply_v2_discussion_round(
    state: GameState,
    spec: RulesetSpec,
    submissions: TurnSubmission[],
) -> void throws never {
    let living_ids = state.seats.filter((s) -> { s.alive }).map((s) -> {
        s.seat_id
    });
    let rng = SeededRng.new(
        `${state.seed}:d${state.day}:r${state.discussion_round}:order`,
    );
    let order = rng.shuffle(living_ids) catch (_) {
        baml.errors.InvalidArgument => living_ids,
    };
    let ordered = order.filter_map((sid) -> {
        submissions.find((s) -> { s.actor_seat == sid })
    });
    let round = `${state.discussion_round}`;
    for (let sub in ordered) {
        record_rationale(state, sub.actor_seat, sub.rationale_summary);
        let msg = cut_at_sentence(sub.public_message, spec.public_message_max_chars);
        if (msg.text.length() > 0) {
            append_event(
                state,
                "PublicMessageSubmitted",
                EventVisibility.Public,
                sub.actor_seat,
                null,
                { "text": msg.text, "round": round, "cut": bool_str(msg.cut) },
            );
        }
    }
    if (!challenge_open(state)) {
        return;
    }
    for (let sub in ordered) {
        let tgt_id = sub.target_seat;
        if (sub.action != ActionKind.Challenge || tgt_id == null || tgt_id == sub.actor_seat) {
            continue;
        }
        if (find_seat(state.seats, tgt_id)?.alive ?? false) {
            append_event(
                state,
                "ChallengeIssued",
                EventVisibility.Public,
                sub.actor_seat,
                tgt_id,
                { "round": round },
            );
        }
    }
}

// Living seats challenged in the current day and discussion round, in order of first challenge.
function challenged_seats(state: GameState) -> string[] throws never {
    let round = `${state.discussion_round}`;
    let out: string[] = [];
    for (let ev in state.events) {
        let t = ev.target_seat;
        if (
            ev.event_type == "ChallengeIssued"
                && ev.day == state.day
                && ev.data.get("round") == round
                && t != null
                && !out.includes(t)
                && (find_seat(state.seats, t)?.alive ?? false)
        ) {
            out.push(t);
        }
    }
    out
}

// v2 reply phase: each challenged living seat replies once (its first submission counts, even
// when empty); submissions from other seats are ignored.
function apply_day_reply(state: GameState, spec: RulesetSpec, submissions: TurnSubmission[]) -> void
    throws never
{
    let round = `${state.discussion_round}`;
    for (let sid in challenged_seats(state)) {
        let sub = submissions.find((s) -> { s.actor_seat == sid });
        if (sub == null) {
            continue;
        }
        record_rationale(state, sid, sub.rationale_summary);
        let msg = cut_at_sentence(sub.public_message, spec.public_message_max_chars);
        append_event(
            state,
            "ReplySubmitted",
            EventVisibility.Public,
            sid,
            null,
            { "text": msg.text, "round": round, "cut": bool_str(msg.cut) },
        );
    }
}

function check_reason_class(reason_class: string) -> void throws baml.errors.InvalidArgument {
    if (!REASON_CLASSES.includes(reason_class)) {
        throw baml.errors.InvalidArgument {
            message: `unknown reason class: ${reason_class}`,
        };
    }
}

// Private record of a call that failed after its retries. Holds no model name and no error text.
function record_call_failed(
    state: GameState,
    seat_id: string,
    phase: PhaseKind,
    reason_class: string,
    attempts: int,
    fallback: ActionKind,
) -> void throws baml.errors.InvalidArgument {
    check_reason_class(reason_class);
    append_event(
        state,
        "CallFailed",
        EventVisibility.Private,
        seat_id,
        null,
        {
            "phase": phase.to_string(),
            "reason_class": reason_class,
            "attempts": `${attempts}`,
            "fallback": fallback.to_string(),
        },
    );
}

// Ends the game as void (no result counts): emits GameVoided, phase Terminal, winner "VOID".
function record_game_voided(state: GameState, reason_class: string) -> void
    throws baml.errors.InvalidArgument
{
    check_reason_class(reason_class);
    state.phase = PhaseKind.Terminal;
    state.outcome = GameOutcome {
        winner_faction: "VOID",
        winning_seats: [],
        reason: reason_class,
        jester_winner_seat: null,
    };
    append_event(state, "GameVoided", EventVisibility.Public, null, null, {
        "reason_class": reason_class,
    });
}

// Processes Day Nomination phase: unique top nominee meeting nomination_threshold goes to Trial.
function apply_day_nomination(
    state: GameState,
    spec: RulesetSpec,
    submissions: TurnSubmission[],
) -> string? throws never {
    let tallies: map<string, int> = {};
    for (let sub in submissions) {
        let seat = find_seat(state.seats, sub.actor_seat);
        if (seat == null || !seat.alive) {
            continue;
        }
        record_rationale(state, seat.seat_id, sub.rationale_summary);
        record_last_will_update(state, spec, seat, sub.last_will_update);
        if (sub.action == ActionKind.RevealMayor) {
            handle_mayor_reveal(state, seat);
        }
        let weight = seat_vote_weight(seat);
        if (sub.action == ActionKind.Nominate) {
            let tgt_id = sub.target_seat;
            let tgt = if (tgt_id != null && tgt_id != seat.seat_id) {
                find_seat(state.seats, tgt_id)
            } else {
                null
            };
            if (tgt != null && tgt.alive) {
                tallies.set(tgt.seat_id, (tallies.get(tgt.seat_id) ?? 0) + weight);
                append_event(
                    state,
                    "NominationSubmitted",
                    EventVisibility.Public,
                    seat.seat_id,
                    tgt.seat_id,
                    {
                        "weight": `${weight}`,
                        "coerced": if (sub.coerced) { "true" } else { "false" },
                    },
                );
            } else {
                append_event(
                    state,
                    "NominationAbstained",
                    EventVisibility.Public,
                    seat.seat_id,
                    null,
                    { "coerced": if (sub.coerced) { "true" } else { "false" } },
                );
            }
        } else {
            append_event(
                state,
                "NominationAbstained",
                EventVisibility.Public,
                seat.seat_id,
                null,
                { "coerced": if (sub.coerced) { "true" } else { "false" } },
            );
        }
    }

    let best_seat: string? = null;
    let best_votes = 0;
    let tied = false;
    for (let k in tallies.keys().sort_by_key((x) -> { x })) {
        let v = tallies.get(k) ?? 0;
        if (v > best_votes) {
            best_votes = v;
            best_seat = k;
            tied = false;
        } else if (v == best_votes && v > 0) {
            tied = true;
        }
    }

    let nominee = if (!tied && best_seat != null && best_votes >= spec.nomination_threshold) {
        best_seat
    } else {
        null
    };
    state.nominee_seat = nominee;
    append_event(
        state,
        "NominationResolved",
        EventVisibility.Public,
        null,
        nominee,
        {
            "top_votes": `${best_votes}`,
            "threshold": `${spec.nomination_threshold}`,
            "tied": if (tied) { "true" } else { "false" },
        },
    );
    nominee
}

function apply_day_defense(state: GameState, spec: RulesetSpec, submission: TurnSubmission) -> void
    throws never
{
    let nom_id = state.nominee_seat;
    if (nom_id == null || submission.actor_seat != nom_id) {
        return;
    }
    let seat = find_seat(state.seats, nom_id);
    if (seat == null || !seat.alive) {
        return;
    }
    record_rationale(state, seat.seat_id, submission.rationale_summary);
    record_last_will_update(state, spec, seat, submission.last_will_update);
    let data: map<string, string> = if (seat.blackmailed) {
        { "text": "I am blackmailed." }
    } else if (spec.chat_v2) {
        let msg = cut_at_sentence(submission.public_message, spec.public_message_max_chars);
        { "text": msg.text, "cut": bool_str(msg.cut) }
    } else {
        {
            "text": truncate_text(submission.public_message, spec.public_message_max_chars),
        }
    };
    append_event(
        state,
        "DefenseSpeechSubmitted",
        EventVisibility.Public,
        seat.seat_id,
        null,
        data,
    );
}

// Resolves Majority Trial Vote (Guilty > half of eligible vote weight).
// Handles Jester lynch trigger & queues Jester Haunt candidates.
function apply_day_trial_vote(
    state: GameState,
    spec: RulesetSpec,
    submissions: TurnSubmission[],
) -> bool throws never {
    let nom_id = state.nominee_seat;
    if (nom_id == null) {
        return false;
    }
    let accused = find_seat(state.seats, nom_id);
    if (accused == null || !accused.alive) {
        return false;
    }

    let guilty_weight = 0;
    let innocent_weight = 0;
    let abstain_weight = 0;
    let guilty_or_abstain: string[] = [];

    for (let sub in submissions) {
        let voter = find_seat(state.seats, sub.actor_seat);
        if (voter == null || !voter.alive || voter.seat_id == nom_id) {
            continue;
        }
        record_rationale(state, voter.seat_id, sub.rationale_summary);
        let w = seat_vote_weight(voter);
        match (sub.action) {
            ActionKind.Guilty => {
                guilty_weight += w;
                guilty_or_abstain.push(voter.seat_id);
                append_event(
                    state,
                    "TrialVoteSubmitted",
                    EventVisibility.Public,
                    voter.seat_id,
                    nom_id,
                    { "verdict": "GUILTY", "weight": `${w}` },
                );
            },
            ActionKind.Innocent => {
                innocent_weight += w;
                append_event(
                    state,
                    "TrialVoteSubmitted",
                    EventVisibility.Public,
                    voter.seat_id,
                    nom_id,
                    { "verdict": "INNOCENT", "weight": `${w}` },
                );
            },
            _ => {
                abstain_weight += w;
                guilty_or_abstain.push(voter.seat_id);
                append_event(
                    state,
                    "TrialVoteSubmitted",
                    EventVisibility.Public,
                    voter.seat_id,
                    nom_id,
                    { "verdict": "ABSTAIN", "weight": `${w}` },
                );
            },
        }
    }

    // Standard majority of cast guilty vs innocent (strictly more Guilty than Innocent, and > 0 Guilty)
    let convicted = guilty_weight > innocent_weight && guilty_weight > 0;
    append_event(
        state,
        "TrialResolved",
        EventVisibility.Public,
        null,
        nom_id,
        {
            "convicted": if (convicted) { "true" } else { "false" },
            "guilty_weight": `${guilty_weight}`,
            "innocent_weight": `${innocent_weight}`,
            "abstain_weight": `${abstain_weight}`,
        },
    );

    if (convicted) {
        accused.alive = false;
        if (spec.reveal_role_on_death) {
            accused.revealed_role = accused.role;
            accused.revealed_faction = accused.faction;
        }
        let elim_data: map<string, string> = {
            "cause": `${DeathCause.TrialExecution}`,
            "display_name": accused.display_name,
        };
        if (spec.reveal_role_on_death) {
            elim_data.set("revealed_role", accused.role.to_string());
            elim_data.set("revealed_faction", accused.faction.to_string());
        }
        if (spec.enable_last_wills && accused.last_will.length() > 0) {
            elim_data.set("last_will", accused.last_will);
        }
        append_event(
            state,
            "PlayerEliminated",
            EventVisibility.Public,
            null,
            accused.seat_id,
            elim_data,
        );

        // Jester wins immediately on lynch and haunts a Guilty/Abstain voter next night!
        if (accused.role == Role.Jester) {
            state.pending_jester_seat = accused.seat_id;
            state.pending_jester_candidates = guilty_or_abstain;
            accused.jester_haunt_pending = true;
            append_event(
                state,
                "JesterLynched",
                EventVisibility.Public,
                accused.seat_id,
                null,
                {
                    "display_name": accused.display_name,
                    "haunt_candidates": guilty_or_abstain.join(","),
                },
            );
        }
    }

    // End of day: clear blackmail status & nominee
    for (let s in state.seats) {
        s.blackmailed = false;
    }
    state.nominee_seat = null;
    convicted
}

function apply_jail_interrogation(
    state: GameState,
    spec: RulesetSpec,
    messages: TurnSubmission[],
) -> void throws never {
    let jailed_id = state.jailed_seat;
    let jailor_id = state.jailor_seat;
    if (jailed_id == null || jailor_id == null) {
        return;
    }
    let prisoner = find_seat(state.seats, jailed_id);
    if (prisoner != null && prisoner.alive) {
        prisoner.jailed = true;
    }
    for (let sub in messages) {
        if (sub.actor_seat != jailed_id && sub.actor_seat != jailor_id) {
            continue;
        }
        record_rationale(state, sub.actor_seat, sub.rationale_summary);
        let msg = truncate_text(sub.private_message, spec.private_message_max_chars);
        if (msg.length() > 0) {
            append_event(
                state,
                "JailMessageSubmitted",
                EventVisibility.Jail,
                sub.actor_seat,
                jailed_id,
                {
                    "speaker_role": if (sub.actor_seat == jailor_id) {
                        "JAILOR"
                    } else {
                        "PRISONER"
                    },
                    "text": msg,
                },
            );
        }
    }
}

function commit_night_resolution(
    state: GameState,
    spec: RulesetSpec,
    submissions: map<string, TurnSubmission>,
    rng: SeededRng,
) -> NightResolution throws baml.errors.InvalidArgument {
    for (let sid in submissions.keys().sort_by_key((x) -> { x })) {
        let sub = submissions.get(sid);
        let seat = find_seat(state.seats, sid);
        if (sub != null && seat != null) {
            record_rationale(state, sid, sub.rationale_summary);
            record_last_will_update(state, spec, seat, sub.last_will_update);
            if (spec.chat_v2 && sub.action != ActionKind.Noop) {
                append_event(
                    state,
                    "NightActionSubmitted",
                    EventVisibility.Private,
                    sid,
                    sub.target_seat,
                    {
                        "action": sub.action.to_string(),
                        "role": seat.role.to_string(),
                        "faction": seat.faction.to_string(),
                    },
                );
            }
        }
    }

    let res = resolve_night_actions(state, spec, submissions, rng);

    for (let pr in res.private_results) {
        state.private_results.push(pr);
        append_event(
            state,
            "PrivateResultDelivered",
            EventVisibility.Private,
            pr.seat_id,
            pr.target_seat,
            { "kind": pr.kind, "summary": pr.summary },
        );
    }

    append_event(
        state,
        "NightResolved",
        EventVisibility.Public,
        null,
        null,
        {
            "death_count": `${res.deaths.length()}`,
            "saved_count": `${res.saved_seats.length()}`,
        },
    );

    for (let d in res.deaths) {
        let seat = find_seat(state.seats, d.seat_id);
        let causes_str = d.causes.map((c) -> { c.to_string() }).join(",");
        let data: map<string, string> = {
            "cause": causes_str,
            "display_name": seat?.display_name ?? d.seat_id,
            "cleaned": if (d.cleaned) { "true" } else { "false" },
        };
        let rr = d.revealed_role;
        if (rr != null) {
            data.set("revealed_role", rr.to_string());
        }
        let rf = d.revealed_faction;
        if (rf != null) {
            data.set("revealed_faction", rf.to_string());
        }
        let rw = d.revealed_will;
        if (rw != null) {
            data.set("last_will", rw);
        }
        let dn = d.death_note;
        if (dn != null) {
            data.set("death_note", dn);
        }
        append_event(
            state,
            "PlayerEliminated",
            EventVisibility.Public,
            null,
            d.seat_id,
            data,
        );
    }

    res
}

function finalize_if_terminal(state: GameState, spec: RulesetSpec) -> GameOutcome? throws never {
    let outcome = check_win_condition(state, spec);
    if (outcome != null) {
        state.phase = PhaseKind.Terminal;
        state.outcome = outcome;
        let data: map<string, string> = {
            "winner_faction": outcome.winner_faction,
            "winning_seats": outcome.winning_seats.join(","),
            "reason": outcome.reason,
        };
        let jw = outcome.jester_winner_seat;
        if (jw != null) {
            data.set("jester_winner_seat", jw);
        }
        append_event(
            state,
            "GameTerminated",
            EventVisibility.Public,
            null,
            null,
            data,
        );
    }
    outcome
}

function advance_phase(
    state: GameState,
    next_phase: PhaseKind,
    next_day: int,
    next_round: int = 0,
) -> void throws never {
    state.phase = next_phase;
    state.day = next_day;
    state.discussion_round = next_round;
    append_event(state, "PhaseChanged", EventVisibility.Public, null, null, {
        "phase": next_phase.to_string(),
        "day": `${next_day}`,
        "round": `${next_round}`,
    });
}

// One digest line for a Public event using character names (never raw seat IDs), or null.
function digest_line(state: GameState, ev: GameEvent) -> string? throws never {
    let name_of = (sid: string?) -> string {
        match (sid) {
            null => "?",
            let s: string => find_seat(state.seats, s)?.display_name ?? s,
        }
    };
    let actor = name_of(ev.actor_seat);
    let target = name_of(ev.target_seat);
    match (ev.event_type) {
        "ChallengeIssued" => `${actor} challenged ${target}`,
        "NominationSubmitted" => `${actor} nominated ${target}`,
        "TrialVoteSubmitted" =>
            `Vote on ${target}: ${actor} ${ev.data.get("verdict") ?? "ABSTAIN"}`,
        "NightResolved" => if (ev.data.get("death_count") == "0") {
            "Nobody died overnight."
        } else {
            null
        },
        "PlayerEliminated" => {
            let role = ev.data.get("revealed_role") ?? "role hidden";
            let tgt_name = ev.data.get("display_name") ?? target;
            `${tgt_name} died (${ev.data.get("cause") ?? "unknown"}), revealed ${role}`
        },
        _ => null,
    }
}

// Engine-written summary of one day (or Night 0 when day == 0) for v2 memory: challenge pairs,
// nominations, every trial vote, deaths with the revealed role, or overnight saves.
function day_digest(state: GameState, day: int) -> string throws never {
    let label = if (day == 0) { "Night 0" } else { `Day ${day}` };
    let lines = state.events
        .filter((e) -> {
            e.day == day && e.visibility == EventVisibility.Public
        })
        .filter_map((e) -> { digest_line(state, e) });
    if (lines.length() == 0) {
        return `${label}: nothing recorded.`;
    }
    `${label}:\n${lines.join("\n")}`
}

// Identity-blind fail-closed observation builder for a specific seat.
function build_observation(state: GameState, seat_id: string, memory: string = "") -> Observation
    throws baml.errors.InvalidArgument
{
    let me = find_seat(state.seats, seat_id)
        ?? throw baml.errors.InvalidArgument {
            message: `unknown seat_id: ${seat_id}`,
        };

    let teammates = if (me.faction == Faction.Mafia) {
        state.seats
            .filter((s) -> {
                s.faction == Faction.Mafia && s.seat_id != me.seat_id
            })
            .map((s) -> {
                `${s.seat_id} (${s.display_name}, ${s.role.to_string()})`
            })
    } else {
        []
    };

    let seat_views = state.seats.map((s) -> {
        let rr = s.revealed_role;
        let rf = s.revealed_faction;
        let rw: string? = if (!s.alive && !s.cleaned) {
            s.forged_will
                ?? (if (s.last_will.length() > 0) {
                    s.last_will
                } else {
                    null
                })
        } else {
            null
        };
        SeatPublicView {
            seat_id: s.seat_id,
            display_name: s.display_name,
            alive: s.alive,
            mayor_revealed: s.mayor_revealed,
            revealed_role: if (rr != null) { rr.to_string() } else { null },
            revealed_faction: if (rf != null) { rf.to_string() } else { null },
            revealed_last_will: rw,
        }
    });

    let public_log: PublicEventView[] = [];
    let mafia_log: PublicEventView[] = [];
    let jail_log: PublicEventView[] = [];

    for (let ev in state.events) {
        match (ev.visibility) {
            EventVisibility.Public => {
                let text = ev.data.get("text")
                    ?? ev.data.get("verdict")
                    ?? ev.data.get("cause")
                    ?? ev.data.get("phase")
                    ?? "";
                public_log.push(PublicEventView {
                    sequence: ev.sequence,
                    day: ev.day,
                    phase: ev.phase.to_string(),
                    event_type: ev.event_type,
                    actor_seat: ev.actor_seat,
                    target_seat: ev.target_seat,
                    summary: text,
                });
            },
            EventVisibility.Mafia => {
                if (me.faction == Faction.Mafia) {
                    mafia_log.push(PublicEventView {
                        sequence: ev.sequence,
                        day: ev.day,
                        phase: ev.phase.to_string(),
                        event_type: ev.event_type,
                        actor_seat: ev.actor_seat,
                        target_seat: ev.target_seat,
                        summary: ev.data.get("text") ?? "",
                    });
                }
            },
            EventVisibility.Jail => {
                let in_jail_convo = (state.jailor_seat == me.seat_id)
                    || (ev.target_seat == me.seat_id)
                    || (ev.actor_seat == me.seat_id);
                if (in_jail_convo) {
                    // Prisoner never sees Jailor's seat_id (anonymity in Jail!)
                    let shown_actor = if (
                        ev.data.get("speaker_role") == "JAILOR" && me.role != Role.Jailor
                    ) {
                        "JAILOR"
                    } else {
                        ev.actor_seat
                    };
                    jail_log.push(PublicEventView {
                        sequence: ev.sequence,
                        day: ev.day,
                        phase: ev.phase.to_string(),
                        event_type: ev.event_type,
                        actor_seat: shown_actor,
                        target_seat: ev.target_seat,
                        summary: ev.data.get("text") ?? "",
                    });
                }
            },
            _ => {},
        }
    }

    let chat_v2 = (get_ruleset(state.ruleset_id) catch (_) {
        UnknownRulesetError => null,
    })?.chat_v2
        ?? false;
    // v2: today's public log plus a digest per earlier day. v1: last 72 public events.
    let trimmed_public_log = if (chat_v2) {
        public_log.filter((e) -> { e.day == state.day })
    } else if (public_log.length() > V1_PUBLIC_LOG_WINDOW) {
        public_log.slice(
            public_log.length() - V1_PUBLIC_LOG_WINDOW,
            public_log.length(),
        )
    } else {
        public_log
    };
    let day_digests: string[] = [];
    if (chat_v2) {
        let has_n0_outcome = state.day >= 1
            && state.events.some((e) -> {
                e.day == 0
                    && e.visibility == EventVisibility.Public
                    && (e.event_type == "NightResolved" || e.event_type == "PlayerEliminated")
            });
        if (has_n0_outcome) {
            day_digests.push(day_digest(state, 0));
        }
        let d = 1;
        while (d < state.day) {
            day_digests.push(day_digest(state, d));
            d += 1;
        }
    }

    // Whisper visibility: sender, recipient, Spy, or Blackmailer.
    let can_eavesdrop = me.role is Role.Spy | Role.Blackmailer;
    let visible_whispers = state.whispers.filter((w) -> {
        can_eavesdrop || w.from_seat == me.seat_id || w.to_seat == me.seat_id
    });

    let my_results = state.private_results.filter((r) -> { r.seat_id == me.seat_id });
    let legal_actions = legal_actions_for_seat(state, me);
    let legal_targets = state.seats
        .filter((s) -> { s.alive && s.seat_id != me.seat_id })
        .map((s) -> { s.seat_id });

    Observation {
        game_id: state.game_id,
        ruleset_id: state.ruleset_id,
        day: state.day,
        phase: state.phase,
        discussion_round: state.discussion_round,
        your_seat: me.seat_id,
        your_name: me.display_name,
        your_role: me.role,
        your_faction: me.faction,
        your_alive: me.alive,
        your_blackmailed: me.blackmailed,
        your_jailed: me.jailed,
        your_last_will: me.last_will,
        your_shots_remaining: me.shots_remaining,
        your_executions_remaining: me.executions_remaining,
        mafia_teammates: teammates,
        legal_actions: legal_actions,
        legal_targets: legal_targets,
        nominee_seat: state.nominee_seat,
        seats: seat_views,
        public_log: trimmed_public_log,
        day_digests: day_digests,
        mafia_log: mafia_log,
        jail_log: jail_log,
        whisper_log: visible_whispers,
        private_results: my_results,
        memory: memory,
    }
}

// Fail-closed payload guard ensuring no provenance/identity keys leak into observations or event bundles.
// Checks JSON object keys only (never speech/will string values, so players quoting "rating" or
// "provider" in dialogue never trigger false-positive rejections).
function json_has_forbidden_key(node: json, depth: int) -> bool throws never {
    if (depth > 16) {
        return false;
    }
    let obj = baml.json.to<map<string, json>>(node) catch_all (_) {
        _ => null,
    };
    if (obj != null) {
        for (let k in obj.keys()) {
            let lk = k.to_lower_case();
            if (FORBIDDEN_OBSERVATION_KEYS.includes(lk)) {
                return true;
            }
            let child = obj.get(k);
            if (child != null && json_has_forbidden_key(child, depth + 1)) {
                return true;
            }
        }
        return false;
    }
    let arr = baml.json.to<json[]>(node) catch_all (_) {
        _ => null,
    };
    if (arr != null) {
        for (let item in arr) {
            if (json_has_forbidden_key(item, depth + 1)) {
                return true;
            }
        }
    }
    false
}

function assert_payload_identity_safe(json_text: string) -> bool throws never {
    let parsed = baml.json.parse(json_text) catch_all (_) {
        _ => null,
    };
    if (parsed != null) {
        return !json_has_forbidden_key(parsed, 0);
    }
    // Non-JSON fallback: fail closed on key-shaped tokens (`"key":`).
    let lower = json_text.to_lower_case();
    !FORBIDDEN_OBSERVATION_KEYS.some((k) -> { lower.includes(`"${k}":`) })
}

// === NOIR THEATER TIMELINE PROJECTION (pure function of GameState -> browser-ready beats) ===

class TheaterCastMember {
    seat_id: string,
    display_name: string,
    model_slug: string,
    model_label: string,
    lab: string,
    role: string,
    faction: string,
    archetype: string,
    voice_id: string,
}

class TheaterBeat {
    id: string,
    sequence: int,
    day: int,
    phase: string,
    kind: string,
    visibility: string,
    actor_seat: string?,
    target_seat: string?,
    text: string,
    meta: map<string, string>,
    duration_ms: int,
    t_start_ms: int,
    drama_score: float,
    town_win_prob: float,
    mafia_win_prob: float,
    neutral_win_prob: float,
}

class TheaterTimeline {
    game_id: string,
    ruleset_id: string,
    seed: string,
    arena: string,
    tip_hash: string,
    total_duration_ms: int,
    winner_faction: string,
    reason: string,
    cast: TheaterCastMember[],
    beats: TheaterBeat[],
}

function estimate_beat_duration_ms(kind: string, text: string) -> int throws never {
    match (kind) {
        "phase" => 1600,
        "vote" | "nomination" | "challenge" => 950,
        "night_action" => 1600,
        "intel" => 1900,
        "whisper_announce" => 1100,
        "death" | "jester" | "verdict" => 3200,
        "night_summary" => 2200,
        _ => {
            let words = text.trim().split(" ").length();
            let ms = 1400 + words * 270;
            if (ms > 14000) {
                14000
            } else if (ms < 1600) {
                1600
            } else {
                ms
            }
        },
    }
}

function build_theater_timeline(state: GameState, cast: TheaterCastMember[]) -> TheaterTimeline
    throws never
{
    let beats: TheaterBeat[] = [];
    let clock_ms = 0;

    // Track living counts as we walk events for fast analytic win-prob eval bar
    let alive_map: map<string, bool> = {};
    let faction_map: map<string, Faction> = {};
    for (let s in state.seats) {
        alive_map.set(s.seat_id, true);
        faction_map.set(s.seat_id, s.faction);
    }

    for (let ev in state.events) {
        if (ev.event_type == "PlayerEliminated") {
            let dead = ev.target_seat;
            if (dead != null) {
                alive_map.set(dead, false);
            }
        }
        let kind = match (ev.event_type) {
            "PhaseChanged" => "phase",
            "PublicMessageSubmitted" => "speech",
            "DefenseSpeechSubmitted" => "defense",
            "MafiaMessageSubmitted" => "mafia_chat",
            "JailMessageSubmitted" => "jail_chat",
            "WhisperAnnounced" => "whisper_announce",
            "WhisperContent" => "whisper_secret",
            "NominationSubmitted" => "nomination",
            "TrialVoteSubmitted" => "vote",
            "TrialResolved" => "trial_result",
            "NightActionSubmitted" => "night_action",
            "NightResolved" => "night_summary",
            "PlayerEliminated" => "death",
            "MayorRevealed" => "mayor_reveal",
            "JesterLynched" => "jester",
            "RationaleRecorded" => "diary",
            "LastWillUpdated" => "last_will",
            "PrivateResultDelivered" => "intel",
            "GameTerminated" => "verdict",
            "BlackmailedSilence" => "blackmailed",
            "ChallengeIssued" => "challenge",
            "ReplySubmitted" => "reply",
            _ => "skip",
        };
        if (kind == "skip") {
            continue;
        }

        // Compute alive counts for state-value eval ribbon
        let n_town = 0;
        let n_mafia = 0;
        let n_nk = 0;
        for (let sid in alive_map.keys()) {
            if (!(alive_map.get(sid) ?? false)) {
                continue;
            }
            let f = faction_map.get(sid) ?? Faction.Town;
            match (f) {
                Faction.Town => {
                    n_town += 1;
                },
                Faction.Mafia => {
                    n_mafia += 1;
                },
                Faction.NeutralKilling => {
                    n_nk += 1;
                },
                _ => {},
            }
        }

        // Smooth interpretable state-value probability ribbon (overridden to 1.0 on GameTerminated)
        let town_p = 0.5;
        let mafia_p = 0.5;
        let neut_p = 0.0;
        if (ev.event_type == "GameTerminated") {
            let wf = ev.data.get("winner_faction") ?? "DRAW";
            if (wf == "TOWN") {
                town_p = 1.0;
                mafia_p = 0.0;
                neut_p = 0.0;
            } else if (wf == "MAFIA") {
                town_p = 0.0;
                mafia_p = 1.0;
                neut_p = 0.0;
            } else if (wf == "NEUTRAL_KILLING") {
                town_p = 0.0;
                mafia_p = 0.0;
                neut_p = 1.0;
            } else {
                town_p = 0.34;
                mafia_p = 0.33;
                neut_p = 0.33;
            }
        } else {
            let mafia_power = (n_mafia * 2.15).exp();
            let town_power = (n_town * 0.72).exp();
            let nk_power = if (n_nk > 0) { (n_nk * 1.45).exp() } else { 0.0 };
            let denom = mafia_power + town_power + nk_power;
            town_p = town_power / denom;
            mafia_p = mafia_power / denom;
            neut_p = nk_power / denom;
        }

        let text = ev.data.get("text")
            ?? ev.data.get("summary")
            ?? ev.data.get("action")
            ?? ev.data.get("reason")
            ?? ev.data.get("cause")
            ?? ev.data.get("phase")
            ?? "";
        let dur = if (kind is "diary" | "last_will" | "whisper_secret") {
            0 // Sidecar X-ray beats attach instantaneously to timeline without inflating playback time
        } else {
            estimate_beat_duration_ms(kind, text)
        };
        let drama = match (kind) {
            "death" | "jester" | "verdict" | "mayor_reveal" => 1.0,
            "trial_result" | "jail_chat" | "defense" | "reply" => 0.75,
            "mafia_chat" | "whisper_secret" | "intel" => 0.6,
            _ => 0.25,
        };

        beats.push(TheaterBeat {
            id: `b-${ev.sequence}`,
            sequence: ev.sequence,
            day: ev.day,
            phase: ev.phase.to_string(),
            kind: kind,
            visibility: ev.visibility.to_string(),
            actor_seat: ev.actor_seat,
            target_seat: ev.target_seat,
            text: text,
            meta: ev.data,
            duration_ms: dur,
            t_start_ms: clock_ms,
            drama_score: drama,
            town_win_prob: town_p,
            mafia_win_prob: mafia_p,
            neutral_win_prob: neut_p,
        });
        clock_ms += dur;
    }

    TheaterTimeline {
        game_id: state.game_id,
        ruleset_id: state.ruleset_id,
        seed: state.seed,
        arena: state.arena.to_string(),
        tip_hash: state.tip_hash,
        total_duration_ms: clock_ms,
        winner_faction: state.outcome?.winner_faction ?? "IN_PROGRESS",
        reason: state.outcome?.reason ?? "",
        cast: cast,
        beats: beats,
    }
}
