// Unified 6-Tier Deterministic Night Action Resolution (NAR) Matrix:
//   Tier 0: Jail (isolation, external immunity, execution, SK counter-attack)
//   Tier 1: Roleblocks (Escort / Consort; SK/Jailor/Transporter immunity + SK retaliation)
//   Tier 2: Redirects (Transporter target swaps)
//   Tier 3: Protects, Guards & Kills (Doctor, Bodyguard, Mafia, Vigilante, SK, Jester Haunt, Arsonist)
//   Tier 4: Investigations & Visit Reads (Detective/Sheriff, Investigator, Lookout, Spy, Consigliere)
//   Tier 5: Death Flips, Last Wills, Blackmail Silencing, Forgery/Cleaning, Vigilante Guilt, Promotions

class NightAttack {
    attacker_seat: string,
    target_seat: string,
    tier: AttackTier,
    cause: DeathCause,
    astral: bool,
    death_note: string?,
}

class NightVisit {
    visitor_seat: string,
    target_seat: string,
    is_mafia: bool,
}

class NightDeath {
    seat_id: string,
    causes: DeathCause[],
    revealed_role: Role?,
    revealed_faction: Faction?,
    revealed_will: string?,
    cleaned: bool,
    death_note: string?,
}

class NightResolution {
    deaths: NightDeath[],
    saved_seats: string[],
    blackmailed_seats: string[],
    roleblocked_seats: string[],
    private_results: PrivateResult[],
    visits: NightVisit[],
    mafia_target: string?,
}

function attack_breaks_defense(attack: AttackTier, defense: DefenseTier) -> bool throws never {
    let atk = match (attack) {
        AttackTier.None => 0,
        AttackTier.Basic => 1,
        AttackTier.Powerful => 2,
        AttackTier.Unstoppable => 3,
    };
    let def = match (defense) {
        DefenseTier.None => 0,
        DefenseTier.Basic => 1,
        DefenseTier.Powerful => 2,
        DefenseTier.Invincible => 3,
    };
    atk > def
}

function max_defense(a: DefenseTier, b: DefenseTier) -> DefenseTier throws never {
    let rank_a = match (a) {
        DefenseTier.None => 0,
        DefenseTier.Basic => 1,
        DefenseTier.Powerful => 2,
        DefenseTier.Invincible => 3,
    };
    let rank_b = match (b) {
        DefenseTier.None => 0,
        DefenseTier.Basic => 1,
        DefenseTier.Powerful => 2,
        DefenseTier.Invincible => 3,
    };
    if (rank_a >= rank_b) {
        a
    } else {
        b
    }
}

function find_seat(seats: Seat[], seat_id: string) -> Seat? throws never {
    seats.find((s) -> { s.seat_id == seat_id })
}

function apply_redirect(target: string, swaps: map<string, string>) -> string throws never {
    swaps.get(target) ?? target
}

function resolve_mafia_consensus(
    state: GameState,
    submissions: map<string, TurnSubmission>,
    blocked: map<string, bool>,
) -> (string?, string?, string?) throws never {
    // Returns (chosen_target, executing_visitor_seat, death_note).
    let gf = state.seats.find((s) -> { s.alive && s.role == Role.Godfather && !s.jailed });
    let mafioso = state.seats.find((s) -> { s.alive && s.role == Role.Mafioso && !s.jailed });

    // Salem 15 hierarchy: Godfather commands Mafioso; if Mafioso dead/jailed/blocked, GF kills directly.
    if (gf != null || mafioso != null) {
        let gf_sub = if (gf != null) {
            submissions.get(gf.seat_id)
        } else {
            null
        };
        let maf_sub = if (mafioso != null) {
            submissions.get(mafioso.seat_id)
        } else {
            null
        };

        let gf_target = if (
            gf != null
                && gf_sub != null
                && gf_sub.action == ActionKind.MafiaKill
                && !(blocked.get(gf.seat_id) ?? false)
        ) {
            gf_sub.target_seat
        } else {
            null
        };
        let maf_target = if (
            mafioso != null
                && maf_sub != null
                && maf_sub.action == ActionKind.MafiaKill
                && !(blocked.get(mafioso.seat_id) ?? false)
        ) {
            maf_sub.target_seat
        } else {
            null
        };

        let chosen = gf_target ?? maf_target;
        if (chosen == null) {
            return (null, null, null);
        }
        let target_seat_obj = find_seat(state.seats, chosen);
        if (
            target_seat_obj == null
                || !target_seat_obj.alive
                || target_seat_obj.faction == Faction.Mafia
        ) {
            return (null, null, null);
        }

        // Determine who physically visits: unblocked Mafioso if alive & unjailed, else unblocked GF.
        if (mafioso != null && !(blocked.get(mafioso.seat_id) ?? false)) {
            let note = (maf_sub?.death_note) ?? (gf_sub?.death_note);
            return (chosen, mafioso.seat_id, note);
        }
        if (gf != null && !(blocked.get(gf.seat_id) ?? false)) {
            return (chosen, gf.seat_id, gf_sub?.death_note);
        }
        return (null, null, null);
    }

    // Classic 7 Mafia Goon plurality vote (ties produce no kill).
    let counts: map<string, int> = {};
    let voter_for_target: map<string, string> = {};
    let note_for_target: map<string, string> = {};
    for (let s in state.seats) {
        if (
            !s.alive || s.faction != Faction.Mafia || s.jailed || (blocked.get(s.seat_id) ?? false)
        ) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null || sub.action != ActionKind.MafiaKill) {
            continue;
        }
        let tgt = sub.target_seat;
        if (tgt == null) {
            continue;
        }
        let tgt_seat = find_seat(state.seats, tgt);
        if (tgt_seat == null || !tgt_seat.alive || tgt_seat.faction == Faction.Mafia) {
            continue;
        }
        counts.set(tgt, (counts.get(tgt) ?? 0) + 1);
        if (!voter_for_target.has(tgt)) {
            voter_for_target.set(tgt, s.seat_id);
        }
        let dn = sub.death_note;
        if (dn != null && dn.length() > 0 && !note_for_target.has(tgt)) {
            note_for_target.set(tgt, dn);
        }
    }

    let best_target: string? = null;
    let best_count = 0;
    let tied = false;
    for (let k in counts.keys().sort_by_key((x) -> { x })) {
        let c = counts.get(k) ?? 0;
        if (c > best_count) {
            best_count = c;
            best_target = k;
            tied = false;
        } else if (c == best_count && c > 0) {
            tied = true;
        }
    }
    if (tied || best_target == null) {
        return (null, null, null);
    }
    (
        best_target,
        voter_for_target.get(best_target),
        note_for_target.get(best_target),
    )
}

function resolve_night_actions(
    state: GameState,
    spec: RulesetSpec,
    submissions: map<string, TurnSubmission>,
    rng: SeededRng,
) -> NightResolution throws baml.errors.InvalidArgument {
    // Snapshot pre-submission state invariants (e.g. last_protected_target) before mutating anything!
    let prev_doctor_targets: map<string, string> = {};
    for (let s in state.seats) {
        let lp = s.last_protected_target;
        if (lp != null) {
            prev_doctor_targets.set(s.seat_id, lp);
        }
    }

    let blocked: map<string, bool> = {};
    let visits: NightVisit[] = [];
    let attacks: NightAttack[] = [];
    let private_results: PrivateResult[] = [];
    let defense_map: map<string, DefenseTier> = {};
    let healed_by_doctor: map<string, bool> = {};
    let bodyguards_on: map<string, string[]> = {};
    let swaps: map<string, string> = {};
    let saved_seats: string[] = [];
    let blackmailed_seats: string[] = [];
    let roleblocked_seats: string[] = [];

    for (let s in state.seats) {
        defense_map.set(s.seat_id, role_base_defense(s.role));
    }

    // === TIER 0: JAIL ===
    let jailed_id = state.jailed_seat;
    let jailor_id = state.jailor_seat;
    if (jailed_id != null && jailor_id != null) {
        let prisoner = find_seat(state.seats, jailed_id);
        let jailor = find_seat(state.seats, jailor_id);
        if (prisoner != null && prisoner.alive && jailor != null && jailor.alive) {
            blocked.set(jailed_id, true);
            defense_map.set(
                jailed_id,
                max_defense(
                    defense_map.get(jailed_id) ?? DefenseTier.None,
                    DefenseTier.Powerful,
                ),
            );
            let j_sub = submissions.get(jailor_id);
            let executing = j_sub != null
                && j_sub.action == ActionKind.JailExecute
                && jailor.executions_remaining > 0
                && state.day >= 2;
            if (executing) {
                jailor.executions_remaining -= 1;
                attacks.push(NightAttack {
                    attacker_seat: jailor_id,
                    target_seat: jailed_id,
                    tier: AttackTier.Unstoppable,
                    cause: DeathCause.JailorExecution,
                    astral: true,
                    death_note: j_sub?.death_note,
                });
                if (prisoner.faction == Faction.Town) {
                    jailor.executions_remaining = 0;
                    private_results.push(PrivateResult {
                        day: state.day,
                        phase: PhaseKind.NightActions,
                        seat_id: jailor_id,
                        kind: "JAILOR_REMORSE",
                        summary: `You executed a Town member (${prisoner.display_name}). You can no longer execute.`,
                        target_seat: jailed_id,
                    });
                }
            } else if (prisoner.role == Role.SerialKiller) {
                // Unexecuted Serial Killer retaliates against the Jailor!
                attacks.push(NightAttack {
                    attacker_seat: jailed_id,
                    target_seat: jailor_id,
                    tier: AttackTier.Basic,
                    cause: DeathCause.SerialKill,
                    astral: false,
                    death_note: null,
                });
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: jailor_id,
                    kind: "SK_COUNTER",
                    summary: "You were attacked by the Serial Killer you jailed!",
                    target_seat: jailed_id,
                });
            }
        }
    }

    // === TIER 1: ROLEBLOCKS (Escort / Consort) ===
    for (let s in state.seats) {
        if (!s.alive || s.jailed || !(s.role is Role.Escort | Role.Consort)) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null || sub.action != ActionKind.Roleblock) {
            continue;
        }
        let tgt_id = sub.target_seat;
        if (tgt_id == null || tgt_id == s.seat_id) {
            continue;
        }
        let tgt = find_seat(state.seats, tgt_id);
        if (tgt == null || !tgt.alive) {
            continue;
        }
        visits.push(NightVisit {
            visitor_seat: s.seat_id,
            target_seat: tgt_id,
            is_mafia: s.faction == Faction.Mafia,
        });
        if (tgt.jailed) {
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: s.seat_id,
                kind: "TARGET_JAILED",
                summary: `${tgt.display_name} was in jail tonight.`,
                target_seat: tgt_id,
            });
            continue;
        }
        if (tgt.role == Role.SerialKiller) {
            attacks.push(NightAttack {
                attacker_seat: tgt_id,
                target_seat: s.seat_id,
                tier: AttackTier.Basic,
                cause: DeathCause.SerialKill,
                astral: false,
                death_note: null,
            });
        }
        if (!is_roleblock_immune(tgt.role)) {
            blocked.set(tgt_id, true);
            roleblocked_seats.push(tgt_id);
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: tgt_id,
                kind: "ROLEBLOCKED",
                summary: "Someone occupied your night. You were roleblocked!",
                target_seat: null,
            });
        }
    }

    // === TIER 2: REDIRECTS (Transporter) ===
    for (let s in state.seats) {
        if (!s.alive || s.jailed || s.role != Role.Transporter) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null || sub.action != ActionKind.Transport) {
            continue;
        }
        let a = sub.target_seat;
        let b = sub.secondary_target;
        if (a != null && b != null && a != b) {
            let sa = find_seat(state.seats, a);
            let sb = find_seat(state.seats, b);
            if (sa != null && sb != null && sa.alive && sb.alive && !sa.jailed && !sb.jailed) {
                swaps.set(a, b);
                swaps.set(b, a);
                visits.push(NightVisit {
                    visitor_seat: s.seat_id,
                    target_seat: a,
                    is_mafia: false,
                });
                visits.push(NightVisit {
                    visitor_seat: s.seat_id,
                    target_seat: b,
                    is_mafia: false,
                });
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: a,
                    kind: "TRANSPORTED",
                    summary: "You were transported to another location.",
                    target_seat: null,
                });
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: b,
                    kind: "TRANSPORTED",
                    summary: "You were transported to another location.",
                    target_seat: null,
                });
            }
        }
    }

    // === TIER 3A: PROTECTS & GUARDS (Doctor & Bodyguard) ===
    let next_doctor_targets: map<string, string> = {};
    for (let s in state.seats) {
        if (!s.alive || s.jailed || (blocked.get(s.seat_id) ?? false)) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null) {
            continue;
        }

        if (s.role == Role.Doctor && sub.action == ActionKind.Protect) {
            let raw_tgt = sub.target_seat;
            if (raw_tgt != null) {
                let prev_tgt = prev_doctor_targets.get(s.seat_id);
                if (prev_tgt != null && prev_tgt == raw_tgt) {
                    private_results.push(PrivateResult {
                        day: state.day,
                        phase: PhaseKind.NightActions,
                        seat_id: s.seat_id,
                        kind: "PROTECT_REJECTED",
                        summary: "You cannot protect the same player two nights in a row.",
                        target_seat: raw_tgt,
                    });
                } else {
                    let eff_tgt = apply_redirect(raw_tgt, swaps);
                    let tgt_seat = find_seat(state.seats, eff_tgt);
                    if (tgt_seat != null && tgt_seat.alive) {
                        visits.push(NightVisit {
                            visitor_seat: s.seat_id,
                            target_seat: eff_tgt,
                            is_mafia: false,
                        });
                        next_doctor_targets.set(s.seat_id, raw_tgt);
                        if (tgt_seat.role == Role.Mayor && tgt_seat.mayor_revealed) {
                            private_results.push(PrivateResult {
                                day: state.day,
                                phase: PhaseKind.NightActions,
                                seat_id: s.seat_id,
                                kind: "MAYOR_UNHEALABLE",
                                summary: `${tgt_seat.display_name} is a revealed Mayor and cannot be healed.`,
                                target_seat: eff_tgt,
                            });
                        } else {
                            defense_map.set(
                                eff_tgt,
                                max_defense(
                                    defense_map.get(eff_tgt) ?? DefenseTier.None,
                                    DefenseTier.Powerful,
                                ),
                            );
                            healed_by_doctor.set(eff_tgt, true);
                        }
                    }
                }
            }
        } else if (s.role == Role.Bodyguard && sub.action == ActionKind.Guard) {
            let raw_tgt = sub.target_seat;
            if (raw_tgt != null && raw_tgt != s.seat_id) {
                let eff_tgt = apply_redirect(raw_tgt, swaps);
                let tgt_seat = find_seat(state.seats, eff_tgt);
                if (tgt_seat != null && tgt_seat.alive) {
                    visits.push(NightVisit {
                        visitor_seat: s.seat_id,
                        target_seat: eff_tgt,
                        is_mafia: false,
                    });
                    let list = bodyguards_on.get(eff_tgt) ?? [];
                    list.push(s.seat_id);
                    bodyguards_on.set(eff_tgt, list);
                }
            }
        }
    }

    // Update doctor last_protected_target AFTER pre-state checks.
    for (let s in state.seats) {
        if (s.role == Role.Doctor) {
            s.last_protected_target = next_doctor_targets.get(s.seat_id);
        }
    }

    // === TIER 3B: OFFENSIVE KILLS ===
    // 1. Mafia factional kill
    let maf_res = resolve_mafia_consensus(state, submissions, blocked);
    let raw_maf_target = maf_res.0;
    let maf_executor = maf_res.1;
    let maf_note = maf_res.2;
    let resolved_maf_target: string? = null;
    if (raw_maf_target != null && maf_executor != null) {
        let eff_tgt = apply_redirect(raw_maf_target, swaps);
        resolved_maf_target = eff_tgt;
        visits.push(NightVisit {
            visitor_seat: maf_executor,
            target_seat: eff_tgt,
            is_mafia: true,
        });
        attacks.push(NightAttack {
            attacker_seat: maf_executor,
            target_seat: eff_tgt,
            tier: AttackTier.Basic,
            cause: DeathCause.MafiaKill,
            astral: false,
            death_note: maf_note,
        });
    }

    // 2. Vigilante shots, Vigilante guilt, Serial Killer, Arsonist, Jester Haunt
    for (let s in state.seats) {
        // Vigilante guilt suicide (unstoppable)
        if (s.alive && s.role == Role.Vigilante && s.vigilante_guilty) {
            attacks.push(NightAttack {
                attacker_seat: s.seat_id,
                target_seat: s.seat_id,
                tier: AttackTier.Unstoppable,
                cause: DeathCause.VigilanteGuilt,
                astral: true,
                death_note: null,
            });
            continue;
        }

        // Dead Jester haunt
        if (
            !s.alive
                && state.pending_jester_seat == s.seat_id
                && state.pending_jester_candidates.length() > 0
        ) {
            let sub = submissions.get(s.seat_id);
            let chosen = sub?.target_seat;
            let valid_candidates = state.pending_jester_candidates.filter((cid) -> {
                let cs = find_seat(state.seats, cid);
                cs != null && cs.alive
            });
            if (valid_candidates.length() > 0) {
                let haunt_tgt = if (chosen != null && valid_candidates.includes(chosen)) {
                    chosen
                } else {
                    let pick_idx = rng.next_int(valid_candidates.length());
                    valid_candidates.at(pick_idx) ?? valid_candidates[0]
                };
                attacks.push(NightAttack {
                    attacker_seat: s.seat_id,
                    target_seat: haunt_tgt,
                    tier: AttackTier.Unstoppable,
                    cause: DeathCause.JesterHaunt,
                    astral: true,
                    death_note: "The Jester sends their regards.",
                });
            }
            state.pending_jester_candidates = [];
            continue;
        }

        if (!s.alive || s.jailed || (blocked.get(s.seat_id) ?? false)) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null) {
            continue;
        }

        if (
            s.role == Role.Vigilante
                && sub.action == ActionKind.VigilanteShoot
                && s.shots_remaining > 0
                && state.day >= 2
        ) {
            let raw_tgt = sub.target_seat;
            if (raw_tgt != null && raw_tgt != s.seat_id) {
                let eff_tgt = apply_redirect(raw_tgt, swaps);
                let tgt_seat = find_seat(state.seats, eff_tgt);
                if (tgt_seat != null && tgt_seat.alive) {
                    s.shots_remaining -= 1;
                    visits.push(NightVisit {
                        visitor_seat: s.seat_id,
                        target_seat: eff_tgt,
                        is_mafia: false,
                    });
                    attacks.push(NightAttack {
                        attacker_seat: s.seat_id,
                        target_seat: eff_tgt,
                        tier: AttackTier.Basic,
                        cause: DeathCause.VigilanteShot,
                        astral: false,
                        death_note: null,
                    });
                }
            }
        } else if (s.role == Role.SerialKiller && sub.action == ActionKind.SerialKill) {
            let raw_tgt = sub.target_seat;
            if (raw_tgt != null && raw_tgt != s.seat_id) {
                let eff_tgt = apply_redirect(raw_tgt, swaps);
                let tgt_seat = find_seat(state.seats, eff_tgt);
                if (tgt_seat != null && tgt_seat.alive) {
                    visits.push(NightVisit {
                        visitor_seat: s.seat_id,
                        target_seat: eff_tgt,
                        is_mafia: false,
                    });
                    attacks.push(NightAttack {
                        attacker_seat: s.seat_id,
                        target_seat: eff_tgt,
                        tier: AttackTier.Basic,
                        cause: DeathCause.SerialKill,
                        astral: false,
                        death_note: sub.death_note,
                    });
                }
            }
        } else if (s.role == Role.Arsonist && sub.action == ActionKind.Douse) {
            let raw_tgt = sub.target_seat;
            if (raw_tgt != null && raw_tgt != s.seat_id) {
                let eff_tgt = apply_redirect(raw_tgt, swaps);
                let tgt_seat = find_seat(state.seats, eff_tgt);
                if (tgt_seat != null && tgt_seat.alive) {
                    visits.push(NightVisit {
                        visitor_seat: s.seat_id,
                        target_seat: eff_tgt,
                        is_mafia: false,
                    });
                    tgt_seat.doused = true;
                }
            }
        } else if (s.role == Role.Arsonist && sub.action == ActionKind.Ignite) {
            for (let victim in state.seats) {
                if (victim.alive && victim.doused) {
                    attacks.push(NightAttack {
                        attacker_seat: s.seat_id,
                        target_seat: victim.seat_id,
                        tier: AttackTier.Unstoppable,
                        cause: DeathCause.ArsonistIgnite,
                        astral: true,
                        death_note: sub.death_note,
                    });
                }
            }
        }
    }

    // === TIER 3C: RESOLVE BODYGUARD INTERCEPTIONS & ATTACKS ===
    let bg_consumed: map<string, bool> = {};
    let counter_attacks: NightAttack[] = [];
    let death_causes_by_seat: map<string, DeathCause[]> = {};
    let death_note_by_seat: map<string, string> = {};
    let vigilante_killed_town: map<string, bool> = {};

    for (let atk in attacks) {
        let tgt = find_seat(state.seats, atk.target_seat);
        if (tgt == null || !tgt.alive) {
            continue;
        }
        // Check Bodyguard interception on non-astral direct attacks
        let guards = bodyguards_on.get(atk.target_seat) ?? [];
        let active_bg = if (!atk.astral) {
            guards.find((bg_id) -> { !(bg_consumed.get(bg_id) ?? false) })
        } else {
            null
        };
        if (active_bg != null) {
            bg_consumed.set(active_bg, true);
            if (!saved_seats.includes(atk.target_seat)) {
                saved_seats.push(atk.target_seat);
            }
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: atk.target_seat,
                kind: "BODYGUARD_SAVE",
                summary: "You were attacked, but a Bodyguard fought off your attacker!",
                target_seat: null,
            });
            // Bodyguard delivers Powerful counter-attack and takes Powerful fatal blow (Doctor can still save BG!)
            counter_attacks.push(NightAttack {
                attacker_seat: active_bg,
                target_seat: atk.attacker_seat,
                tier: AttackTier.Powerful,
                cause: DeathCause.BodyguardCounter,
                astral: false,
                death_note: null,
            });
            counter_attacks.push(NightAttack {
                attacker_seat: atk.attacker_seat,
                target_seat: active_bg,
                tier: AttackTier.Powerful,
                cause: DeathCause.BodyguardCounter,
                astral: false,
                death_note: null,
            });
            continue;
        }

        let def = defense_map.get(atk.target_seat) ?? DefenseTier.None;
        if (attack_breaks_defense(atk.tier, def)) {
            let list = death_causes_by_seat.get(atk.target_seat) ?? [];
            list.push(atk.cause);
            death_causes_by_seat.set(atk.target_seat, list);
            let dn = atk.death_note;
            if (dn != null && dn.length() > 0 && !death_note_by_seat.has(atk.target_seat)) {
                death_note_by_seat.set(atk.target_seat, dn);
            }
            if (atk.cause == DeathCause.VigilanteShot && tgt.faction == Faction.Town) {
                vigilante_killed_town.set(atk.attacker_seat, true);
            }
        } else {
            if (!saved_seats.includes(atk.target_seat)) {
                saved_seats.push(atk.target_seat);
            }
            let msg = if (healed_by_doctor.get(atk.target_seat) ?? false) {
                "You were attacked, but someone nursed you back to health!"
            } else {
                "You were attacked, but your defense was too strong!"
            };
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: atk.target_seat,
                kind: "ATTACK_SURVIVED",
                summary: msg,
                target_seat: null,
            });
        }
    }

    for (let catk in counter_attacks) {
        let def = defense_map.get(catk.target_seat) ?? DefenseTier.None;
        if (attack_breaks_defense(catk.tier, def)) {
            let list = death_causes_by_seat.get(catk.target_seat) ?? [];
            list.push(catk.cause);
            death_causes_by_seat.set(catk.target_seat, list);
        }
    }

    // === TIER 4: INVESTIGATIONS, BLACKMAIL, FORGE, CLEAN, VISIT-GRAPH READS ===
    let forged_by_target: map<string, (string, Role)> = {};
    let cleaned_targets: map<string, bool> = {};

    // First pass: register non-read visits (Blackmailer, Forger, Janitor, Investigative visits)
    for (let s in state.seats) {
        if (!s.alive || s.jailed || (blocked.get(s.seat_id) ?? false)) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null) {
            continue;
        }
        let raw_tgt = sub.target_seat;
        if (
            s.role == Role.Blackmailer
                && sub.action == ActionKind.Blackmail
                && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive && tgt.faction != Faction.Mafia) {
                visits.push(NightVisit {
                    visitor_seat: s.seat_id,
                    target_seat: eff_tgt,
                    is_mafia: true,
                });
                if (!tgt.jailed) {
                    tgt.blackmailed = true;
                    blackmailed_seats.push(eff_tgt);
                    private_results.push(PrivateResult {
                        day: state.day,
                        phase: PhaseKind.NightActions,
                        seat_id: eff_tgt,
                        kind: "BLACKMAILED",
                        summary: "Someone threatened to reveal your secrets. You are blackmailed and cannot speak tomorrow!",
                        target_seat: null,
                    });
                }
            }
        } else if (
            s.role == Role.Forger
                && sub.action == ActionKind.Forge
                && raw_tgt != null
                && s.shots_remaining > 0
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                s.shots_remaining -= 1;
                visits.push(NightVisit {
                    visitor_seat: s.seat_id,
                    target_seat: eff_tgt,
                    is_mafia: true,
                });
                let fw = sub.forged_will_text ?? "Forged will — nothing of note.";
                let fr = sub.forged_role ?? Role.Villager;
                forged_by_target.set(eff_tgt, (fw, fr));
            }
        } else if (
            s.role == Role.Janitor
                && sub.action == ActionKind.Clean
                && raw_tgt != null
                && s.shots_remaining > 0
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                s.shots_remaining -= 1;
                visits.push(NightVisit {
                    visitor_seat: s.seat_id,
                    target_seat: eff_tgt,
                    is_mafia: true,
                });
                cleaned_targets.set(eff_tgt, true);
            }
        } else if (
            (
                s.role is Role.Detective
                    | Role.Sheriff
                    | Role.Investigator
                    | Role.Consigliere
                    | Role.Lookout
            ) && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            if (
                sub.action is ActionKind.Investigate
                    | ActionKind.SheriffCheck
                    | ActionKind.ConsigliereCheck
                    | ActionKind.LookoutWatch
            ) {
                let eff_tgt = apply_redirect(raw_tgt, swaps);
                let tgt = find_seat(state.seats, eff_tgt);
                if (tgt != null && tgt.alive) {
                    visits.push(NightVisit {
                        visitor_seat: s.seat_id,
                        target_seat: eff_tgt,
                        is_mafia: s.faction == Faction.Mafia,
                    });
                }
            }
        }
    }

    // Second pass: emit investigation & visit-graph results (with full visit graph populated!)
    for (let s in state.seats) {
        if (!s.alive || s.jailed || (blocked.get(s.seat_id) ?? false)) {
            continue;
        }
        let sub = submissions.get(s.seat_id);
        if (sub == null) {
            continue;
        }
        let raw_tgt = sub.target_seat;
        let is_drunk =
            s.modifiers.includes(SeatModifier.Drunk) || s.modifiers.includes(SeatModifier.Poisoned);

        if (
            (s.role is Role.Detective | Role.Sheriff)
                && (sub.action is ActionKind.Investigate | ActionKind.SheriffCheck)
                && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                let raw_suspicious = is_suspicious_to_sheriff(tgt.role);
                let suspicious = if (is_drunk) {
                    !raw_suspicious
                } else {
                    raw_suspicious
                };
                let verdict = if (suspicious) {
                    "SUSPICIOUS (MAFIA/SK)"
                } else {
                    "INNOCENT (TOWN/NOT SUSPICIOUS)"
                };
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: s.seat_id,
                    kind: "SHERIFF_RESULT",
                    summary: `Investigation of ${tgt.display_name} (${eff_tgt}): ${verdict}.`,
                    target_seat: eff_tgt,
                });
            }
        } else if (
            s.role == Role.Investigator
                && sub.action == ActionKind.Investigate
                && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                let bucket = investigator_bucket(tgt.role);
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: s.seat_id,
                    kind: "INVESTIGATOR_RESULT",
                    summary: `${tgt.display_name} (${eff_tgt}) could be: ${bucket}.`,
                    target_seat: eff_tgt,
                });
            }
        } else if (
            s.role == Role.Consigliere
                && sub.action == ActionKind.ConsigliereCheck
                && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: s.seat_id,
                    kind: "CONSIGLIERE_RESULT",
                    summary: `Your dossier reveals ${tgt.display_name} (${eff_tgt}) is exactly: ${tgt.role.to_string()}.`,
                    target_seat: eff_tgt,
                });
            }
        } else if (
            s.role == Role.Lookout
                && sub.action == ActionKind.LookoutWatch
                && raw_tgt != null
                && raw_tgt != s.seat_id
        ) {
            let eff_tgt = apply_redirect(raw_tgt, swaps);
            let tgt = find_seat(state.seats, eff_tgt);
            if (tgt != null && tgt.alive) {
                let seen: string[] = [];
                for (let v in visits) {
                    if (
                        v.target_seat == eff_tgt
                            && v.visitor_seat != s.seat_id
                            && !seen.includes(v.visitor_seat)
                    ) {
                        seen.push(v.visitor_seat);
                    }
                }
                let sorted_seen = seen.sort_by_key((x) -> { x });
                let desc = if (sorted_seen.length() == 0) {
                    `No one visited ${tgt.display_name} (${eff_tgt}) last night.`
                } else {
                    `Visitors to ${tgt.display_name} (${eff_tgt}) last night: ${sorted_seen.join(", ")}.`
                };
                private_results.push(PrivateResult {
                    day: state.day,
                    phase: PhaseKind.NightActions,
                    seat_id: s.seat_id,
                    kind: "LOOKOUT_RESULT",
                    summary: desc,
                    target_seat: eff_tgt,
                });
            }
        } else if (s.role == Role.Spy && (sub.action is ActionKind.SpyBug | ActionKind.Noop)) {
            let maf_targets: string[] = [];
            for (let v in visits) {
                if (v.is_mafia && !maf_targets.includes(v.target_seat)) {
                    maf_targets.push(v.target_seat);
                }
            }
            let sorted_mt = maf_targets.sort_by_key((x) -> { x });
            let desc = if (sorted_mt.length() == 0) {
                "Mafia made no detectable visits last night."
            } else {
                `Mafia visited: ${sorted_mt.join(", ")}.`
            };
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: s.seat_id,
                kind: "SPY_RESULT",
                summary: desc,
                target_seat: null,
            });
        }
    }

    // === TIER 5: DEATH FLIPS, LAST WILLS, FORGERY/CLEAN, VIGILANTE GUILT, PROMOTIONS ===
    let deaths: NightDeath[] = [];
    for (let s in state.seats) {
        let causes = death_causes_by_seat.get(s.seat_id);
        if (causes == null || causes.length() == 0) {
            continue;
        }
        s.alive = false;
        let is_cleaned = cleaned_targets.get(s.seat_id) ?? false;
        let forge_pair = forged_by_target.get(s.seat_id);
        let disp_role: Role? = if (!spec.reveal_role_on_death || is_cleaned) {
            null
        } else if (forge_pair != null) {
            forge_pair.1
        } else {
            s.role
        };
        let disp_faction: Faction? = if (disp_role != null) {
            role_faction(disp_role)
        } else {
            null
        };
        let disp_will: string? = if (!spec.enable_last_wills || is_cleaned) {
            null
        } else if (forge_pair != null) {
            forge_pair.0
        } else if (s.last_will.length() > 0) {
            s.last_will
        } else {
            null
        };

        s.cleaned = is_cleaned;
        s.revealed_role = disp_role;
        s.revealed_faction = disp_faction;
        if (forge_pair != null) {
            s.forged_will = forge_pair.0;
            s.forged_role = forge_pair.1;
        }
        deaths.push(NightDeath {
            seat_id: s.seat_id,
            causes: causes,
            revealed_role: disp_role,
            revealed_faction: disp_faction,
            revealed_will: disp_will,
            cleaned: is_cleaned,
            death_note: death_note_by_seat.get(s.seat_id),
        });
    }

    // Mark Vigilante guilt for next night
    for (let vig_id in vigilante_killed_town.keys()) {
        let vs = find_seat(state.seats, vig_id);
        if (vs != null && vs.alive) {
            vs.vigilante_guilty = true;
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: vig_id,
                kind: "VIGILANTE_GUILT",
                summary: "You shot a Town member! Guilt overwhelms you.",
                target_seat: null,
            });
        }
    }

    // Promote Mafioso -> Godfather if Godfather died
    let alive_gf = state.seats.find((s) -> { s.alive && s.role == Role.Godfather });
    if (alive_gf == null) {
        let alive_mafioso = state.seats.find((s) -> { s.alive && s.role == Role.Mafioso });
        if (alive_mafioso != null) {
            alive_mafioso.role = Role.Godfather;
            private_results.push(PrivateResult {
                day: state.day,
                phase: PhaseKind.NightActions,
                seat_id: alive_mafioso.seat_id,
                kind: "PROMOTION",
                summary: "The Godfather has fallen. You have been promoted to Godfather!",
                target_seat: null,
            });
        }
    }

    // Clear jail status at dawn
    for (let s in state.seats) {
        s.jailed = false;
    }
    state.jailed_seat = null;
    state.jailor_seat = null;

    NightResolution {
        deaths: deaths,
        saved_seats: saved_seats,
        blackmailed_seats: blackmailed_seats,
        roleblocked_seats: roleblocked_seats,
        private_results: private_results,
        visits: visits,
        mafia_target: resolved_maf_target,
    }
}
