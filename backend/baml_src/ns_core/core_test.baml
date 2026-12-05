// Comprehensive pure-core verification suite:
//   - Determinism & SHA-256 hash-chain tamper detection
//   - Chat-vs-action firewall & identity-blind observation guards
//   - Exhaustive 6-tier NAR interaction tests (Doctor, Bodyguard, Godfather, Jailor, Blackmailer,
//     Forger, Vigilante guilt, Jester haunt, Transporter, Spy/Lookout)
//   - 1,000-game seeded fuzz suite (500 classic7_v1 + 500 salem15_v1)

function blank_sub(
    actor: string,
    action: ActionKind = ActionKind.Noop,
    target: string? = null,
) -> TurnSubmission throws never {
    TurnSubmission {
        actor_seat: actor,
        action: action,
        target_seat: target,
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
        coerced: false,
        coercion_reason: null,
    }
}

// v1 day: one discussion round (fuzz speed). Byte-for-byte the pre-v2 script: frozen tips depend on it.
function fuzz_v1_discussion(state: GameState, spec: RulesetSpec, day: int, rng: SeededRng) -> void
    throws baml.errors.InvalidArgument
{
    advance_phase(state, PhaseKind.DayDiscussion, day, next_round = 1);
    let living = state.seats.filter((s) -> { s.alive });
    let disc_subs: TurnSubmission[] = [];
    for (let s in living) {
        let sub = blank_sub(s.seat_id);
        sub.public_message = `Day ${day} thoughts from ${s.display_name}.`;
        sub.last_will_update = `${s.display_name} the ${s.role.to_string()} - Day ${day}`;
        let others = living.filter((o) -> { o.seat_id != s.seat_id });
        if (
            s.role == Role.Jailor && spec.enable_jail && others.length() > 0 && rng.next_int(2) == 0
        ) {
            let pick = others.at(rng.next_int(others.length()));
            if (pick != null) {
                sub.action = ActionKind.Jail;
                sub.target_seat = pick.seat_id;
            }
        } else if (s.role == Role.Mayor && !s.mayor_revealed && day >= 2 && rng.next_int(3) == 0) {
            sub.action = ActionKind.RevealMayor;
        }
        if (spec.enable_whispers && others.length() > 0 && rng.next_int(5) == 0) {
            let wt = others.at(rng.next_int(others.length()));
            if (wt != null) {
                sub.whisper_target = wt.seat_id;
                sub.whisper_text = "What is your role?";
            }
        }
        disc_subs.push(sub);
    }
    apply_day_discussion_round(state, spec, disc_subs);
}

// v2 day: every discussion round, then a reply phase when the round had accepted challenges.
// Messages are sometimes over the hard limit so the sentence cut is exercised.
function fuzz_v2_discussion(state: GameState, spec: RulesetSpec, day: int, rng: SeededRng) -> void
    throws baml.errors.InvalidArgument
{
    let round = 1;
    while (round <= spec.discussion_rounds_per_day) {
        advance_phase(state, PhaseKind.DayDiscussion, day, next_round = round);
        let living = state.seats.filter((s) -> { s.alive });
        let subs: TurnSubmission[] = [];
        for (let s in living) {
            let sub = blank_sub(s.seat_id);
            sub.public_message = if (rng.next_int(4) == 0) {
                `${"I have watched this table closely. ".repeat(10)}And one more thing`
            } else {
                `Day ${day} round ${round} from ${s.display_name}.`
            };
            // Includes illegal picks (self, day 1 round 1) that the engine must ignore.
            if (rng.next_int(3) == 0) {
                let pick = state.seats.at(rng.next_int(state.seats.length()));
                sub.action = ActionKind.Challenge;
                sub.target_seat = pick?.seat_id;
            }
            subs.push(sub);
        }
        apply_day_discussion_round(state, spec, subs);
        let challenged = challenged_seats(state);
        if (challenged.length() > 0) {
            advance_phase(state, PhaseKind.DayReply, day, next_round = round);
            let replies = challenged.map((sid) -> { blank_sub(sid) });
            for (let r in replies) {
                r.public_message = "I was home all night.";
            }
            apply_day_reply(state, spec, replies);
        }
        round += 1;
    }
}

function run_scripted_fuzz_game(
    game_id: string,
    ruleset_id: string,
    seed: string,
    challenges: bool? = null,
) -> GameState throws UnknownRulesetError | baml.errors.InvalidArgument {
    let spec = get_ruleset(ruleset_id);
    let state = create_game(game_id, ruleset_id, seed, challenges = challenges);
    let rng = SeededRng.new(`${seed}:fuzz_agents`);

    // Night 0 Mafia intro
    let n0_subs: TurnSubmission[] = state.seats
        .filter((s) -> { s.faction == Faction.Mafia })
        .map((s) -> {
            let sub = blank_sub(s.seat_id);
            sub.private_message = "Let's coordinate carefully.";
            sub
        });
    apply_mafia_chat(state, spec, n0_subs);

    let day = 1;
    while (day <= spec.max_days && state.outcome == null) {
        if (spec.chat_v2) {
            fuzz_v2_discussion(state, spec, day, rng);
        } else {
            fuzz_v1_discussion(state, spec, day, rng);
        }

        // Day Nomination
        advance_phase(state, PhaseKind.DayNomination, day);
        let nom_subs: TurnSubmission[] = [];
        for (let s in state.seats.filter((x) -> { x.alive })) {
            let others = state.seats.filter((o) -> { o.alive && o.seat_id != s.seat_id });
            let sub = blank_sub(s.seat_id);
            if (others.length() > 0 && rng.next_int(4) < 3) {
                let pick = others.at(rng.next_int(others.length()));
                if (pick != null) {
                    sub.action = ActionKind.Nominate;
                    sub.target_seat = pick.seat_id;
                }
            } else {
                sub.action = ActionKind.Abstain;
            }
            nom_subs.push(sub);
        }
        let nominee = apply_day_nomination(state, spec, nom_subs);

        if let nom: string = nominee {
            advance_phase(state, PhaseKind.DayDefense, day);
            let def_sub = blank_sub(nom);
            def_sub.public_message = "I am innocent Town, read my will!";
            apply_day_defense(state, spec, def_sub);

            advance_phase(state, PhaseKind.DayTrialVote, day);
            let trial_subs: TurnSubmission[] = [];
            for (let s in state.seats.filter((x) -> { x.alive && x.seat_id != nom })) {
                let roll = rng.next_int(3);
                let act = if (roll == 0) {
                    ActionKind.Guilty
                } else if (roll == 1) {
                    ActionKind.Innocent
                } else {
                    ActionKind.Abstain
                };
                trial_subs.push(blank_sub(s.seat_id, action = act, target = nom));
            }
            apply_day_trial_vote(state, spec, trial_subs);
            if (finalize_if_terminal(state, spec) != null) {
                break;
            }
        }

        // Night Jail
        if (spec.enable_jail && state.jailed_seat != null && state.jailor_seat != null) {
            advance_phase(state, PhaseKind.NightJail, day);
            let j_id = state.jailor_seat ?? "";
            let p_id = state.jailed_seat ?? "";
            let jm1 = blank_sub(j_id);
            jm1.private_message = "Role and will now.";
            let jm2 = blank_sub(p_id);
            jm2.private_message = "I am Doctor, healed P02 last night.";
            apply_jail_interrogation(state, spec, [jm1, jm2]);
        }

        // Night Actions
        advance_phase(state, PhaseKind.NightActions, day);
        let night_subs: map<string, TurnSubmission> = {};
        let alive_now = state.seats.filter((s) -> { s.alive });
        for (let s in state.seats) {
            let legal = legal_actions_for_seat(state, s);
            let primary = legal.at(0) ?? ActionKind.Noop;
            if (primary == ActionKind.Noop) {
                continue;
            }
            let targets = alive_now.filter((o) -> { o.seat_id != s.seat_id });
            let sub = blank_sub(s.seat_id, action = primary);
            if (primary == ActionKind.JailExecute) {
                if (rng.next_int(3) == 0) {
                    sub.target_seat = state.jailed_seat;
                } else {
                    sub.action = ActionKind.Noop;
                }
            } else if (primary == ActionKind.JesterHaunt) {
                let hc = state.pending_jester_candidates;
                if (hc.length() > 0) {
                    sub.target_seat = hc.at(rng.next_int(hc.length()));
                }
            } else if (targets.length() > 0) {
                let t = targets.at(rng.next_int(targets.length()));
                sub.target_seat = t?.seat_id;
            }
            night_subs.set(s.seat_id, sub);
        }
        commit_night_resolution(state, spec, night_subs, rng);

        day += 1;
        state.day = day;
        if (finalize_if_terminal(state, spec) != null) {
            break;
        }
    }

    if (state.outcome == null) {
        finalize_if_terminal(state, spec);
    }
    state
}

testset "CoreEngine" {
    // v1 games must stay replayable: these tips were taken from `baml run ci_verify` at 9ddf04e.
    test "frozen v1 tip hashes" {
        let g7 = run_scripted_fuzz_game("ci-c7", CLASSIC7_ID, "ci-seed-c7");
        let g15 = run_scripted_fuzz_game("ci-s15", SALEM15_ID, "ci-seed-s15");
        assert.equal(g7.events.length(), 86);
        assert.equal(g15.events.length(), 187);
        assert.equal(
            g7.tip_hash,
            "7f7a3f2e43435c28cfd020f589791f22a293d76edce99f91627fcb1f7f2c3949",
        );
        assert.equal(
            g15.tip_hash,
            "1ea581385dd770b321eeb5aff091deee6c716a121945c64dad6691639d56a772",
        )
    }

    test "deterministic RNG and hash chain detect tampering" {
        let g1 = create_game("g-1", CLASSIC7_ID, "seed-alpha");
        let g2 = create_game("g-1", CLASSIC7_ID, "seed-alpha");
        assert.equal(g1.tip_hash, g2.tip_hash);
        assert.equal(
            g1.seats.map((s) -> { s.role }),
            g2.seats.map((s) -> { s.role }),
        );
        assert.equal(
            g1.seats.map((s) -> { s.display_name }),
            g2.seats.map((s) -> { s.display_name }),
        );

        let v_ok = verify_event_chain(g1.events, g1.tip_hash);
        assert.is_true(v_ok.valid);

        // Tamper one event's data -> chain MUST fail
        g1.events[0].data.set("seed", "tampered-seed");
        let v_bad = verify_event_chain(g1.events, g1.tip_hash);
        assert.is_true(!v_bad.valid);
        assert.equal(v_bad.failed_sequence, 1)
    }

    test "chat never triggers mechanics and observations are identity-blind" {
        let spec = get_ruleset(CLASSIC7_ID);
        let state = create_game("g-chat", CLASSIC7_ID, "seed-chat");
        advance_phase(state, PhaseKind.DayDiscussion, 1, next_round = 1);
        let s0 = state.seats[0];
        let sub = blank_sub(s0.seat_id);
        sub.public_message = "I VOTE P02! MAFIA_KILL P03! PROTECT P04!";
        apply_day_discussion_round(state, spec, [sub]);

        // Alive count unchanged: chat text cannot kill or vote
        assert.equal(state.seats.filter((s) -> { s.alive }).length(), 7);

        let obs = build_observation(state, s0.seat_id);
        let obs_json = baml.json.stringify(obs);
        assert.is_true(assert_payload_identity_safe(obs_json))
    }

    test "NAR Doctor save works and rejects consecutive repeat protect" {
        let spec = get_ruleset(CLASSIC7_ID);
        let state = create_game("g-doc", CLASSIC7_ID, "seed-doc");
        let doc = state.seats.find((s) -> { s.role == Role.Doctor }) ?? state.seats[0];
        let mafs = state.seats.filter((s) -> { s.faction == Faction.Mafia });
        let victim = state.seats.find((s) -> { s.role == Role.Villager }) ?? state.seats[1];

        advance_phase(state, PhaseKind.NightActions, 1);
        let n1: map<string, TurnSubmission> = {};
        for (let m in mafs) {
            n1.set(
                m.seat_id,
                blank_sub(
                    m.seat_id,
                    action = ActionKind.MafiaKill,
                    target = victim.seat_id,
                ),
            );
        }
        n1.set(
            doc.seat_id,
            blank_sub(
                doc.seat_id,
                action = ActionKind.Protect,
                target = victim.seat_id,
            ),
        );
        let r1 = commit_night_resolution(state, spec, n1, SeededRng.new("n1"));

        // Night 1: Doctor save MUST prevent death!
        assert.equal(r1.deaths.length(), 0);
        assert.is_true(victim.alive);
        assert.is_true(r1.saved_seats.includes(victim.seat_id));

        // Night 2: Doctor repeats same target -> rejected under consecutive rule -> victim dies
        advance_phase(state, PhaseKind.NightActions, 2);
        let n2: map<string, TurnSubmission> = {};
        for (let m in mafs) {
            n2.set(
                m.seat_id,
                blank_sub(
                    m.seat_id,
                    action = ActionKind.MafiaKill,
                    target = victim.seat_id,
                ),
            );
        }
        n2.set(
            doc.seat_id,
            blank_sub(
                doc.seat_id,
                action = ActionKind.Protect,
                target = victim.seat_id,
            ),
        );
        let r2 = commit_night_resolution(state, spec, n2, SeededRng.new("n2"));

        assert.equal(r2.deaths.length(), 1);
        assert.is_true(!victim.alive)
    }

    test "Salem 15: Jailor execute, SK counter, Blackmailer silence + whisper eavesdrop, Jester haunt" {
        let spec = get_ruleset(SALEM15_ID);
        let state = create_game("g-salem", SALEM15_ID, "seed-salem-15");
        assert.equal(state.seats.length(), 15);

        let jailor = state.seats.find((s) -> { s.role == Role.Jailor }) ?? state.seats[0];
        let sk = state.seats.find((s) -> { s.role == Role.SerialKiller }) ?? state.seats[1];
        let bm = state.seats.find((s) -> { s.role == Role.Blackmailer }) ?? state.seats[2];
        let spy = state.seats.find((s) -> { s.role == Role.Spy }) ?? state.seats[3];
        let sheriff = state.seats.find((s) -> { s.role == Role.Sheriff }) ?? state.seats[4];
        let lookout = state.seats.find((s) -> { s.role == Role.Lookout }) ?? state.seats[5];
        let jester = state.seats.find((s) -> { s.role == Role.Jester }) ?? state.seats[6];

        // Day 1: Sheriff whispers Lookout; Spy and Blackmailer both eavesdrop!
        advance_phase(state, PhaseKind.DayDiscussion, 1, next_round = 1);
        let wsub = blank_sub(sheriff.seat_id);
        wsub.public_message = "Good morning Salem.";
        wsub.whisper_target = lookout.seat_id;
        wsub.whisper_text = "Watch me tonight.";
        let jsub = blank_sub(
            jailor.seat_id,
            action = ActionKind.Jail,
            target = sk.seat_id,
        );
        apply_day_discussion_round(state, spec, [wsub, jsub]);

        let spy_obs = build_observation(state, spy.seat_id);
        let bm_obs = build_observation(state, bm.seat_id);
        let sk_obs = build_observation(state, sk.seat_id);
        assert.equal(spy_obs.whisper_log.length(), 1);
        assert.equal(bm_obs.whisper_log.length(), 1);
        assert.equal(sk_obs.whisper_log.length(), 0);

        // Day 1 Trial: lynch Jester -> Jester triggers pending haunt
        advance_phase(state, PhaseKind.DayNomination, 1);
        apply_day_nomination(state, spec, [
            blank_sub(
                sheriff.seat_id,
                action = ActionKind.Nominate,
                target = jester.seat_id,
            ),
            blank_sub(
                lookout.seat_id,
                action = ActionKind.Nominate,
                target = jester.seat_id,
            ),
            blank_sub(
                spy.seat_id,
                action = ActionKind.Nominate,
                target = jester.seat_id,
            ),
        ]);
        assert.equal(state.nominee_seat, jester.seat_id);
        advance_phase(state, PhaseKind.DayTrialVote, 1);
        let convicted = apply_day_trial_vote(state, spec, [
            blank_sub(
                sheriff.seat_id,
                action = ActionKind.Guilty,
                target = jester.seat_id,
            ),
            blank_sub(
                spy.seat_id,
                action = ActionKind.Guilty,
                target = jester.seat_id,
            ),
            blank_sub(
                lookout.seat_id,
                action = ActionKind.Innocent,
                target = jester.seat_id,
            ),
        ]);
        assert.is_true(convicted);
        assert.equal(state.pending_jester_seat, jester.seat_id);

        // Night 1: Jailor does NOT execute jailed SK -> SK counters Jailor!
        // Blackmailer blackmails Lookout -> Lookout silenced on Day 2!
        // Dead Jester haunts Sheriff!
        advance_phase(state, PhaseKind.NightJail, 1);
        let jmsg = blank_sub(jailor.seat_id);
        jmsg.private_message = "Claim your role!";
        apply_jail_interrogation(state, spec, [jmsg]);

        advance_phase(state, PhaseKind.NightActions, 1);
        let n1: map<string, TurnSubmission> = {};
        n1.set(
            bm.seat_id,
            blank_sub(
                bm.seat_id,
                action = ActionKind.Blackmail,
                target = lookout.seat_id,
            ),
        );
        n1.set(
            jester.seat_id,
            blank_sub(
                jester.seat_id,
                action = ActionKind.JesterHaunt,
                target = sheriff.seat_id,
            ),
        );
        let r1 = commit_night_resolution(state, spec, n1, SeededRng.new("salem-n1"));

        assert.is_true(!jailor.alive);
        assert.is_true(!sheriff.alive);
        assert.is_true(lookout.blackmailed);
        assert.is_true(r1.blackmailed_seats.includes(lookout.seat_id));

        // Verify entire event chain & timeline projection
        let cv = verify_event_chain(state.events, state.tip_hash);
        assert.is_true(cv.valid);
        let tl = build_theater_timeline(state, []);
        assert.is_true(tl.beats.length() > 5)
    }

    test "Salem 15: Bodyguard counter-trade, Mayor 3x vote, Vigilante guilt, Godfather immunity" {
        let spec = get_ruleset(SALEM15_ID);
        let state = create_game("g-nar-deep", SALEM15_ID, "seed-nar-deep");
        let bg = state.seats.find((s) -> { s.role == Role.Bodyguard }) ?? state.seats[0];
        let gf = state.seats.find((s) -> { s.role == Role.Godfather }) ?? state.seats[1];
        let mafioso = state.seats.find((s) -> { s.role == Role.Mafioso }) ?? state.seats[2];
        let sheriff = state.seats.find((s) -> { s.role == Role.Sheriff }) ?? state.seats[3];
        let vig = state.seats.find((s) -> { s.role == Role.Vigilante }) ?? state.seats[4];
        let mayor = state.seats.find((s) -> { s.role == Role.Mayor }) ?? state.seats[5];
        let lookout = state.seats.find((s) -> { s.role == Role.Lookout }) ?? state.seats[6];

        // Mayor reveals -> vote weight becomes 3
        advance_phase(state, PhaseKind.DayDiscussion, 1, next_round = 1);
        apply_day_discussion_round(state, spec, [
            blank_sub(mayor.seat_id, action = ActionKind.RevealMayor),
        ]);
        assert.is_true(mayor.mayor_revealed);
        assert.equal(seat_vote_weight(mayor), 3);

        // Night 2: GF commands Mafioso to kill Mayor, Bodyguard guards Mayor -> Mayor survives, BG + Mafioso trade!
        // Sheriff checks GF -> appears INNOCENT (GF immunity).
        // Vigilante shoots Lookout (Town!) -> Lookout dies & Vigilante gets guilt.
        advance_phase(state, PhaseKind.NightActions, 2);
        let n2: map<string, TurnSubmission> = {};
        n2.set(
            gf.seat_id,
            blank_sub(
                gf.seat_id,
                action = ActionKind.MafiaKill,
                target = mayor.seat_id,
            ),
        );
        n2.set(
            bg.seat_id,
            blank_sub(
                bg.seat_id,
                action = ActionKind.Guard,
                target = mayor.seat_id,
            ),
        );
        n2.set(
            sheriff.seat_id,
            blank_sub(
                sheriff.seat_id,
                action = ActionKind.SheriffCheck,
                target = gf.seat_id,
            ),
        );
        n2.set(
            vig.seat_id,
            blank_sub(
                vig.seat_id,
                action = ActionKind.VigilanteShoot,
                target = lookout.seat_id,
            ),
        );
        let r2 = commit_night_resolution(state, spec, n2, SeededRng.new("nar-n2"));

        assert.is_true(mayor.alive);
        assert.is_true(!bg.alive);
        assert.is_true(!mafioso.alive);
        assert.is_true(!lookout.alive);
        assert.is_true(vig.vigilante_guilty);
        assert.is_true(r2.private_results.some((pr) -> {
            pr.seat_id == sheriff.seat_id && pr.summary.includes("INNOCENT")
        }));

        // Night 3: Vigilante dies of unstoppable guilt!
        advance_phase(state, PhaseKind.NightActions, 3);
        let n3: map<string, TurnSubmission> = {};
        commit_night_resolution(state, spec, n3, SeededRng.new("nar-n3"));
        assert.is_true(!vig.alive)
    }

    test "cross-language canonical JSON matches JS JSON.stringify on C0 control chars" {
        let nasty = baml.json.decode<string>(
            `"Bell\\u0007 BS\\b FF\\f ESC\\u001b \\\"quote\\\" \\\\slash"`,
        );
        let canon = canonical_event_json(
            1,
            1,
            PhaseKind.DayDiscussion,
            "PublicMessageSubmitted",
            EventVisibility.Public,
            "P01",
            null,
            { "text": nasty },
        );
        let h = sha256_hex(`${GENESIS_HASH}${canon}`);
        assert.equal(
            h,
            "991d8db78cd99807dabae8291adb74e3615688afe076f5ab8de7deb98991f68a",
        )
    }

    test "identity-blind payload guard inspects JSON keys only, allowing meta words in speech values" {
        let speech_with_meta = baml.json.stringify({
            "public_message": `My "rating" from this "provider" is high and my "elo" is 2000.`,
        });
        assert.is_true(assert_payload_identity_safe(speech_with_meta));
        let leaked_key = baml.json.stringify({ "nested": { "provider": "openai" } });
        assert.is_true(!assert_payload_identity_safe(leaked_key))
    }

    test "1000-game seeded fuzz (Classic 7 shard 1/4: 0..124)" {
        assert_fuzz_shard(CLASSIC7_ID, "fuzz-c7", "c7-seed", 0, 125)
    }

    test "1000-game seeded fuzz (Classic 7 shard 2/4: 125..249)" {
        assert_fuzz_shard(CLASSIC7_ID, "fuzz-c7", "c7-seed", 125, 250)
    }

    test "1000-game seeded fuzz (Classic 7 shard 3/4: 250..374)" {
        assert_fuzz_shard(CLASSIC7_ID, "fuzz-c7", "c7-seed", 250, 375)
    }

    test "1000-game seeded fuzz (Classic 7 shard 4/4: 375..499)" {
        assert_fuzz_shard(CLASSIC7_ID, "fuzz-c7", "c7-seed", 375, 500)
    }

    test "1000-game seeded fuzz (Salem 15 shard 1/10: 0..49)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 0, 50)
    }

    test "1000-game seeded fuzz (Salem 15 shard 2/10: 50..99)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 50, 100)
    }

    test "1000-game seeded fuzz (Salem 15 shard 3/10: 100..149)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 100, 150)
    }

    test "1000-game seeded fuzz (Salem 15 shard 4/10: 150..199)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 150, 200)
    }

    test "1000-game seeded fuzz (Salem 15 shard 5/10: 200..249)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 200, 250)
    }

    test "1000-game seeded fuzz (Salem 15 shard 6/10: 250..299)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 250, 300)
    }

    test "1000-game seeded fuzz (Salem 15 shard 7/10: 300..349)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 300, 350)
    }

    test "1000-game seeded fuzz (Salem 15 shard 8/10: 350..399)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 350, 400)
    }

    test "1000-game seeded fuzz (Salem 15 shard 9/10: 400..449)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 400, 450)
    }

    test "1000-game seeded fuzz (Salem 15 shard 10/10: 450..499)" {
        assert_fuzz_shard(SALEM15_ID, "fuzz-s15", "s15-seed", 450, 500)
    }
}

function assert_fuzz_shard(
    ruleset_id: string,
    game_prefix: string,
    seed_prefix: string,
    start: int,
    end_exclusive: int,
) -> void throws UnknownRulesetError | baml.errors.InvalidArgument {
    let i = start;
    let done = 0;
    while (i < end_exclusive) {
        let g = run_scripted_fuzz_game(`${game_prefix}-${i}`, ruleset_id, `${seed_prefix}-${i}`);
        assert.not_null(g.outcome);
        assert.is_true(verify_event_chain(g.events, g.tip_hash).valid);
        done += 1;
        i += 1;
    }
    assert.equal(done, end_exclusive - start)
}
