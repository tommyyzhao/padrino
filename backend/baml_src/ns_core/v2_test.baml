// Chat v2 engine tests: classic7_v2 ruleset, challenges, replies, sentence cut, failed calls, memory.

const ALL_PHASES: PhaseKind[] = [
    PhaseKind.Setup,
    PhaseKind.Night0MafiaIntro,
    PhaseKind.DayDiscussion,
    PhaseKind.DayNomination,
    PhaseKind.DayDefense,
    PhaseKind.DayTrialVote,
    PhaseKind.DayReply,
    PhaseKind.NightJail,
    PhaseKind.NightMafiaChat,
    PhaseKind.NightActions,
    PhaseKind.Terminal,
];

function events_of(state: GameState, event_type: string) -> GameEvent[] throws never {
    state.events.filter((e) -> { e.event_type == event_type })
}

function count_role(roles: Role[], role: Role) -> int throws never {
    roles.filter((r) -> { r == role }).length()
}

function speak(seat_id: string, text: string) -> TurnSubmission throws never {
    let sub = blank_sub(seat_id);
    sub.public_message = text;
    sub
}

function challenge(seat_id: string, target: string?) -> TurnSubmission throws never {
    blank_sub(seat_id, action = ActionKind.Challenge, target = target)
}

testset "ProtocolV2" {
    test "classic7_v2 spec" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        assert.equal(spec.ruleset_id, "classic7_v2");
        assert.equal(spec.player_count, 7);
        assert.equal(count_role(spec.roles, Role.MafiaGoon), 2);
        assert.equal(count_role(spec.roles, Role.Sheriff), 1);
        assert.equal(count_role(spec.roles, Role.Doctor), 1);
        assert.equal(count_role(spec.roles, Role.Villager), 3);
        assert.equal(spec.roles.length(), 7);
        assert.is_true(spec.reveal_role_on_death);
        assert.equal(spec.max_days, 5);
        assert.equal(spec.discussion_rounds_per_day, 2);
        assert.equal(spec.public_message_max_chars, 320);
        assert.is_true(spec.chat_v2);
        assert.is_true(spec.challenges);
        assert.is_true(all_ruleset_ids().includes(CLASSIC7_V2_ID));
        for (let id in [CLASSIC7_ID, SALEM15_ID]) {
            let v1 = get_ruleset(id);
            assert.is_true(!v1.chat_v2);
            assert.is_true(!v1.challenges);
        }
    }

    test "create_game stamps v2 keys only on v2" {
        let g = create_game("g-v2", CLASSIC7_V2_ID, "s-v2", protocol_version = "pv-1");
        assert.is_true(g.challenges);
        let created = g.events[0].data;
        assert.equal(created.get("chat_v2"), "true");
        assert.equal(created.get("challenges"), "true");
        assert.equal(created.get("protocol_version"), "pv-1");

        let off = create_game("g-v2-off", CLASSIC7_V2_ID, "s-v2", challenges = false);
        assert.is_true(!off.challenges);
        assert.equal(off.events[0].data.get("challenges"), "false");
        assert.equal(off.events[0].data.get("protocol_version"), null);

        // v1 never gets challenges or v2 keys, whatever is passed.
        let v1 = create_game(
            "g-v1",
            CLASSIC7_ID,
            "s-v1",
            challenges = true,
            protocol_version = "pv-1",
        );
        assert.is_true(!v1.challenges);
        assert.equal(v1.events[0].data.get("chat_v2"), null);
        assert.equal(v1.events[0].data.get("challenges"), null);
        assert.equal(v1.events[0].data.get("protocol_version"), null);
        assert.equal(
            v1.tip_hash,
            create_game("g-v1", CLASSIC7_ID, "s-v1").tip_hash,
        )
    }

    test "Challenge legal except day1 round1 and when off" {
        let g = create_game("g-legal", CLASSIC7_V2_ID, "s-legal");
        let s = g.seats[0];
        advance_phase(g, PhaseKind.DayDiscussion, 1, next_round = 1);
        assert.is_true(!legal_actions_for_seat(g, s).includes(ActionKind.Challenge));
        advance_phase(g, PhaseKind.DayDiscussion, 1, next_round = 2);
        assert.is_true(legal_actions_for_seat(g, s).includes(ActionKind.Challenge));
        advance_phase(g, PhaseKind.DayDiscussion, 2, next_round = 1);
        assert.is_true(legal_actions_for_seat(g, s).includes(ActionKind.Challenge));
        advance_phase(g, PhaseKind.DayNomination, 2);
        assert.is_true(!legal_actions_for_seat(g, s).includes(ActionKind.Challenge));
        advance_phase(g, PhaseKind.DayReply, 2, next_round = 1);
        assert.equal(legal_actions_for_seat(g, s), [ActionKind.Noop]);

        let off = create_game("g-legal-off", CLASSIC7_V2_ID, "s-legal", challenges = false);
        advance_phase(off, PhaseKind.DayDiscussion, 2, next_round = 2);
        assert.is_true(
            !legal_actions_for_seat(off, off.seats[0]).includes(ActionKind.Challenge),
        );

        let v1 = create_game("g-legal-v1", CLASSIC7_ID, "s-legal");
        advance_phase(v1, PhaseKind.DayDiscussion, 2, next_round = 2);
        assert.is_true(
            !legal_actions_for_seat(v1, v1.seats[0]).includes(ActionKind.Challenge),
        )
    }

    test "fallback table never Guilty" {
        for (let p in ALL_PHASES) {
            let fb = fallback_action(p);
            assert.is_true(fb != ActionKind.Guilty);
            let expected = if (p is PhaseKind.DayNomination | PhaseKind.DayTrialVote) {
                ActionKind.Abstain
            } else {
                ActionKind.Noop
            };
            assert.equal(fb, expected);
        }
    }
}

// Sized so the whole `baml test` run stays under 60 s.
const V2_FUZZ_GAMES = 500;

// A v2 game at the given day and discussion round (challenges as the ruleset default unless set).
function v2_game_at(game_id: string, day: int, round: int, challenges: bool? = null) -> GameState
    throws UnknownRulesetError | baml.errors.InvalidArgument
{
    let g = create_game(
        game_id,
        CLASSIC7_V2_ID,
        `seed-${game_id}`,
        challenges = challenges,
    );
    advance_phase(g, PhaseKind.DayDiscussion, day, next_round = round);
    g
}

testset "ProtocolV2Engine" {
    test "v2 defence is cut at a sentence end and carries cut; v1 is unchanged" {
        let long = `${"I was home all night. ".repeat(14)}And one more thing`;
        let g = v2_game_at("defence-v2", 1, 0);
        g.nominee_seat = "P01";
        apply_day_defense(g, get_ruleset(CLASSIC7_V2_ID), speak("P01", long));
        let ev = events_of(g, "DefenseSpeechSubmitted")[0];
        let text = ev.data.get("text") ?? "";
        assert.is_true(text.length() <= V2_MESSAGE_HARD_LIMIT);
        assert.is_true(text.ends_with("night."));
        assert.equal(ev.data.get("cut"), "true");
        let short = v2_game_at("defence-v2-short", 1, 0);
        short.nominee_seat = "P01";
        apply_day_defense(short, get_ruleset(CLASSIC7_V2_ID), speak("P01", "Not me."));
        assert.equal(
            events_of(short, "DefenseSpeechSubmitted")[0].data.get("cut"),
            "false",
        );
        let v1 = create_game("defence-v1", CLASSIC7_ID, "seed-defence-v1");
        v1.nominee_seat = "P01";
        apply_day_defense(v1, get_ruleset(CLASSIC7_ID), speak("P01", long));
        let v1_ev = events_of(v1, "DefenseSpeechSubmitted")[0];
        assert.equal(v1_ev.data.get("cut"), null);
        assert.equal(v1_ev.data.get("text"), truncate_text(long, 600))
    }

    test "cut at sentence end" {
        let short = cut_at_sentence("  Short and sweet.  ", 320);
        assert.equal(short.text, "Short and sweet.");
        assert.is_true(!short.cut);

        let long_sentence = `${"a".repeat(300)}. ${"b".repeat(50)}`;
        let c1 = cut_at_sentence(long_sentence, 320);
        assert.equal(c1.text, `${"a".repeat(300)}.`);
        assert.is_true(c1.cut);

        let c2 = cut_at_sentence(
            `${"a".repeat(100)}! ${"b".repeat(100)}? ${"c".repeat(200)}`,
            320,
        );
        assert.equal(c2.text, `${"a".repeat(100)}! ${"b".repeat(100)}?`);

        let c3 = cut_at_sentence("word ".repeat(80), 320);
        assert.is_true(c3.cut);
        assert.is_true(c3.text.length() <= 320);
        assert.is_true(c3.text.ends_with("word"));

        let c4 = cut_at_sentence("x".repeat(400), 320);
        assert.equal(c4.text.length(), 320);
        assert.is_true(c4.cut);

        // Through the engine: v2 messages carry `cut`, v1 messages do not.
        let g = v2_game_at("g-cut", 1, 1);
        let spec = get_ruleset(CLASSIC7_V2_ID);
        apply_day_discussion_round(g, spec, [speak(g.seats[0].seat_id, long_sentence)]);
        let msg = events_of(g, "PublicMessageSubmitted")[0];
        assert.equal(msg.data.get("text"), `${"a".repeat(300)}.`);
        assert.equal(msg.data.get("cut"), "true");
        assert.equal(msg.data.get("round"), "1");

        let v1 = create_game("g-cut-v1", CLASSIC7_ID, "seed-cut");
        advance_phase(v1, PhaseKind.DayDiscussion, 1, next_round = 1);
        apply_day_discussion_round(v1, get_ruleset(CLASSIC7_ID), [
            speak(v1.seats[0].seat_id, long_sentence),
        ]);
        let v1_msg = events_of(v1, "PublicMessageSubmitted")[0];
        assert.equal(v1_msg.data.get("cut"), null);
        assert.equal(v1_msg.data.get("text"), long_sentence)
    }

    test "statement order is seeded shuffle" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let a = v2_game_at("g-order", 1, 2);
        let b = v2_game_at("g-order", 1, 2);
        let ids = a.seats.map((s) -> { s.seat_id });
        let subs_a = ids.map((id) -> {
            let sub = speak(id, `hello from ${id}`);
            sub.action = ActionKind.Challenge;
            sub.target_seat = if (id == "P01") { "P02" } else { "P01" };
            sub
        });
        let subs_b = subs_a.map((s) -> { s }).reverse();
        apply_day_discussion_round(a, spec, subs_a);
        apply_day_discussion_round(b, spec, subs_b);

        let expected = SeededRng.new(`seed-g-order:d1:r2:order`).shuffle(ids);
        let spoke_a = events_of(a, "PublicMessageSubmitted").map((e) -> { e.actor_seat ?? "" });
        let spoke_b = events_of(b, "PublicMessageSubmitted").map((e) -> { e.actor_seat ?? "" });
        let challenged_a = events_of(a, "ChallengeIssued").map((e) -> { e.actor_seat ?? "" });
        assert.equal(spoke_a, expected);
        assert.equal(spoke_b, expected);
        assert.equal(challenged_a, expected);
        assert.equal(a.tip_hash, b.tip_hash);
        assert.is_true(expected != ids);
        // All messages come before all challenges.
        let last_msg = events_of(a, "PublicMessageSubmitted").at(-1)?.sequence ?? 0;
        let first_ch = events_of(a, "ChallengeIssued").at(0)?.sequence ?? 0;
        assert.is_true(last_msg < first_ch)
    }

    test "invalid challenge target becomes Noop" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-invalid", 2, 1);
        g.seats[6].alive = false;
        apply_day_discussion_round(g, spec, [
            challenge("P01", "P01"),
            challenge("P02", null),
            challenge("P03", "P07"),
            challenge("P04", "P99"),
            challenge("P05", "P06"),
        ]);
        let chs = events_of(g, "ChallengeIssued");
        assert.equal(chs.length(), 1);
        assert.equal(chs[0].actor_seat, "P05");
        assert.equal(chs[0].target_seat, "P06");
        assert.equal(chs[0].visibility, EventVisibility.Public);
        assert.equal(chs[0].data, { "round": "1" });
        assert.equal(challenged_seats(g), ["P06"])
    }

    test "challenge in day 1 round 1 is ignored" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-d1r1", 1, 1);
        apply_day_discussion_round(g, spec, [challenge("P01", "P02"), challenge("P03", "P04")]);
        assert.equal(events_of(g, "ChallengeIssued").length(), 0);
        assert.equal(challenged_seats(g), []);
        advance_phase(g, PhaseKind.DayDiscussion, 1, next_round = 2);
        apply_day_discussion_round(g, spec, [challenge("P01", "P02")]);
        assert.equal(events_of(g, "ChallengeIssued").length(), 1)
    }

    test "challenges off never emits ChallengeIssued" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-off", 2, 2, challenges = false);
        apply_day_discussion_round(g, spec, [challenge("P01", "P02"), challenge("P03", "P04")]);
        assert.equal(events_of(g, "ChallengeIssued").length(), 0);
        let i = 0;
        while (i < 20) {
            let f = run_scripted_fuzz_game(
                `fuzz-v2-off-${i}`,
                CLASSIC7_V2_ID,
                `v2-off-seed-${i}`,
                challenges = false,
            );
            assert.equal(events_of(f, "ChallengeIssued").length(), 0);
            assert.equal(events_of(f, "ReplySubmitted").length(), 0);
            assert.not_null(f.outcome);
            i += 1;
        }
    }

    test "one reply per challenged seat" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-reply", 2, 1);
        apply_day_discussion_round(g, spec, [
            challenge("P01", "P02"),
            challenge("P03", "P02"),
            challenge("P05", "P04"),
        ]);
        let targets = challenged_seats(g);
        assert.equal(targets.length(), 2);
        assert.is_true(targets.includes("P02") && targets.includes("P04"));

        advance_phase(g, PhaseKind.DayReply, 2, next_round = 1);
        assert.equal(challenged_seats(g), targets);
        apply_day_reply(g, spec, [
            speak("P02", "First answer."),
            speak("P02", "Second answer."),
            speak("P06", "I was not asked."),
            speak("P04", `${"z".repeat(330)}. tail`),
        ]);
        let replies = events_of(g, "ReplySubmitted");
        assert.equal(replies.length(), 2);
        let p02 = replies.find((e) -> { e.actor_seat == "P02" });
        assert.equal(p02?.data, {
            "text": "First answer.",
            "round": "1",
            "cut": "false",
        });
        assert.equal(p02?.visibility, EventVisibility.Public);
        let p04 = replies.find((e) -> { e.actor_seat == "P04" });
        assert.equal(p04?.data?.get("cut"), "true");
        assert.is_true((p04?.data?.get("text")?.length() ?? 999) <= 320);
        assert.equal(p04?.phase, PhaseKind.DayReply)
    }

    test "round with no challenge has no reply" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-noreply", 2, 1);
        apply_day_discussion_round(g, spec, [speak("P01", "Just talking.")]);
        assert.equal(challenged_seats(g), []);
        // A challenge from an earlier round does not carry over.
        apply_day_discussion_round(g, spec, [challenge("P01", "P02")]);
        advance_phase(g, PhaseKind.DayDiscussion, 2, next_round = 2);
        assert.equal(challenged_seats(g), [])
    }

    test "CallFailed data holds no model name" {
        let g = v2_game_at("g-fail", 2, 1);
        record_call_failed(
            g,
            "P03",
            PhaseKind.DayDiscussion,
            "time_limit",
            2,
            ActionKind.Noop,
        );
        record_call_failed(
            g,
            "P04",
            PhaseKind.DayTrialVote,
            "unusable_answer",
            2,
            ActionKind.Abstain,
        );
        let fails = events_of(g, "CallFailed");
        assert.equal(fails.length(), 2);
        assert.equal(fails[0].visibility, EventVisibility.Private);
        assert.equal(fails[0].actor_seat, "P03");
        assert.equal(fails[0].data, {
            "phase": "DayDiscussion",
            "reason_class": "time_limit",
            "attempts": "2",
            "fallback": "Noop",
        });
        assert.equal(fails[1].data.get("fallback"), "Abstain");
        assert.is_true(assert_payload_identity_safe(baml.json.stringify(fails)));
        // Only the three reason classes are accepted (no free error text in events).
        let bad = record_call_failed(
            g,
            "P03",
            PhaseKind.DayDiscussion,
            "openai 500: model gpt-x failed",
            1,
            ActionKind.Noop,
        ) catch (e) {
            baml.errors.InvalidArgument => "rejected",
        };
        assert.equal(bad, "rejected");
        assert.equal(events_of(g, "CallFailed").length(), 2);
        assert.is_true(verify_event_chain(g.events, g.tip_hash).valid)
    }

    test "GameVoided ends the game with VOID" {
        let g = v2_game_at("g-void", 2, 1);
        record_game_voided(g, "no_answer");
        let v = events_of(g, "GameVoided");
        assert.equal(v.length(), 1);
        assert.equal(v[0].visibility, EventVisibility.Public);
        assert.equal(v[0].data, { "reason_class": "no_answer" });
        assert.equal(g.phase, PhaseKind.Terminal);
        assert.equal(g.outcome?.winner_faction, "VOID");
        assert.equal(g.outcome?.winning_seats, []);
        assert.is_true(verify_event_chain(g.events, g.tip_hash).valid)
    }

    test "theater timeline has challenge and reply beats" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = v2_game_at("g-theater", 2, 1);
        apply_day_discussion_round(g, spec, [challenge("P01", "P02")]);
        advance_phase(g, PhaseKind.DayReply, 2, next_round = 1);
        apply_day_reply(g, spec, [speak("P02", "I was home all night.")]);
        let kinds = build_theater_timeline(g, []).beats.map((b) -> { b.kind });
        assert.is_true(kinds.includes("challenge"));
        assert.is_true(kinds.includes("reply"))
    }

    test "classic7_v2 night resolution emits NightActionSubmitted and projects night_action + intel beats" {
        let spec = get_ruleset(CLASSIC7_V2_ID);
        let g = create_game("g-night-beats", CLASSIC7_V2_ID, "seed-night-beats");
        let doc = g.seats.find((s) -> { s.role == Role.Doctor }) ?? g.seats[0];
        let sheriff = g.seats.find((s) -> { s.role == Role.Sheriff }) ?? g.seats[1];
        let mafia = g.seats.find((s) -> { s.faction == Faction.Mafia }) ?? g.seats[2];
        advance_phase(g, PhaseKind.NightActions, 0);
        let subs: map<string, TurnSubmission> = {};
        subs.set(
            doc.seat_id,
            blank_sub(
                doc.seat_id,
                action = ActionKind.Protect,
                target = sheriff.seat_id,
            ),
        );
        subs.set(
            sheriff.seat_id,
            blank_sub(
                sheriff.seat_id,
                action = ActionKind.Investigate,
                target = mafia.seat_id,
            ),
        );
        subs.set(
            mafia.seat_id,
            blank_sub(
                mafia.seat_id,
                action = ActionKind.MafiaKill,
                target = sheriff.seat_id,
            ),
        );
        commit_night_resolution(g, spec, subs, SeededRng.new("seed-night-beats:n0"));
        assert.is_true(verify_event_chain(g.events, g.tip_hash).valid);
        let tl = build_theater_timeline(g, []);
        let na = tl.beats.filter((b) -> { b.kind == "night_action" });
        let intel = tl.beats.filter((b) -> { b.kind == "intel" });
        assert.equal(na.length(), 3);
        assert.is_true(na.some((b) -> {
            b.actor_seat == doc.seat_id
                && b.target_seat == sheriff.seat_id
                && b.meta.get("action") == "Protect"
                && b.duration_ms > 0
        }));
        assert.is_true(intel.some((b) -> {
            b.actor_seat == sheriff.seat_id
                && b.meta.get("kind") == "SHERIFF_RESULT"
                && b.duration_ms > 0
        }))
    }

    test "classic7_v2 fuzz games valid chains (shard 1/5: 0..99)" {
        assert.equal(V2_FUZZ_GAMES, 500);
        assert_v2_fuzz_shard(0, 100)
    }

    test "classic7_v2 fuzz games valid chains (shard 2/5: 100..199)" {
        assert_v2_fuzz_shard(100, 200)
    }

    test "classic7_v2 fuzz games valid chains (shard 3/5: 200..299)" {
        assert_v2_fuzz_shard(200, 300)
    }

    test "classic7_v2 fuzz games valid chains (shard 4/5: 300..399)" {
        assert_v2_fuzz_shard(300, 400)
    }

    test "classic7_v2 fuzz games valid chains (shard 5/5: 400..499)" {
        assert_v2_fuzz_shard(400, 500)
    }
}

function assert_v2_fuzz_shard(start: int, end_exclusive: int) -> void
    throws UnknownRulesetError | baml.errors.InvalidArgument
{
    let i = start;
    let challenges = 0;
    let replies = 0;
    let cuts = 0;
    while (i < end_exclusive) {
        let g = run_scripted_fuzz_game(`fuzz-v2-${i}`, CLASSIC7_V2_ID, `v2-seed-${i}`);
        assert.not_null(g.outcome);
        assert.equal(g.phase, PhaseKind.Terminal);
        assert.is_true(verify_event_chain(g.events, g.tip_hash).valid);
        challenges += events_of(g, "ChallengeIssued").length();
        replies += events_of(g, "ReplySubmitted").length();
        cuts += events_of(g, "PublicMessageSubmitted")
            .filter((e) -> { e.data.get("cut") == "true" })
            .length();
        i += 1;
    }
    assert.is_true(challenges > 0);
    assert.is_true(replies > 0);
    assert.is_true(cuts > 0)
}

// Plays day 1 and the start of day 2 of a v2 game with a known script, for the memory tests.
function v2_two_day_game() -> GameState throws UnknownRulesetError | baml.errors.InvalidArgument {
    let spec = get_ruleset(CLASSIC7_V2_ID);
    let g = create_game("g-mem", CLASSIC7_V2_ID, "seed-mem");
    advance_phase(g, PhaseKind.DayDiscussion, 1, next_round = 1);
    apply_day_discussion_round(g, spec, [speak("P01", "Day one opening words.")]);
    advance_phase(g, PhaseKind.DayDiscussion, 1, next_round = 2);
    apply_day_discussion_round(g, spec, [challenge("P01", "P02")]);
    advance_phase(g, PhaseKind.DayReply, 1, next_round = 2);
    apply_day_reply(g, spec, [speak("P02", "I am clean.")]);
    advance_phase(g, PhaseKind.DayNomination, 1);
    apply_day_nomination(g, spec, [
        blank_sub("P01", action = ActionKind.Nominate, target = "P03"),
        blank_sub("P04", action = ActionKind.Nominate, target = "P03"),
        blank_sub("P05", action = ActionKind.Abstain),
    ]);
    advance_phase(g, PhaseKind.DayTrialVote, 1);
    apply_day_trial_vote(g, spec, [
        blank_sub("P01", action = ActionKind.Guilty),
        blank_sub("P04", action = ActionKind.Guilty),
        blank_sub("P05", action = ActionKind.Innocent),
    ]);
    // Private and Mafia events that must never reach the digest.
    record_call_failed(
        g,
        "P06",
        PhaseKind.DayTrialVote,
        "time_limit",
        2,
        ActionKind.Abstain,
    );
    record_rationale(g, "P01", "SECRET diary line");
    advance_phase(g, PhaseKind.DayDiscussion, 2, next_round = 1);
    apply_day_discussion_round(g, spec, [speak("P04", "Day two words.")]);
    g
}

testset "ProtocolV2Memory" {
    test "v2 observation: today only + digests" {
        let g = v2_two_day_game();
        let obs = build_observation(g, "P05");
        assert.is_true(obs.public_log.length() > 0);
        assert.is_true(obs.public_log.every((e) -> { e.day == 2 }));
        assert.equal(obs.day_digests.length(), 1);

        let d1 = day_digest(g, 1);
        assert.equal(obs.day_digests[0], d1);
        let n1 = g.seats[0].display_name;
        let n2 = g.seats[1].display_name;
        let n3 = g.seats[2].display_name;
        let n4 = g.seats[3].display_name;
        let n5 = g.seats[4].display_name;
        assert.contains(d1, "Day 1");
        assert.contains(d1, `${n1} challenged ${n2}`);
        assert.contains(d1, `${n1} nominated ${n3}`);
        assert.contains(d1, `${n4} nominated ${n3}`);
        assert.contains(d1, `${n1} GUILTY`);
        assert.contains(d1, `${n5} INNOCENT`);
        assert.contains(d1, `${n3} died`);
        assert.is_true(
            !d1.includes("P01") && !d1.includes("P02") && !d1.includes("P03"),
        );
        let p03_role = g.seats[2].role.to_string();
        assert.contains(d1, p03_role);
        // Only Public events: no private failure, diary or chat text.
        assert.is_true(!d1.includes("time_limit"));
        assert.is_true(!d1.includes("SECRET"));
        assert.is_true(!d1.includes("opening words"));
        assert.is_true(assert_payload_identity_safe(baml.json.stringify(obs)))
    }

    test "day_digest is pure and deterministic" {
        let a = v2_two_day_game();
        let b = v2_two_day_game();
        assert.equal(day_digest(a, 1), day_digest(b, 1));
        let tip = a.tip_hash;
        day_digest(a, 1);
        assert.equal(a.tip_hash, tip);
        assert.equal(day_digest(a, 4), "Day 4: nothing recorded.")
    }

    test "v1 keeps 72 window" {
        let spec = get_ruleset(CLASSIC7_ID);
        let g = create_game("g-v1-window", CLASSIC7_ID, "seed-window");
        let day = 1;
        while (day <= 5) {
            advance_phase(g, PhaseKind.DayDiscussion, day, next_round = 1);
            apply_day_discussion_round(
                g,
                spec,
                g.seats.map((s) -> { speak(s.seat_id, `day ${day} from ${s.seat_id}`) }),
            );
            apply_day_discussion_round(
                g,
                spec,
                g.seats.map((s) -> {
                    speak(s.seat_id, `again ${day} from ${s.seat_id}`)
                }),
            );
            day += 1;
        }
        let public_count = g.events
            .filter((e) -> { e.visibility == EventVisibility.Public })
            .length();
        assert.is_true(public_count > 72);
        let obs = build_observation(g, "P01");
        assert.equal(obs.public_log.length(), 72);
        assert.equal(obs.day_digests, []);
        // The window spans earlier days: v1 is not cut to today.
        assert.is_true(obs.public_log.some((e) -> { e.day < 5 }))
    }
}
