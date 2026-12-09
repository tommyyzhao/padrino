// Town-against-Mafia rating: one result per game, one skill per model, one Town baseline.
//   logit P(Town wins) = alpha + mean(Town skills) - mean(Mafia skills)
// A draw enters as town_score 0.5 (fractional-outcome likelihood). Pure and deterministic.
// Data identify only skill differences: a common shift of every skill cancels in each game.
// The Gaussian prior fixes the common level at the mean of the prior Elos (1500 by default).

const ELO_PER_LOGIT = 173.71779276130073; // 400 / ln(10), the scale of pool_size_power.py
const ELO_CENTRE = 1500.0;
const PRIOR_SD_ELO = 400.0;
// Partial-pooling correlation between a model's Town and Mafia Elo priors.
const ROLE_PRIOR_CORR = 0.5;
// alpha has a very weak penalty (sd 10 logits) only so it stays finite when every game goes one way.
const ALPHA_PRIOR_SD = 10.0;
const NEWTON_TOL = 0.0000000001;
const NEWTON_MAX_ITERS = 100;
const MAX_HALVINGS = 60;
const MIN_SETS_FOR_RESAMPLE = 10;
const DEFAULT_RESAMPLES = 200;
const Z95 = 1.959963984540054;

class RatedGame {
    game_id: string,
    set_id: string,
    town: string[],
    mafia: string[],
    town_score: float,
    protocol_version: string,
}

class EloRow {
    model: string,
    elo: float,
    lo: float,
    hi: float,
    town_elo: float?,
    town_lo: float?,
    town_hi: float?,
    mafia_elo: float?,
    mafia_lo: float?,
    mafia_hi: float?,
    bar_method: string,
    games: int,
    town_games: int,
    town_wins: int,
    mafia_games: int,
    mafia_wins: int,
    draws: int,
    calls: int,
    failed_calls: int,
}

class RoleSplitFit {
    models: string[],
    town_elo: float[],
    mafia_elo: float[],
    town_cov: float[][],
    mafia_cov: float[][],
    converged: bool,
    iterations: int,
}

class TownMafiaFit {
    models: string[],
    alpha: float,
    elo: float[],
    // Skill covariance in logits squared: inverse of the penalised Hessian, alpha row dropped.
    cov: float[][],
    converged: bool,
    iterations: int,
}

// One game as a sparse design row over theta = [alpha, skill_0, skill_1, ...].
class DesignRow {
    idx: int[],
    coef: float[],
    y: float,
}

function logistic(x: float) -> float {
    if (x >= 0.0) {
        1.0 / (1.0 + (0.0 - x).exp())
    } else {
        let z = x.exp();
        z / (1.0 + z)
    }
}

// ln(1 + e^x) without overflow.
function softplus(x: float) -> float {
    if (x > 0.0) {
        x + (1.0 + (0.0 - x).exp()).ln()
    } else {
        (1.0 + x.exp()).ln()
    }
}

function eta_of(row: DesignRow, theta: float[]) -> float {
    let s = 0.0;
    let i = 0;
    while (i < row.idx.length()) {
        s += row.coef[i] * theta[row.idx[i]];
        i += 1;
    }
    s
}

function penalised_ll(rows: DesignRow[], theta: float[], mean: float[], prec: float[]) -> float {
    let ll = rows.reduce(
        (acc, r) -> {
            let e = eta_of(r, theta);
            acc + r.y * e - softplus(e)
        },
        0.0,
    );
    let i = 0;
    while (i < theta.length()) {
        let d = theta[i] - mean[i];
        ll -= 0.5 * prec[i] * d * d;
        i += 1;
    }
    ll
}

// Gradient and negative Hessian of the penalised log-likelihood.
function curvature(
    rows: DesignRow[],
    theta: float[],
    mean: float[],
    prec: float[],
) -> (float[], float[][]) {
    let n = theta.length();
    let g = baml.Array.generate(n, (i) -> { 0.0 - prec[i] * (theta[i] - mean[i]) });
    let h = baml.Array.generate(n, (i) -> {
        let row = baml.Array.filled(n, 0.0);
        row[i] = prec[i];
        row
    });
    for (let r in rows) {
        let p = logistic(eta_of(r, theta));
        let w = p * (1.0 - p);
        let a = 0;
        while (a < r.idx.length()) {
            let ia = r.idx[a];
            g[ia] += (r.y - p) * r.coef[a];
            let b = 0;
            while (b < r.idx.length()) {
                h[ia][r.idx[b]] += w * r.coef[a] * r.coef[b];
                b += 1;
            }
            a += 1;
        }
    }
    (g, h)
}

// Gauss-Jordan inverse. ponytail: no pivoting, safe only because the penalised Hessian is
// symmetric positive definite; add partial pivoting if this is ever used on other matrices.
function invert(a: float[][]) -> float[][] {
    let n = a.length();
    let m = a.map((row) -> { row.map((x) -> { x }) });
    let inv = baml.Array.generate(n, (i) -> {
        let row = baml.Array.filled(n, 0.0);
        row[i] = 1.0;
        row
    });
    let c = 0;
    while (c < n) {
        let d = m[c][c];
        let j = 0;
        while (j < n) {
            m[c][j] = m[c][j] / d;
            inv[c][j] = inv[c][j] / d;
            j += 1;
        }
        let r = 0;
        while (r < n) {
            if (r != c) {
                let f = m[r][c];
                let k = 0;
                while (k < n) {
                    m[r][k] -= f * m[c][k];
                    inv[r][k] -= f * inv[c][k];
                    k += 1;
                }
            }
            r += 1;
        }
        c += 1;
    }
    inv
}

function mat_vec(m: float[][], v: float[]) -> float[] {
    m.map((row) -> {
        let s = 0.0;
        let i = 0;
        while (i < v.length()) {
            s += row[i] * v[i];
            i += 1;
        }
        s
    })
}

function step_from(theta: float[], t: float, step: float[]) -> float[] {
    baml.Array.generate(theta.length(), (i) -> { theta[i] + t * step[i] })
}

// Penalised maximum likelihood by full Newton steps, halving a step only when it lowers the
// penalised log-likelihood. Models: every model in a game or in prior_elo, sorted by name.
function fit_town_mafia(
    games: RatedGame[],
    prior_elo: map<string, float> = {},
    prior_sd_elo: float = PRIOR_SD_ELO,
) -> TownMafiaFit throws baml.errors.InvalidArgument {
    for (let g in games) {
        if (!g.town || !g.mafia || g.town_score < 0.0 || g.town_score > 1.0) {
            throw baml.errors.InvalidArgument {
                message: `game ${g.game_id}: needs Town and Mafia players and town_score in [0, 1]`,
            };
        }
    }
    let names: map<string, bool> = {};
    for (let m in prior_elo.keys()) {
        names.set(m, true);
    }
    for (let g in games) {
        for (let m in g.town.concat(g.mafia)) {
            names.set(m, true);
        }
    }
    let proto_names: map<string, bool> = {};
    for (let g in games) {
        proto_names.set(g.protocol_version, true);
    }
    let protocols = if (proto_names.keys().length() > 0) {
        proto_names.keys().sort_by_key((p) -> { p })
    } else {
        [""]
    };
    let proto_index: map<string, int> = {};
    let pi = 0;
    while (pi < protocols.length()) {
        proto_index.set(protocols[pi], pi);
        pi += 1;
    }
    let p_count = protocols.length();

    let models = names.keys().sort_by_key((m) -> { m });
    let index: map<string, int> = {};
    let k = 0;
    while (k < models.length()) {
        index.set(models[k], p_count + k);
        k += 1;
    }

    let sd = prior_sd_elo / ELO_PER_LOGIT;
    let alpha_means = baml.Array.filled(p_count, 0.0);
    let alpha_precs = baml.Array.filled(p_count, 1.0 / (ALPHA_PRIOR_SD * ALPHA_PRIOR_SD));
    let mean = alpha_means.concat(models.map((m) -> {
        ((prior_elo.get(m) ?? ELO_CENTRE) - ELO_CENTRE) / ELO_PER_LOGIT
    }));
    let prec = alpha_precs.concat(models.map((m) -> { 1.0 / (sd * sd) }));
    let rows = games.map((g) -> {
        let nt = g.town.length() * 1.0;
        let nm = g.mafia.length() * 1.0;
        let a_idx = proto_index.get(g.protocol_version) ?? 0;
        DesignRow {
            idx: [a_idx].concat(g.town.map((m) -> { index[m] })).concat(
                g.mafia.map((m) -> { index[m] }),
            ),
            coef: [1.0].concat(g.town.map((m) -> { 1.0 / nt })).concat(
                g.mafia.map((m) -> { 0.0 - 1.0 / nm }),
            ),
            y: g.town_score,
        }
    });

    let theta = mean;
    let iterations = 0;
    let converged = false;
    let inv: float[][] = [];
    while (true) {
        let (let g, let h) = curvature(rows, theta, mean, prec);
        inv = invert(h);
        let step = mat_vec(inv, g);
        if (step.every((x) -> { x.abs() < NEWTON_TOL })) {
            converged = true;
            break;
        }
        if (iterations == NEWTON_MAX_ITERS) {
            break;
        }
        let base = penalised_ll(rows, theta, mean, prec);
        let floor = base - 0.000000000001 * (1.0 + base.abs());
        let t = 1.0;
        let next = step_from(theta, t, step);
        let halvings = 0;
        while (penalised_ll(rows, next, mean, prec) < floor && halvings < MAX_HALVINGS) {
            t = t / 2.0;
            next = step_from(theta, t, step);
            halvings += 1;
        }
        theta = next;
        iterations += 1;
    }

    let fitted = theta;
    let cov_full = inv;
    TownMafiaFit {
        models: models,
        alpha: fitted[p_count - 1],
        elo: baml.Array.generate(models.length(), (i) -> {
            ELO_CENTRE + ELO_PER_LOGIT * fitted[p_count + i]
        }),
        cov: baml.Array.generate(models.length(), (a) -> {
            baml.Array.generate(models.length(), (b) -> {
                cov_full[p_count + a][p_count + b]
            })
        }),
        converged: converged,
        iterations: iterations,
    }
}

function penalised_ll_q(
    rows: DesignRow[],
    theta: float[],
    mean: float[],
    q_diag: float[],
    q_off: float,
    p_count: int,
    m_count: int,
) -> float {
    let ll = rows.reduce(
        (acc, r) -> {
            let e = eta_of(r, theta);
            acc + r.y * e - softplus(e)
        },
        0.0,
    );
    let i = 0;
    while (i < theta.length()) {
        let d = theta[i] - mean[i];
        ll -= 0.5 * q_diag[i] * d * d;
        i += 1;
    }
    let m = 0;
    while (m < m_count) {
        let dt = theta[p_count + m] - mean[p_count + m];
        let dm = theta[p_count + m_count + m] - mean[p_count + m_count + m];
        ll -= q_off * dt * dm;
        m += 1;
    }
    ll
}

// Separate Town and Mafia Elo per model with correlated bivariate Gaussian prior (rho = ROLE_PRIOR_CORR).
// Fully identifiable on mixed-pool schedules; partially pooled on fixed-7 blocks without blowing up CIs.
function fit_role_split(
    games: RatedGame[],
    prior_elo: map<string, float> = {},
    prior_sd_elo: float = PRIOR_SD_ELO,
    role_corr: float = ROLE_PRIOR_CORR,
) -> RoleSplitFit throws baml.errors.InvalidArgument {
    for (let g in games) {
        if (!g.town || !g.mafia || g.town_score < 0.0 || g.town_score > 1.0) {
            throw baml.errors.InvalidArgument {
                message: `game ${g.game_id}: needs Town and Mafia players and town_score in [0, 1]`,
            };
        }
    }
    if (role_corr < -0.95 || role_corr > 0.95) {
        throw baml.errors.InvalidArgument {
            message: `role_corr must be in [-0.95, 0.95], got ${role_corr}`,
        };
    }
    let names: map<string, bool> = {};
    for (let m in prior_elo.keys()) {
        names.set(m, true);
    }
    for (let g in games) {
        for (let m in g.town.concat(g.mafia)) {
            names.set(m, true);
        }
    }
    let proto_names: map<string, bool> = {};
    for (let g in games) {
        proto_names.set(g.protocol_version, true);
    }
    let protocols = if (proto_names.keys().length() > 0) {
        proto_names.keys().sort_by_key((p) -> { p })
    } else {
        [""]
    };
    let proto_index: map<string, int> = {};
    let pi = 0;
    while (pi < protocols.length()) {
        proto_index.set(protocols[pi], pi);
        pi += 1;
    }
    let p_count = protocols.length();
    let models = names.keys().sort_by_key((m) -> { m });
    let m_count = models.length();
    let m_index: map<string, int> = {};
    let k = 0;
    while (k < m_count) {
        m_index.set(models[k], k);
        k += 1;
    }

    let n = p_count + 2 * m_count;
    let sd = prior_sd_elo / ELO_PER_LOGIT;
    let q_scale = 1.0 / (sd * sd * (1.0 - role_corr * role_corr));
    let q_off = 0.0 - role_corr * q_scale;
    let alpha_prec = 1.0 / (ALPHA_PRIOR_SD * ALPHA_PRIOR_SD);

    let mean = baml.Array.filled(p_count, 0.0)
        .concat(models.map((m) -> {
            ((prior_elo.get(m) ?? ELO_CENTRE) - ELO_CENTRE) / ELO_PER_LOGIT
        }))
        .concat(models.map((m) -> {
            ((prior_elo.get(m) ?? ELO_CENTRE) - ELO_CENTRE) / ELO_PER_LOGIT
        }));
    let q_diag =
        baml.Array.filled(p_count, alpha_prec).concat(baml.Array.filled(2 * m_count, q_scale));

    let rows = games.map((g) -> {
        let nt = g.town.length() * 1.0;
        let nm = g.mafia.length() * 1.0;
        let a_idx = proto_index.get(g.protocol_version) ?? 0;
        DesignRow {
            idx: [a_idx]
                .concat(g.town.map((m) -> { p_count + m_index[m] }))
                .concat(g.mafia.map((m) -> { p_count + m_count + m_index[m] })),
            coef: [1.0].concat(g.town.map((m) -> { 1.0 / nt })).concat(
                g.mafia.map((m) -> { 0.0 - 1.0 / nm }),
            ),
            y: g.town_score,
        }
    });

    let theta = mean;
    let iterations = 0;
    let converged = false;
    let inv: float[][] = [];
    while (true) {
        let grad = baml.Array.generate(n, (i) -> { 0.0 - q_diag[i] * (theta[i] - mean[i]) });
        let h = baml.Array.generate(n, (i) -> {
            let row = baml.Array.filled(n, 0.0);
            row[i] = q_diag[i];
            row
        });
        let m = 0;
        while (m < m_count) {
            let ti = p_count + m;
            let mi = p_count + m_count + m;
            grad[ti] -= q_off * (theta[mi] - mean[mi]);
            grad[mi] -= q_off * (theta[ti] - mean[ti]);
            h[ti][mi] += q_off;
            h[mi][ti] += q_off;
            m += 1;
        }
        for (let r in rows) {
            let p = logistic(eta_of(r, theta));
            let w = p * (1.0 - p);
            let a = 0;
            while (a < r.idx.length()) {
                let ia = r.idx[a];
                grad[ia] += (r.y - p) * r.coef[a];
                let b = 0;
                while (b < r.idx.length()) {
                    h[ia][r.idx[b]] += w * r.coef[a] * r.coef[b];
                    b += 1;
                }
                a += 1;
            }
        }
        inv = invert(h);
        let step = mat_vec(inv, grad);
        if (step.every((x) -> { x.abs() < NEWTON_TOL })) {
            converged = true;
            break;
        }
        if (iterations == NEWTON_MAX_ITERS) {
            break;
        }
        let base = penalised_ll_q(rows, theta, mean, q_diag, q_off, p_count, m_count);
        let floor = base - 0.000000000001 * (1.0 + base.abs());
        let t = 1.0;
        let next = step_from(theta, t, step);
        let halvings = 0;
        while (
            penalised_ll_q(rows, next, mean, q_diag, q_off, p_count, m_count) < floor
                && halvings < MAX_HALVINGS
        ) {
            t = t / 2.0;
            next = step_from(theta, t, step);
            halvings += 1;
        }
        theta = next;
        iterations += 1;
    }

    let mean_t = if (m_count > 0) {
        let s = 0.0;
        let i = 0;
        while (i < m_count) {
            s += theta[p_count + i];
            i += 1;
        }
        s / (m_count * 1.0)
    } else {
        0.0
    };
    let mean_m = if (m_count > 0) {
        let s = 0.0;
        let i = 0;
        while (i < m_count) {
            s += theta[p_count + m_count + i];
            i += 1;
        }
        s / (m_count * 1.0)
    } else {
        0.0
    };
    let cov_full = inv;
    RoleSplitFit {
        models: models,
        town_elo: baml.Array.generate(m_count, (i) -> {
            ELO_CENTRE + ELO_PER_LOGIT * (theta[p_count + i] - mean_t)
        }),
        mafia_elo: baml.Array.generate(m_count, (i) -> {
            ELO_CENTRE + ELO_PER_LOGIT * (theta[p_count + m_count + i] - mean_m)
        }),
        town_cov: baml.Array.generate(m_count, (a) -> {
            baml.Array.generate(m_count, (b) -> { cov_full[p_count + a][p_count + b] })
        }),
        mafia_cov: baml.Array.generate(m_count, (a) -> {
            baml.Array.generate(m_count, (b) -> {
                cov_full[p_count + m_count + a][p_count + m_count + b]
            })
        }),
        converged: converged,
        iterations: iterations,
    }
}

// 95% half-width in Elo of skill k minus the mean skill. The common level is set by the prior,
// not the data, so the bar is the model's position within the pool.
function centred_half_width(cov: float[][], k: int) -> float {
    let n = cov.length() * 1.0;
    let row = cov[k].reduce((a, x) -> { a + x }, 0.0);
    let all = cov.reduce((a, r) -> { a + r.reduce((b, x) -> { b + x }, 0.0) }, 0.0);
    Z95 * ELO_PER_LOGIT * (cov[k][k] - 2.0 * row / n + all / (n * n)).sqrt()
}

// Linear-interpolated quantile of an ascending, non-empty array.
function quantile(sorted: float[], q: float) -> float {
    let pos = q * ((sorted.length() - 1) * 1.0);
    let lo = pos.ifloor() catch (e) {
        baml.errors.InvalidArgument => 0,
    };
    let hi = if (lo + 1 < sorted.length()) {
        lo + 1
    } else {
        lo
    };
    sorted[lo] + (pos - lo * 1.0) * (sorted[hi] - sorted[lo])
}

// Public leaderboard. Bars: below MIN_SETS_FOR_RESAMPLE distinct sets, the formula bar from the
// penalised Hessian; from then on, quantiles of refits on whole sets resampled with replacement.
function town_mafia_leaderboard(
    games: RatedGame[],
    prior_elo: map<string, float>,
    seed: string,
    resamples: int = DEFAULT_RESAMPLES,
    call_counts: map<string, root.llm.ModelReliability> = {},
) -> EloRow[] throws baml.errors.InvalidArgument {
    let fit = fit_town_mafia(games, prior_elo = prior_elo);
    let split = fit_role_split(games, prior_elo = prior_elo);
    let sets: map<string, RatedGame[]> = {};
    for (let g in games) {
        let s = sets.get(g.set_id) ?? [];
        s.push(g);
        sets.set(g.set_id, s);
    }
    let set_ids = sets.keys().sort_by_key((s) -> { s });
    let resampled = set_ids.length() >= MIN_SETS_FOR_RESAMPLE;
    let samples: float[][] = fit.models.map((m) -> {
        let none: float[] = [];
        none
    });
    if (resampled) {
        if (resamples < 1) {
            throw baml.errors.InvalidArgument {
                message: `resamples must be positive, got ${resamples}`,
            };
        }
        // Every refit keeps every model (unrated ones at 1500), so model order matches the main fit.
        let full_prior: map<string, float> = {};
        for (let m in fit.models) {
            full_prior.set(m, prior_elo.get(m) ?? ELO_CENTRE);
        }
        let rng = root.core.SeededRng.new(`${seed}:resample`);
        let r = 0;
        while (r < resamples) {
            let sample: RatedGame[] = [];
            let i = 0;
            while (i < set_ids.length()) {
                sample = sample.concat(sets[set_ids[rng.next_int(set_ids.length())]]);
                i += 1;
            }
            let f = fit_town_mafia(sample, prior_elo = full_prior);
            let k = 0;
            while (k < f.elo.length()) {
                samples[k].push(f.elo[k]);
                k += 1;
            }
            r += 1;
        }
    }

    let rows = baml.Array.generate(fit.models.length(), (k) -> {
        let m = fit.models[k];
        let elo = fit.elo[k];
        let as_town = games.filter((g) -> { g.town.includes(m) });
        let as_mafia = games.filter((g) -> { g.mafia.includes(m) });
        let played = as_town.concat(as_mafia);
        let counts = call_counts.get(m);
        let sorted = samples[k].sort_by_key((x) -> { x });
        let hw = centred_half_width(fit.cov, k);
        let t_elo = split.town_elo[k];
        let t_hw = centred_half_width(split.town_cov, k);
        let m_elo = split.mafia_elo[k];
        let m_hw = centred_half_width(split.mafia_cov, k);
        EloRow {
            model: m,
            elo: elo,
            lo: if (resampled) {
                quantile(sorted, 0.025)
            } else {
                elo - hw
            },
            hi: if (resampled) {
                quantile(sorted, 0.975)
            } else {
                elo + hw
            },
            town_elo: t_elo,
            town_lo: t_elo - t_hw,
            town_hi: t_elo + t_hw,
            mafia_elo: m_elo,
            mafia_lo: m_elo - m_hw,
            mafia_hi: m_elo + m_hw,
            bar_method: if (resampled) { "resample" } else { "formula" },
            games: played.length(),
            town_games: as_town.length(),
            town_wins: as_town.filter((g) -> { g.town_score == 1.0 }).length(),
            mafia_games: as_mafia.length(),
            mafia_wins: as_mafia.filter((g) -> { g.town_score == 0.0 }).length(),
            draws: played
                .filter((g) -> { g.town_score > 0.0 && g.town_score < 1.0 })
                .length(),
            calls: counts?.calls ?? 0,
            failed_calls: counts?.failed ?? 0,
        }
    });
    rows.sort_by((a, b) -> {
        let c = b.elo.cmp(a.elo);
        if (c == baml.ops.Ordering.Equal) {
            a.model.cmp(b.model)
        } else {
            c
        }
    })
}
