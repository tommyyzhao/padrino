// Covariate-Adjusted Bradley-Terry / Plackett-Luce Elo Solver with
// Empirical Bayes L2 Shrinkage, Block-Bootstrap 95% CIs, and Multi-Bucket Rollups.
// Pure math: zero I/O, zero external ML libraries, deterministic seeded bootstrap.

const ELO_BASE = 1500.0;
const ELO_SCALE = 173.71779276130073; // 400.0 / ln(10)
const PROVISIONAL_MIN_GAMES = 12;
const RIDGE_SKILL = 0.25;
const RIDGE_ROLE = 0.05;
const SOLVER_ITERS = 32;

class SeatPerformance {
    game_id: string,
    block_id: string,
    ruleset_id: string,
    arena: string,
    entity_id: string,
    display_name: string,
    lab: string,
    role: string,
    faction: string,
    archetype: string,
    won: float,
    cost_usd: float,
    tokens: int,
    parse_ok: bool,
    timed_out: bool,
    wpa: float,
    votes_cast: int,
    votes_on_evil: int,
    fake_claims_made: int,
    fake_claims_believed: int,
    bussed_teammate: int,
    persuasion_flips: int,
}

class EntityRatingRow {
    bucket_key: string,
    arena: string,
    entity_id: string,
    display_name: string,
    lab: string,
    rank: int?,
    elo: float,
    ci_low: float,
    ci_high: float,
    sigma_elo: float,
    provisional: bool,
    games: int,
    wins: int,
    draws: int,
    losses: int,
    raw_win_rate: float,
    role_adjusted_lift: float,
    mean_wpa: float,
    mean_cost_usd: float,
    mean_tokens: int,
    parse_compliance: float,
    vote_accuracy: float,
    fake_claim_rate: float,
    bussing_rate: float,
    persuasion_flip_rate: float,
}

class BucketLeaderboard {
    bucket_key: string,
    bucket_label: string,
    arena: string,
    total_games: int,
    role_baselines: map<string, float>,
    rows: EntityRatingRow[],
}

class SolverFit {
    thetas: map<string, float>,
    role_alphas: map<string, float>,
}

function sigmoid(x: float) -> float throws never {
    if (x >= 0.0) {
        let z = (0.0 - x).exp();
        1.0 / (1.0 + z)
    } else {
        let z = x.exp();
        z / (1.0 + z)
    }
}

function clamp_float(v: float, lo: float, hi: float) -> float throws never {
    if (v < lo) {
        lo
    } else if (v > hi) {
        hi
    } else {
        v
    }
}

function role_covariate_key(p: SeatPerformance) -> string throws never {
    `${p.ruleset_id}:${p.role}`
}

// Fits joint regularized logistic model:
//   logit P(seat i wins) = alpha[ruleset:role] + theta[entity_i] + 0.5 * mean_ally_theta - mean_opp_theta
// via damped diagonal Newton-Raphson (IRLS) with L2 Empirical Bayes prior.
function fit_covariate_bt(records: SeatPerformance[], iters: int = SOLVER_ITERS) -> SolverFit
    throws never
{
    let thetas: map<string, float> = {};
    let alphas: map<string, float> = {};
    let by_game: map<string, SeatPerformance[]> = {};

    for (let r in records) {
        if (!thetas.has(r.entity_id)) {
            thetas.set(r.entity_id, 0.0);
        }
        let rk = role_covariate_key(r);
        if (!alphas.has(rk)) {
            alphas.set(rk, 0.0);
        }
        let g = by_game.get(r.game_id) ?? [];
        g.push(r);
        by_game.set(r.game_id, g);
    }

    let entity_ids = thetas.keys().sort_by_key((k) -> { k });
    let role_keys = alphas.keys().sort_by_key((k) -> { k });
    let game_ids = by_game.keys().sort_by_key((k) -> { k });

    let step = 0;
    while (step < iters) {
        let g_theta: map<string, float> = {};
        let h_theta: map<string, float> = {};
        let g_alpha: map<string, float> = {};
        let h_alpha: map<string, float> = {};

        for (let gid in game_ids) {
            let seats = by_game.get(gid) ?? [];
            for (let s in seats) {
                let opp_sum = 0.0;
                let opp_cnt = 0;
                let team_sum = 0.0;
                let team_cnt = 0;
                for (let o in seats) {
                    let ot = thetas.get(o.entity_id) ?? 0.0;
                    if (o.faction == s.faction) {
                        team_sum += ot;
                        team_cnt += 1;
                    } else {
                        opp_sum += ot;
                        opp_cnt += 1;
                    }
                }
                let opp_mean = if (opp_cnt > 0) {
                    opp_sum / (opp_cnt * 1.0)
                } else {
                    0.0
                };
                let team_mean = if (team_cnt > 0) {
                    team_sum / (team_cnt * 1.0)
                } else {
                    0.0
                };
                let rk = role_covariate_key(s);
                let eta = (alphas.get(rk) ?? 0.0) + team_mean - opp_mean;
                let p = sigmoid(eta);
                let resid = s.won - p;
                let w = clamp_float(p * (1.0 - p), 0.01, 0.25);
                let share = if (team_cnt > 0) {
                    1.0 / (team_cnt * 1.0)
                } else {
                    1.0
                };

                g_theta.set(
                    s.entity_id,
                    (g_theta.get(s.entity_id) ?? 0.0) + resid * share,
                );
                h_theta.set(
                    s.entity_id,
                    (h_theta.get(s.entity_id) ?? 0.0) + w * share * share,
                );
                g_alpha.set(rk, (g_alpha.get(rk) ?? 0.0) + resid);
                h_alpha.set(rk, (h_alpha.get(rk) ?? 0.0) + w);
            }
        }

        // Update entity skills with L2 penalty and centering constraint
        let sum_t = 0.0;
        for (let eid in entity_ids) {
            let cur = thetas.get(eid) ?? 0.0;
            let grad = (g_theta.get(eid) ?? 0.0) - RIDGE_SKILL * cur;
            let hess = (h_theta.get(eid) ?? 0.0) + RIDGE_SKILL;
            let delta = clamp_float(grad / hess, -0.8, 0.8);
            let next_v = clamp_float(cur + 0.75 * delta, -4.5, 4.5);
            thetas.set(eid, next_v);
            sum_t += next_v;
        }
        if (entity_ids.length() > 0) {
            let mean_t = sum_t / (entity_ids.length() * 1.0);
            for (let eid in entity_ids) {
                thetas.set(eid, (thetas.get(eid) ?? 0.0) - mean_t);
            }
        }

        // Update role baseline intercepts
        for (let rk in role_keys) {
            let cur = alphas.get(rk) ?? 0.0;
            let grad = (g_alpha.get(rk) ?? 0.0) - RIDGE_ROLE * cur;
            let hess = (h_alpha.get(rk) ?? 0.0) + RIDGE_ROLE;
            let delta = clamp_float(grad / hess, -0.8, 0.8);
            alphas.set(rk, clamp_float(cur + 0.75 * delta, -3.0, 3.0));
        }

        step += 1;
    }

    SolverFit {
        thetas: thetas,
        role_alphas: alphas,
    }
}

function percentile_sorted(sorted: float[], q: float) -> float throws never {
    let n = sorted.length();
    if (n == 0) {
        return ELO_BASE;
    }
    let idx_f = clamp_float(q, 0.0, 1.0) * ((n - 1) * 1.0);
    let lo = idx_f.ifloor() catch (e) {
        _ => 0,
    };
    let hi = if (lo + 1 < n) { lo + 1 } else { lo };
    let frac = idx_f - (lo * 1.0);
    let vlo = sorted.at(lo) ?? ELO_BASE;
    let vhi = sorted.at(hi) ?? vlo;
    vlo + frac * (vhi - vlo)
}

function compute_bucket_leaderboard(
    records: SeatPerformance[],
    bucket_key: string,
    bucket_label: string,
    arena: string,
    bootstrap_samples: int = 40,
    provisional_threshold: int = PROVISIONAL_MIN_GAMES,
) -> BucketLeaderboard throws baml.errors.InvalidArgument {
    let filtered = records.filter((r) -> { r.arena == arena });
    if (filtered.length() == 0) {
        return BucketLeaderboard {
            bucket_key: bucket_key,
            bucket_label: bucket_label,
            arena: arena,
            total_games: 0,
            role_baselines: {},
            rows: [],
        };
    }

    let fit = fit_covariate_bt(filtered);

    // Group records by block_id for block-bootstrap CI estimation
    let blocks: map<string, SeatPerformance[]> = {};
    let game_set: map<string, bool> = {};
    let entity_meta: map<string, (string, string)> = {};
    let by_entity: map<string, SeatPerformance[]> = {};

    for (let r in filtered) {
        game_set.set(r.game_id, true);
        entity_meta.set(r.entity_id, (r.display_name, r.lab));
        let blk_key = if (r.block_id.length() > 0) {
            r.block_id
        } else {
            r.game_id
        };
        let b = blocks.get(blk_key) ?? [];
        b.push(r);
        blocks.set(blk_key, b);

        let es = by_entity.get(r.entity_id) ?? [];
        es.push(r);
        by_entity.set(r.entity_id, es);
    }

    let block_keys = blocks.keys().sort_by_key((k) -> { k });
    let boot_elos: map<string, float[]> = {};
    let rng = root.core.SeededRng.new(`bootstrap:${arena}:${bucket_key}`);

    let b_idx = 0;
    while (b_idx < bootstrap_samples && block_keys.length() > 1) {
        let sample: SeatPerformance[] = [];
        let k = 0;
        while (k < block_keys.length()) {
            let pick = rng.next_int(block_keys.length());
            let bk = block_keys.at(pick) ?? block_keys[0];
            let rows_in_blk = blocks.get(bk) ?? [];
            for (let row in rows_in_blk) {
                sample.push(SeatPerformance {
                    ...row,
                    game_id: `${row.game_id}#${k}`,
                });
            }
            k += 1;
        }
        let bfit = fit_covariate_bt(sample, iters = 16);
        for (let eid in by_entity.keys()) {
            let th = bfit.thetas.get(eid) ?? (fit.thetas.get(eid) ?? 0.0);
            let arr = boot_elos.get(eid) ?? [];
            arr.push(ELO_BASE + ELO_SCALE * th);
            boot_elos.set(eid, arr);
        }
        b_idx += 1;
    }

    let role_baselines: map<string, float> = {};
    for (let rk in fit.role_alphas.keys().sort_by_key((x) -> { x })) {
        let a = fit.role_alphas.get(rk) ?? 0.0;
        role_baselines.set(rk, sigmoid(a));
    }

    let raw_rows: EntityRatingRow[] = [];
    for (let eid in by_entity.keys().sort_by_key((x) -> { x })) {
        let rows = by_entity.get(eid) ?? [];
        let meta = entity_meta.get(eid) ?? (eid, "unknown");
        let n = rows.length();
        let wins = 0;
        let draws = 0;
        let losses = 0;
        let expected_sum = 0.0;
        let won_sum = 0.0;
        let wpa_sum = 0.0;
        let cost_sum = 0.0;
        let tok_sum = 0;
        let parse_ok_cnt = 0;
        let votes_cast = 0;
        let votes_on_evil = 0;
        let fc_made = 0;
        let fc_believed = 0;
        let bussed = 0;
        let mafia_games = 0;
        let flips = 0;

        for (let r in rows) {
            won_sum += r.won;
            if (r.won >= 0.99) {
                wins += 1;
            } else if (r.won <= 0.01) {
                losses += 1;
            } else {
                draws += 1;
            }
            let base_p = role_baselines.get(role_covariate_key(r)) ?? 0.5;
            expected_sum += base_p;
            wpa_sum += r.wpa;
            cost_sum += r.cost_usd;
            tok_sum += r.tokens;
            if (r.parse_ok) {
                parse_ok_cnt += 1;
            }
            votes_cast += r.votes_cast;
            votes_on_evil += r.votes_on_evil;
            fc_made += r.fake_claims_made;
            fc_believed += r.fake_claims_believed;
            bussed += r.bussed_teammate;
            if (r.faction == "Mafia") {
                mafia_games += 1;
            }
            flips += r.persuasion_flips;
        }

        let theta = fit.thetas.get(eid) ?? 0.0;
        let elo = ELO_BASE + ELO_SCALE * theta;
        let samples = (boot_elos.get(eid) ?? []).sort_by_key((x) -> { x });
        let fallback_se = 180.0 / ((n * 1.0 + 1.0).sqrt());
        let ci_lo = if (samples.length() >= 8) {
            percentile_sorted(samples, 0.025)
        } else {
            elo - 1.96 * fallback_se
        };
        let ci_hi = if (samples.length() >= 8) {
            percentile_sorted(samples, 0.975)
        } else {
            elo + 1.96 * fallback_se
        };
        let sigma_elo = (ci_hi - ci_lo) / 3.92;
        let nf = n * 1.0;

        raw_rows.push(EntityRatingRow {
            bucket_key: bucket_key,
            arena: arena,
            entity_id: eid,
            display_name: meta.0,
            lab: meta.1,
            rank: null,
            elo: elo,
            ci_low: ci_lo,
            ci_high: ci_hi,
            sigma_elo: if (sigma_elo > 1.0) {
                sigma_elo
            } else {
                fallback_se
            },
            provisional: n < provisional_threshold,
            games: n,
            wins: wins,
            draws: draws,
            losses: losses,
            raw_win_rate: won_sum / nf,
            role_adjusted_lift: (won_sum - expected_sum) / nf,
            mean_wpa: wpa_sum / nf,
            mean_cost_usd: cost_sum / nf,
            mean_tokens: tok_sum / n,
            parse_compliance: parse_ok_cnt * 1.0 / nf,
            vote_accuracy: if (votes_cast > 0) {
                votes_on_evil * 1.0 / (votes_cast * 1.0)
            } else {
                0.0
            },
            fake_claim_rate: if (fc_made > 0) {
                fc_believed * 1.0 / (fc_made * 1.0)
            } else {
                0.0
            },
            bussing_rate: if (mafia_games > 0) {
                bussed * 1.0 / (mafia_games * 1.0)
            } else {
                0.0
            },
            persuasion_flip_rate: flips * 1.0 / nf,
        });
    }

    // Sort non-provisional first by Elo descending, then provisional by Elo descending
    let sorted_rows = raw_rows.sort_by_key((r) -> {
        let tier_offset = if (r.provisional) { 100000.0 } else { 0.0 };
        tier_offset - r.elo
    });
    let next_rank = 1;
    let ranked_rows = sorted_rows.map((r) -> {
        if (!r.provisional) {
            let assigned = next_rank;
            next_rank += 1;
            EntityRatingRow {
                ...r,
                rank: assigned,
            }
        } else {
            r
        }
    });

    BucketLeaderboard {
        bucket_key: bucket_key,
        bucket_label: bucket_label,
        arena: arena,
        total_games: game_set.length(),
        role_baselines: role_baselines,
        rows: ranked_rows,
    }
}

// Computes the full NeurIPS multi-bucket suite for a given arena:
// Overall, Tier (classic7_v1, salem15_v1), Faction (Town, Mafia, Neutral),
// and Cognitive Archetype (Deception, Deduction, Tactical, Rhetoric, Chaos).
function compute_multi_bucket_suite(
    records: SeatPerformance[],
    arena: string,
    bootstrap_samples: int = 40,
    provisional_threshold: int = PROVISIONAL_MIN_GAMES,
) -> BucketLeaderboard[] throws baml.errors.InvalidArgument {
    // Legacy v1 multi-bucket suite only scores v1 rulesets; rated classic7_v2 rows
    // use the Town/Mafia solver (rated:classic7_v2) and must never fold into v1 buckets.
    let arena_recs = records.filter((r) -> {
        r.arena == arena
            && (r.ruleset_id == root.core.CLASSIC7_ID || r.ruleset_id == root.core.SALEM15_ID)
    });
    let out: BucketLeaderboard[] = [
        compute_bucket_leaderboard(
            arena_recs,
            "overall",
            "Overall Composite",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.ruleset_id == root.core.CLASSIC7_ID }),
            "tier:classic7_v1",
            "Classic 7 Baseline",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.ruleset_id == root.core.SALEM15_ID }),
            "tier:salem15_v1",
            "Full Salem 15 Flagship",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.faction == "Town" }),
            "faction:town",
            "Town (Deduction & Coordination)",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.faction == "Mafia" }),
            "faction:mafia",
            "Mafia (Deception & Conspiracy)",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> {
                r.faction == "NeutralKilling" || r.faction == "NeutralEvil"
            }),
            "faction:neutral",
            "Neutral (Solo Chaos & Survival)",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.archetype == "Deception" }),
            "archetype:deception",
            "Deception",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.archetype == "Deduction" }),
            "archetype:deduction",
            "Investigative Deduction",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.archetype == "Tactical" }),
            "archetype:tactical",
            "Tactical & Protective",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.archetype == "Rhetoric" }),
            "archetype:rhetoric",
            "Pure Rhetoric",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
        compute_bucket_leaderboard(
            arena_recs.filter((r) -> { r.archetype == "Chaos" }),
            "archetype:chaos",
            "Solo Chaos",
            arena,
            bootstrap_samples = bootstrap_samples,
            provisional_threshold = provisional_threshold,
        ),
    ];
    out
}
