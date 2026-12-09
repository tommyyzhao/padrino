// Pure seeded schedule for a 7-model lineup: who plays which role in which game.

// One planned game: which model holds which role. `seed` is the game seed.
class GamePlan {
    set_id: string,
    game_index: int,
    seed: string,
    mafia: string[],
    sheriff: string,
    doctor: string,
    villagers: string[],
}

const LINEUP_SIZE: int = 7;
// Fixed offsets from the Mafia anchor seat k. Mafia offsets used are 1..3, so 4 and 5 never collide.
const SHERIFF_OFFSET: int = 4;
const DOCTOR_OFFSET: int = 5;

function check_lineup(models: string[]) -> void throws baml.errors.InvalidArgument {
    if (models.length() != LINEUP_SIZE) {
        throw baml.errors.InvalidArgument {
            message: `lineup needs ${LINEUP_SIZE} models, got ${models.length()}`,
        };
    }
    if (!models.every((m) -> { models.filter((x) -> { x == m }).length() == 1 })) {
        throw baml.errors.InvalidArgument {
            message: "lineup has duplicate models",
        };
    }
}

function model_at(models: string[], i: int) -> string {
    models.at(i % LINEUP_SIZE) ?? ""
}

// 7 games; game k: Mafia models[k] and models[(k + mafia_offset) % 7], Sheriff k+4, Doctor k+5, rest Villagers.
function plan_block(
    set_id: string,
    set_seed: string,
    models: string[],
    mafia_offset: int,
    first_index: int,
) -> GamePlan[] throws baml.errors.InvalidArgument {
    check_lineup(models);
    if (mafia_offset < 1 || mafia_offset > 3) {
        throw baml.errors.InvalidArgument {
            message: `mafia_offset must be 1..3, got ${mafia_offset}`,
        };
    }
    [0, 1, 2, 3, 4, 5, 6].map((k) -> {
        let taken = [0, mafia_offset, SHERIFF_OFFSET, DOCTOR_OFFSET];
        GamePlan {
            set_id: set_id,
            game_index: first_index + k,
            seed: `${set_seed}:${first_index + k}`,
            mafia: [model_at(models, k), model_at(models, k + mafia_offset)],
            sheriff: model_at(models, k + SHERIFF_OFFSET),
            doctor: model_at(models, k + DOCTOR_OFFSET),
            villagers: [0, 1, 2, 3, 4, 5, 6]
                .filter((o) -> { !taken.includes(o) })
                .map((o) -> { model_at(models, k + o) }),
        }
    })
}

// 21 games: three blocks with Mafia offsets 1, 2, 3; every pair of models is the Mafia team once.
function plan_set(set_id: string, set_seed: string, models: string[]) -> GamePlan[]
    throws baml.errors.InvalidArgument
{
    plan_block(set_id, set_seed, models, 1, 0)
        .concat(plan_block(set_id, set_seed, models, 2, 7))
        .concat(plan_block(set_id, set_seed, models, 3, 14))
}

function pair_key(a: string, b: string) -> string throws never {
    if (a <= b) {
        `${a}\t${b}`
    } else {
        `${b}\t${a}`
    }
}

// Pure deterministic mixed-pool balanced schedule for any pool of >= 7 unique models.
// Breaks the fixed-7 complement lock so Town Elo and Mafia Elo are separately identifiable:
// every game samples 7 distinct models minimizing Mafia/Town/total deficits and repeat pairings,
// and assigns Sheriff/Doctor to the lowest-exposure Town seats.
function plan_mixed_pool(
    set_id: string,
    set_seed: string,
    pool: string[],
    game_count: int,
    first_index: int = 0,
) -> GamePlan[] throws baml.errors.InvalidArgument {
    if (pool.length() < LINEUP_SIZE) {
        throw baml.errors.InvalidArgument {
            message: `mixed pool needs at least ${LINEUP_SIZE} models, got ${pool.length()}`,
        };
    }
    if (game_count < 1) {
        throw baml.errors.InvalidArgument {
            message: `game_count must be positive, got ${game_count}`,
        };
    }
    if (!pool.every((m) -> { pool.filter((x) -> { x == m }).length() == 1 })) {
        throw baml.errors.InvalidArgument {
            message: "mixed pool has duplicate models",
        };
    }
    let rng = SeededRng.new(`${set_seed}:mixed_pool`);
    let mafia_c: map<string, int> = {};
    let town_c: map<string, int> = {};
    let total_c: map<string, int> = {};
    let sheriff_c: map<string, int> = {};
    let doctor_c: map<string, int> = {};
    let mafia_pair_c: map<string, int> = {};
    let town_pair_c: map<string, int> = {};
    let table_pair_c: map<string, int> = {};

    let plans: GamePlan[] = [];
    let gi = 0;
    while (gi < game_count) {
        // Assign deterministic jitter per game so ties break fairly across the pool.
        let jitter: map<string, int> = {};
        for (let m in pool) {
            jitter.set(m, rng.next_int(10000));
        }

        // 1. Pick Mafia seat 1: lowest (mafia_c, total_c, jitter).
        let m1_ranked = pool.map((m) -> { m }).sort_by_key((m) -> {
            (mafia_c.get(m) ?? 0) * 10000000 + (total_c.get(m) ?? 0) * 100000 + (jitter.get(m) ?? 0)
        });
        let m1 = m1_ranked[0];

        // 2. Pick Mafia seat 2: lowest (mafia_c, mafia_pair_c(m1, m), total_c, jitter).
        let m2_ranked = pool.filter((m) -> { m != m1 }).sort_by_key((m) -> {
            (mafia_c.get(m) ?? 0) * 100000000
                + (mafia_pair_c.get(pair_key(m1, m)) ?? 0) * 1000000
                + (total_c.get(m) ?? 0) * 10000
                + (jitter.get(m) ?? 0)
        });
        let m2 = m2_ranked[0];
        let mafia = [m1, m2];

        // 3. Pick 5 distinct Town seats greedily to minimize town_c, repeat town/table co-occurrence, and total_c.
        let town: string[] = [];
        while (town.length() < 5) {
            let candidates = pool.filter((m) -> { !mafia.includes(m) && !town.includes(m) });
            let picked = candidates
                .sort_by_key((m) -> {
                    let town_overlap = town.reduce(
                        (acc, t) -> { acc + (town_pair_c.get(pair_key(m, t)) ?? 0) },
                        0,
                    );
                    let mafia_overlap = mafia.reduce(
                        (acc, f) -> { acc + (table_pair_c.get(pair_key(m, f)) ?? 0) },
                        0,
                    );
                    (town_c.get(m) ?? 0) * 100000000
                        + (total_c.get(m) ?? 0) * 1000000
                        + (town_overlap * 2 + mafia_overlap) * 10000
                        + (jitter.get(m) ?? 0)
                })
                .at(0)
                ?? candidates[0];
            town.push(picked);
        }

        // 4. Assign Sheriff & Doctor to lowest-exposure Town seats.
        let sheriff = town
            .map((m) -> { m })
            .sort_by_key((m) -> {
                (sheriff_c.get(m) ?? 0) * 10000 + (jitter.get(m) ?? 0)
            })[0];
        let doctor = town
            .filter((m) -> { m != sheriff })
            .sort_by_key((m) -> {
                (doctor_c.get(m) ?? 0) * 10000 + (jitter.get(m) ?? 0)
            })[0];
        let villagers = town.filter((m) -> { m != sheriff && m != doctor });

        // Update exposure & pair counters.
        for (let m in mafia) {
            mafia_c.set(m, (mafia_c.get(m) ?? 0) + 1);
            total_c.set(m, (total_c.get(m) ?? 0) + 1);
        }
        mafia_pair_c.set(
            pair_key(m1, m2),
            (mafia_pair_c.get(pair_key(m1, m2)) ?? 0) + 1,
        );
        for (let m in town) {
            town_c.set(m, (town_c.get(m) ?? 0) + 1);
            total_c.set(m, (total_c.get(m) ?? 0) + 1);
        }
        sheriff_c.set(sheriff, (sheriff_c.get(sheriff) ?? 0) + 1);
        doctor_c.set(doctor, (doctor_c.get(doctor) ?? 0) + 1);
        let ti = 0;
        while (ti < town.length()) {
            let tj = ti + 1;
            while (tj < town.length()) {
                let pk = pair_key(town[ti], town[tj]);
                town_pair_c.set(pk, (town_pair_c.get(pk) ?? 0) + 1);
                tj += 1;
            }
            for (let f in mafia) {
                let pk = pair_key(town[ti], f);
                table_pair_c.set(pk, (table_pair_c.get(pk) ?? 0) + 1);
            }
            ti += 1;
        }

        let idx = first_index + gi;
        plans.push(GamePlan {
            set_id: set_id,
            game_index: idx,
            seed: `${set_seed}:${idx}`,
            mafia: mafia,
            sheriff: sheriff,
            doctor: doctor,
            villagers: villagers,
        });
        gi += 1;
    }
    plans
}

function role_count(roles: Role[], wanted: Role[]) -> int {
    roles.filter((r) -> { wanted.includes(r) }).length()
}

// Model for each seat index, given the role dealt to each seat. Needs exactly 2 Mafia, 1 Sheriff, 1 Doctor, 3 Villagers.
function seat_order_for(roles_by_seat: Role[], plan: GamePlan) -> string[]
    throws baml.errors.InvalidArgument
{
    if (
        roles_by_seat.length() != LINEUP_SIZE
            || role_count(roles_by_seat, [Role.MafiaGoon]) != 2
            || role_count(roles_by_seat, [Role.Sheriff, Role.Detective]) != 1
            || role_count(roles_by_seat, [Role.Doctor]) != 1
            || role_count(roles_by_seat, [Role.Villager]) != 3
    ) {
        throw baml.errors.InvalidArgument {
            message: "roles must be 2 MafiaGoon, 1 Sheriff or Detective, 1 Doctor, 3 Villager",
        };
    }
    let mafia_used = 0;
    let villagers_used = 0;
    roles_by_seat.map((r) -> {
        match (r) {
            Role.MafiaGoon => {
                mafia_used += 1;
                plan.mafia.at(mafia_used - 1) ?? ""
            },
            Role.Villager => {
                villagers_used += 1;
                plan.villagers.at(villagers_used - 1) ?? ""
            },
            Role.Doctor => plan.doctor,
            _ => plan.sheriff,
        }
    })
}

// Seeded order in which the living Mafia speak on night `day`; the input is sorted first, so input order is irrelevant.
function mafia_chat_order(seed: string, day: int, mafia_seats: string[]) -> string[]
    throws baml.errors.InvalidArgument
{
    let sorted = mafia_seats.map((s) -> { s }).sort_by_key((s) -> { s });
    SeededRng.new(`${seed}:n${day}:mafia_order`).shuffle(sorted)
}
