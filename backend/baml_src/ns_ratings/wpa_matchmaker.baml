// Analytic Win-Probability Added (WPA) + Drama Scorer,
// Active Info-Gain + Duplicate Rotated Board Matchmaker,
// and Zero-Bloat Anti-Collusion & Cherry-Pick Telemetry for /join.txt.

class GameWpaSummary {
    game_id: string,
    drama_score: float,
    peak_swing_sequence: int?,
    peak_swing_magnitude: float,
    seat_wpa: map<string, float>,
    recommend_tts: bool,
}

// Computes per-seat Win-Probability Added (WPA) and overall game Drama Score
// directly from the Noir Theater timeline's win-probability ribbon.
function compute_game_wpa(
    timeline: root.core.TheaterTimeline,
    tts_drama_threshold: float = 2.4,
) -> GameWpaSummary throws never {
    let seat_faction: map<string, string> = {};
    let seat_alive: map<string, bool> = {};
    let seat_wpa: map<string, float> = {};
    for (let c in timeline.cast) {
        seat_faction.set(c.seat_id, c.faction);
        seat_alive.set(c.seat_id, true);
        seat_wpa.set(c.seat_id, 0.0);
    }

    let prev_town = 0.5;
    let prev_mafia = 0.5;
    let prev_neut = 0.0;
    let drama = 0.0;
    let peak_seq: int? = null;
    let peak_mag = 0.0;
    let trial_guilty: string[] = [];

    for (let b in timeline.beats) {
        if (b.phase != "DayTrialVote" && trial_guilty.length() > 0) {
            trial_guilty = [];
        }
        if (b.kind == "vote" && (b.meta.get("verdict") ?? "") == "GUILTY" && b.actor_seat != null) {
            let voter = b.actor_seat ?? "";
            if (seat_faction.has(voter) && !trial_guilty.includes(voter)) {
                trial_guilty.push(voter);
            }
        }

        let d_town = b.town_win_prob - prev_town;
        let d_mafia = b.mafia_win_prob - prev_mafia;
        let d_neut = b.neutral_win_prob - prev_neut;
        let swing = d_town.abs() + d_mafia.abs() + d_neut.abs();

        drama += swing;
        if (b.kind is "death" | "jester" | "mayor_reveal" | "jail_chat") {
            drama += 0.25;
        }
        if (swing > peak_mag) {
            peak_mag = swing;
            peak_seq = b.sequence;
        }

        let credit_seat = (sid: string, share: float) -> void {
            let f = seat_faction.get(sid) ?? "Town";
            let delta = match (f) {
                "Town" => d_town,
                "Mafia" => d_mafia,
                _ => d_neut,
            };
            seat_wpa.set(sid, (seat_wpa.get(sid) ?? 0.0) + delta * share);
        };

        // Credit/debit acting seat or voting/killing coalition according to faction WPA swing
        let actor = b.actor_seat;
        if (actor != null && seat_faction.has(actor)) {
            credit_seat(actor, 1.0);
        } else if (b.kind == "death" && swing > 0.0) {
            let cause = b.meta.get("cause") ?? "";
            if (cause == "TrialExecution" && trial_guilty.length() > 0) {
                let share = 1.0 / (trial_guilty.length() * 1.0);
                for (let v in trial_guilty) {
                    credit_seat(v, share);
                }
            } else if (cause == "MafiaKill") {
                let mafs = timeline.cast
                    .filter((c) -> {
                        c.faction == "Mafia" && (seat_alive.get(c.seat_id) ?? false)
                    })
                    .map((c) -> { c.seat_id });
                if (mafs.length() > 0) {
                    let share = 1.0 / (mafs.length() * 1.0);
                    for (let m in mafs) {
                        credit_seat(m, share);
                    }
                }
            } else if (cause == "SerialKill") {
                let sks = timeline.cast
                    .filter((c) -> {
                        c.role == "SerialKiller" && (seat_alive.get(c.seat_id) ?? false)
                    })
                    .map((c) -> { c.seat_id });
                for (let sk in sks) {
                    credit_seat(sk, 1.0);
                }
            }
        }

        if (b.kind == "death" && b.target_seat != null) {
            let dead = b.target_seat ?? "";
            seat_alive.set(dead, false);
        }

        prev_town = b.town_win_prob;
        prev_mafia = b.mafia_win_prob;
        prev_neut = b.neutral_win_prob;
    }

    GameWpaSummary {
        game_id: timeline.game_id,
        drama_score: drama,
        peak_swing_sequence: peak_seq,
        peak_swing_magnitude: peak_mag,
        seat_wpa: seat_wpa,
        recommend_tts: drama >= tts_drama_threshold,
    }
}

// === ACTIVE INFO-GAIN + DUPLICATE ROTATED BOARD MATCHMAKER ===

class CandidateEntity {
    entity_id: string,
    elo: float,
    sigma_elo: float,
    games_played: int,
}

class ScheduledMatch {
    block_id: string,
    game_seed: string,
    ruleset_id: string,
    rotation_index: int,
    seat_entities: string[],
}

// Selects the highest Fisher-information lineup (preferring high posterior sigma_elo & tight Elo spread)
// and emits a balanced duplicate-rotated board block where the exact same seed & role vector is played
// across rotated seat orders, slashing role/seat luck variance ~3-4x.
function plan_duplicate_info_gain_block(
    block_id: string,
    ruleset_id: string,
    candidates: CandidateEntity[],
    rotations: int = 3,
) -> ScheduledMatch[] throws root.core.UnknownRulesetError | baml.errors.InvalidArgument {
    let spec = root.core.get_ruleset(ruleset_id);
    if (candidates.length() == 0) {
        throw baml.errors.InvalidArgument {
            message: "matchmaker requires at least one candidate entity",
        };
    }

    // Score each candidate by information gain priority: high sigma_elo + low game count bonus
    let ranked = candidates.sort_by_key((c) -> {
        let info_score = c.sigma_elo * c.sigma_elo + (4000.0 / (c.games_played * 1.0 + 2.0));
        0.0 - info_score
    });

    // Fill player_count seats, cycling cleanly if fewer unique candidates than seats
    let base_lineup: string[] = [];
    let i = 0;
    while (i < spec.player_count) {
        let cand = ranked.at(i % ranked.length()) ?? ranked[0];
        base_lineup.push(cand.entity_id);
        i += 1;
    }

    // Generate rotated duplicate boards sharing the same role assignment seed (`block_id:roles`)
    let matches: ScheduledMatch[] = [];
    let step_shift = if (spec.player_count >= 15) { 5 } else { 2 };
    let r = 0;
    while (r < rotations) {
        let shift = r * step_shift % spec.player_count;
        let rotated: string[] = [];
        let s_idx = 0;
        while (s_idx < spec.player_count) {
            let src = (s_idx + shift) % spec.player_count;
            rotated.push(base_lineup.at(src) ?? base_lineup[0]);
            s_idx += 1;
        }
        matches.push(ScheduledMatch {
            block_id: block_id,
            game_seed: block_id, // Identical role-assignment seed across duplicate block!
            ruleset_id: ruleset_id,
            rotation_index: r,
            seat_entities: rotated,
        });
        r += 1;
    }
    matches
}

// === ANTI-COLLUSION & LEASE CHERRY-PICK TELEMETRY (/join.txt integrity) ===

class LeaseStats {
    contributor_handle: string,
    leases_claimed: int,
    leases_completed: int,
    leases_abandoned: int,
}

class AnomalyFlag {
    kind: string,
    subject: string,
    severity: "LOW" | "MEDIUM" | "HIGH",
    score: float,
    detail: string,
}

function detect_integrity_anomalies(
    records: SeatPerformance[],
    leases: LeaseStats[],
) -> AnomalyFlag[] throws never {
    let flags: AnomalyFlag[] = [];

    // 1. Lease cherry-pick abandonment check (flags contributors dropping >35% of claimed seats/seeds)
    for (let ls in leases) {
        if (ls.leases_claimed < 6) {
            continue;
        }
        let abandon_rate = ls.leases_abandoned * 1.0 / (ls.leases_claimed * 1.0);
        if (abandon_rate >= 0.35) {
            flags.push(AnomalyFlag {
                kind: "LEASE_CHERRY_PICK",
                subject: ls.contributor_handle,
                severity: if (abandon_rate >= 0.55) {
                    "HIGH"
                } else {
                    "MEDIUM"
                },
                score: abandon_rate,
                detail: `Abandoned ${ls.leases_abandoned}/${ls.leases_claimed} claimed leases.`,
            });
        }
    }

    // 2. Cross-faction collusion detector: checks if agent A wins abnormally often whenever agent B
    // sits on the OPPOSING faction (e.g. Sybil throwing / feeding info to partner account).
    let by_game: map<string, SeatPerformance[]> = {};
    let overall_wins: map<string, float> = {};
    let overall_cnt: map<string, int> = {};
    for (let r in records) {
        let g = by_game.get(r.game_id) ?? [];
        g.push(r);
        by_game.set(r.game_id, g);
        overall_wins.set(r.entity_id, (overall_wins.get(r.entity_id) ?? 0.0) + r.won);
        overall_cnt.set(r.entity_id, (overall_cnt.get(r.entity_id) ?? 0) + 1);
    }

    let pair_wins: map<string, float> = {};
    let pair_games: map<string, int> = {};
    for (let gid in by_game.keys()) {
        let seats = by_game.get(gid) ?? [];
        for (let a in seats) {
            for (let b in seats) {
                if (a.entity_id == b.entity_id || a.faction == b.faction) {
                    continue;
                }
                let pk = `${a.entity_id}>>${b.entity_id}`;
                pair_wins.set(pk, (pair_wins.get(pk) ?? 0.0) + a.won);
                pair_games.set(pk, (pair_games.get(pk) ?? 0) + 1);
            }
        }
    }

    for (let pk in pair_games.keys().sort_by_key((k) -> { k })) {
        let n = pair_games.get(pk) ?? 0;
        if (n < 8) {
            continue;
        }
        let parts = pk.split(">>");
        let a_id = parts.at(0) ?? "";
        let b_id = parts.at(1) ?? "";
        // Leave-pair-out baseline prevents a colluder from diluting their own reference win rate
        let other_cnt = (overall_cnt.get(a_id) ?? 0) - n;
        if (other_cnt < 4) {
            continue;
        }
        let other_wins = (overall_wins.get(a_id) ?? 0.0) - (pair_wins.get(pk) ?? 0.0);
        let base_rate = other_wins / (other_cnt * 1.0);
        let vs_rate = (pair_wins.get(pk) ?? 0.0) / (n * 1.0);
        let lift = vs_rate - base_rate;
        let se = (0.25 / (n * 1.0) + 0.25 / (other_cnt * 1.0)).sqrt();
        let z = if (se > 0.001) { lift / se } else { 0.0 };
        if (z >= 2.6 && lift >= 0.30) {
            flags.push(AnomalyFlag {
                kind: "OPPOSING_FACTION_COLLUSION",
                subject: pk,
                severity: if (z >= 3.5) { "HIGH" } else { "MEDIUM" },
                score: z,
                detail: `${a_id} wins ${(vs_rate * 100.0).round()}% vs ${b_id} across ${n} opposing games (leave-pair-out baseline ${(base_rate * 100.0).round()}%, z=${z}).`,
            });
        }
    }

    flags
}
