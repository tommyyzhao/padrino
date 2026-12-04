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
