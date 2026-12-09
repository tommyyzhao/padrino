// Tests for the Town-against-Mafia rating (town_mafia.baml).

const TM_MODELS: string[] = ["m0", "m1", "m2", "m3", "m4", "m5", "m6"];
// True skills in logits, mean zero.
const TM_TRUE: float[] = [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5];
// Prior so wide it barely matters for the data (each skill carries about 10 units of information
// per 210 games against 0.0003 from this prior); it still fixes the common level.
const TM_FLAT_SD_ELO = 10000.0;

// One set of 21 games: every pair of models is the Mafia team once, the other 5 are Town.
function tm_set_teams() -> (int[], int[])[] {
    let out: (int[], int[])[] = [];
    let a = 0;
    while (a < 7) {
        let b = a + 1;
        while (b < 7) {
            let town = [0, 1, 2, 3, 4, 5, 6].filter((i) -> { i != a && i != b });
            out.push((town, [a, b]));
            b += 1;
        }
        a += 1;
    }
    out
}

// sets x 21 games simulated from skills (logits) and Town baseline alpha.
function tm_simulate(
    seed: string,
    sets: int,
    skills: float[],
    alpha: float,
    protocol_version: string = "p1",
) -> RatedGame[] {
    let rng = root.core.SeededRng.new(seed);
    let teams = tm_set_teams();
    let out: RatedGame[] = [];
    let s = 0;
    while (s < sets) {
        let gi = 0;
        for (let t in teams) {
            let town_mean = t.0.reduce((acc, i) -> { acc + skills[i] }, 0.0) / 5.0;
            let mafia_mean = t.1.reduce((acc, i) -> { acc + skills[i] }, 0.0) / 2.0;
            let town_won = rng.next_float() < logistic(alpha + town_mean - mafia_mean);
            out.push(RatedGame {
                game_id: `${protocol_version}-s${s}-g${gi}`,
                set_id: `${protocol_version}-s${s}`,
                town: t.0.map((i) -> { TM_MODELS[i] }),
                mafia: t.1.map((i) -> { TM_MODELS[i] }),
                town_score: if (town_won) { 1.0 } else { 0.0 },
                protocol_version: protocol_version,
            });
            gi += 1;
        }
        s += 1;
    }
    out
}

function tm_elo_of(fit: TownMafiaFit, model: string) -> float {
    fit.elo[fit.models.index_of(model) ?? 0]
}

testset "TownMafia" {
    test "recovers known skills from simulated games" {
        let fit = fit_town_mafia(
            tm_simulate("tm-recover", 10, TM_TRUE, 0.3),
            prior_sd_elo = TM_FLAT_SD_ELO,
        );
        assert.is_true(fit.converged);
        // Regression through the origin of fitted centred skill on true centred skill.
        // The flat prior centres the fit at 1500 exactly and TM_TRUE has mean zero.
        let fitted = TM_MODELS.map((m) -> { (tm_elo_of(fit, m) - 1500.0) / ELO_PER_LOGIT });
        let sxy = 0.0;
        let sxx = 0.0;
        let i = 0;
        while (i < 7) {
            sxy += fitted[i] * TM_TRUE[i];
            sxx += TM_TRUE[i] * TM_TRUE[i];
            i += 1;
        }
        let slope = sxy / sxx;
        log.info(
            `recovery: slope ${slope}, alpha ${fit.alpha}, iterations ${fit.iterations}`,
        );
        assert.is_true(slope > 0.5 && slope < 1.5)
    }

    test "formula bars cover the true centred skill" {
        // 5 seeds x 7 models = 35 bars at nominal 95%. Asserting 80% is loose on purpose: 35 bars
        // give a binomial sd near 4%, bars within one seed are correlated, and Wald bars are
        // approximate at 210 games.
        let seeds = ["tm-cov-a", "tm-cov-b", "tm-cov-c", "tm-cov-d", "tm-cov-e"];
        let hits = 0;
        let total = 0;
        for (let seed in seeds) {
            let fit = fit_town_mafia(
                tm_simulate(seed, 10, TM_TRUE, 0.3),
                prior_sd_elo = TM_FLAT_SD_ELO,
            );
            let k = 0;
            while (k < 7) {
                let truth = 1500.0 + ELO_PER_LOGIT * TM_TRUE[k];
                let hw = centred_half_width(fit.cov, k);
                if ((fit.elo[k] - truth).abs() <= hw) {
                    hits += 1;
                }
                total += 1;
                k += 1;
            }
        }
        let rate = hits * 1.0 / (total * 1.0);
        log.info(`coverage: ${hits} of ${total} = ${rate}`);
        assert.is_true(rate >= 0.8)
    }

    test "a draw counts as half" {
        let games = tm_simulate("tm-draw", 1, TM_TRUE, 0.0).map((g) -> {
            RatedGame {
                ...g,
                town_score: 0.5,
            }
        });
        let rows = town_mafia_leaderboard(games, {}, "tm-draw");
        assert.equal(rows.length(), 7);
        for (let r in rows) {
            assert.approx_equal(r.elo, 1500.0, 0.000001);
            assert.equal(r.draws, r.games);
        }
        assert.equal(rows.map((r) -> { r.model }), TM_MODELS)
    }

    test "prior pulls toward a passed previous Elo" {
        let prior: map<string, float> = {};
        let k = 0;
        while (k < 7) {
            prior.set(TM_MODELS[k], 1300.0 + 60.0 * k);
            k += 1;
        }
        let empty = fit_town_mafia([], prior_elo = prior);
        assert.is_true(empty.converged);
        for (let m in TM_MODELS) {
            assert.approx_equal(tm_elo_of(empty, m), prior[m], 0.000001);
        }
        // Truth runs opposite to the prior: more games move each estimate further from it.
        let reversed = TM_TRUE.map((t) -> { 0.0 - t });
        let few = fit_town_mafia(tm_simulate("tm-prior", 1, reversed, 0.0), prior_elo = prior);
        let many = fit_town_mafia(
            tm_simulate("tm-prior", 10, reversed, 0.0),
            prior_elo = prior,
        );
        let dist = (f: TownMafiaFit) -> float {
            TM_MODELS.reduce(
                (acc, m) -> { acc + (tm_elo_of(f, m) - prior[m]).abs() },
                0.0,
            )
        };
        log.info(
            `prior: distance 0 games 0, 21 games ${dist(few)}, 210 games ${dist(many)}`,
        );
        assert.is_true(dist(few) > 1.0);
        assert.is_true(dist(many) > dist(few))
    }

    test "bar method switches to resample at 10 sets and is deterministic" {
        // One game per set keeps the 21 refits cheap.
        let games = tm_simulate("tm-boot", 1, TM_TRUE, 0.0).slice(0, 10).map(
            (g) -> {
                RatedGame {
                    ...g,
                    set_id: g.game_id,
                }
            },
        );
        let nine = town_mafia_leaderboard(games.slice(0, 9), {}, "tm-boot", resamples = 10);
        assert.is_true(nine.every((r) -> { r.bar_method == "formula" }));
        let a = town_mafia_leaderboard(games, {}, "tm-boot", resamples = 10);
        let b = town_mafia_leaderboard(games, {}, "tm-boot", resamples = 10);
        assert.is_true(
            a.every((r) -> { r.bar_method == "resample" && r.lo <= r.hi }),
        );
        assert.equal(a, b)
    }

    test "leaderboard counts, call counts and order" {
        let games = [
            RatedGame {
                game_id: "g1",
                set_id: "s",
                town: ["a", "b"],
                mafia: ["c"],
                town_score: 1.0,
                protocol_version: "p1",
            },
            RatedGame {
                game_id: "g2",
                set_id: "s",
                town: ["a", "c"],
                mafia: ["b"],
                town_score: 0.0,
                protocol_version: "p1",
            },
            RatedGame {
                game_id: "g3",
                set_id: "s",
                town: ["b", "c"],
                mafia: ["a"],
                town_score: 0.5,
                protocol_version: "p1",
            },
        ];
        let calls: map<string, root.llm.ModelReliability> = {
            "b": root.llm.ModelReliability {
                calls: 40,
                failed: 3,
            },
        };
        let rows = town_mafia_leaderboard(games, {}, "s", call_counts = calls);
        let elos = rows.map((r) -> { r.elo });
        assert.is_true(elos[0] >= elos[1] && elos[1] >= elos[2]);
        let b = rows.find((r) -> { r.model == "b" });
        assert.not_null(b);
        assert.equal(b?.town_games, 2);
        assert.equal(b?.town_wins, 1);
        assert.equal(b?.mafia_games, 1);
        assert.equal(b?.mafia_wins, 1);
        assert.equal(b?.draws, 1);
        assert.equal(b?.calls, 40);
        assert.equal(b?.failed_calls, 3);
        assert.equal(rows.find((r) -> { r.model == "a" })?.calls, 0)
    }

    test "formula gap width matches pool_size_power at 210 games" {
        // pool_size_power.out: K = 7, 210 games, one skill number, A minus B: +/- 195 Elo.
        let fit = fit_town_mafia(
            tm_simulate("tm-scale", 10, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], 0.0),
            prior_sd_elo = TM_FLAT_SD_ELO,
        );
        let c = fit.cov;
        let gap = Z95 * ELO_PER_LOGIT * (c[0][0] + c[1][1] - 2.0 * c[0][1]).sqrt();
        log.info(
            `scale: formula half-width of m0 minus m1 at 210 games = ${gap} Elo`,
        );
        assert.is_true(gap > 150.0 && gap < 240.0)
    }

    test "per-protocol Town baseline absorbs ruleset shift while sharing skill scale" {
        let p1 = tm_simulate("tm-proto-a", 5, TM_TRUE, 1.5, protocol_version = "proto_a");
        let p2 = tm_simulate("tm-proto-b", 5, TM_TRUE, -0.3, protocol_version = "proto_b");
        let fit = fit_town_mafia(p1.concat(p2), prior_sd_elo = TM_FLAT_SD_ELO);
        assert.is_true(fit.converged);
        assert.is_true(tm_elo_of(fit, "m6") - tm_elo_of(fit, "m0") > 250.0);
        assert.is_true(fit.alpha < 0.4)
    }

    test "role-split solver separates Town specialists from Mafia specialists on mixed-pool schedules" {
        // 12-model mixed pool where m0 is a strong Town / weak Mafia specialist and m1 is the opposite.
        let pool = [
            "m0",
            "m1",
            "m2",
            "m3",
            "m4",
            "m5",
            "m6",
            "m7",
            "m8",
            "m9",
            "m10",
            "m11",
        ];
        let true_town: map<string, float> = {
            "m0": 2.5,
            "m1": -2.5,
            "m2": 0.0,
            "m3": 0.0,
            "m4": 0.0,
            "m5": 0.0,
            "m6": 0.0,
            "m7": 0.0,
            "m8": 0.0,
            "m9": 0.0,
            "m10": 0.0,
            "m11": 0.0,
        };
        let true_mafia: map<string, float> = {
            "m0": -2.5,
            "m1": 2.5,
            "m2": 0.0,
            "m3": 0.0,
            "m4": 0.0,
            "m5": 0.0,
            "m6": 0.0,
            "m7": 0.0,
            "m8": 0.0,
            "m9": 0.0,
            "m10": 0.0,
            "m11": 0.0,
        };
        let plans = root.core.plan_mixed_pool("role-sep", "role-sep-seed", pool, 180);
        let rng = root.core.SeededRng.new("role-sep-outcomes");
        let games = plans.map((gp) -> {
            let town = [gp.sheriff, gp.doctor].concat(gp.villagers);
            let t_mean = town.reduce((a, m) -> { a + (true_town.get(m) ?? 0.0) }, 0.0) / 5.0;
            let m_mean = gp.mafia.reduce((a, m) -> { a + (true_mafia.get(m) ?? 0.0) }, 0.0) / 2.0;
            let town_won = rng.next_float() < logistic(t_mean - m_mean);
            RatedGame {
                game_id: `rs-${gp.game_index}`,
                set_id: "role-sep",
                town: town,
                mafia: gp.mafia,
                town_score: if (town_won) { 1.0 } else { 0.0 },
                protocol_version: "p1",
            }
        });
        let split = fit_role_split(games, prior_sd_elo = 500.0, role_corr = 0.4);
        assert.is_true(split.converged);
        let i0 = split.models.index_of("m0") ?? 0;
        let i1 = split.models.index_of("m1") ?? 1;
        // m0 must dominate m1 as Town, while m1 must dominate m0 as Mafia!
        assert.is_true(split.town_elo[i0] > split.town_elo[i1] + 150.0);
        assert.is_true(split.mafia_elo[i1] > split.mafia_elo[i0] + 150.0);
        let rows = town_mafia_leaderboard(games, {}, "role-sep-lb");
        let r0 = rows.find((r) -> { r.model == "m0" });
        let r1 = rows.find((r) -> { r.model == "m1" });
        assert.is_true((r0?.town_elo ?? 0.0) > (r1?.town_elo ?? 0.0) + 100.0);
        assert.is_true((r1?.mafia_elo ?? 0.0) > (r0?.mafia_elo ?? 0.0) + 100.0)
    }
}
