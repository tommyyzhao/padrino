const TEST_LINEUP: string[] = ["m0", "m1", "m2", "m3", "m4", "m5", "m6"];

function plan_role_count(plans: GamePlan[], model: string, role: string) -> int {
    plans
        .filter((p) -> {
            match (role) {
                "mafia" => p.mafia.includes(model),
                "sheriff" => p.sheriff == model,
                "doctor" => p.doctor == model,
                _ => p.villagers.includes(model),
            }
        })
        .length()
}

function plan_pair_count(plans: GamePlan[], a: string, b: string) -> int {
    plans
        .filter((p) -> { p.mafia.includes(a) && p.mafia.includes(b) })
        .length()
}

test "each model each role once over 7 games" {
    let plans = plan_block("s", "seed", TEST_LINEUP, 1, 0);
    assert.equal(plans.length(), 7);
    for (let m in TEST_LINEUP) {
        assert.equal(plan_role_count(plans, m, "mafia"), 2);
        assert.equal(plan_role_count(plans, m, "sheriff"), 1);
        assert.equal(plan_role_count(plans, m, "doctor"), 1);
        assert.equal(plan_role_count(plans, m, "villager"), 3);
    }
    assert.equal(plans.at(0)?.seed, "seed:0");
    assert.equal(plans.at(6)?.game_index, 6);
    assert.equal(plans.at(0)?.mafia, ["m0", "m1"])
}

test "plan_block first_index offsets indices and seeds" {
    let plans = plan_block("s", "seed", TEST_LINEUP, 2, 7);
    assert.equal(plans.at(0)?.game_index, 7);
    assert.equal(plans.at(0)?.seed, "seed:7");
    assert.equal(plans.at(0)?.mafia, ["m0", "m2"]);
    assert.equal(plans.at(0)?.set_id, "s")
}

test "set balance over 21 games" {
    let plans = plan_set("s", "seed", TEST_LINEUP);
    assert.equal(plans.length(), 21);
    for (let m in TEST_LINEUP) {
        assert.equal(plan_role_count(plans, m, "mafia"), 6);
        assert.equal(plan_role_count(plans, m, "sheriff"), 3);
        assert.equal(plan_role_count(plans, m, "doctor"), 3);
        assert.equal(plan_role_count(plans, m, "villager"), 9);
    }
    for (let i in [0, 1, 2, 3, 4, 5, 6]) {
        for (let j in [0, 1, 2, 3, 4, 5, 6]) {
            if (i < j) {
                assert.equal(plan_pair_count(plans, TEST_LINEUP[i], TEST_LINEUP[j]), 1);
            }
        }
    }
}

test "derived seeds distinct" {
    let plans = plan_set("s", "seed", TEST_LINEUP);
    let seeds = plans.map((p) -> { p.seed });
    for (let s in seeds) {
        assert.equal(seeds.filter((x) -> { x == s }).length(), 1);
    }
    assert.equal(plans.at(20)?.game_index, 20)
}

test "plan rejects bad lineups" {
    let short: GamePlan[] = plan_set("s", "seed", ["a", "b"]) catch (e) {
        baml.errors.InvalidArgument => [],
    };
    assert.equal(short.length(), 0);
    let dup: GamePlan[] = plan_set("s", "seed", ["a", "a", "c", "d", "e", "f", "g"]) catch (e) {
        baml.errors.InvalidArgument => [],
    };
    assert.equal(dup.length(), 0)
}

const TEST_PLAN: GamePlan = GamePlan {
    set_id: "s",
    game_index: 0,
    seed: "seed:0",
    mafia: ["mA", "mB"],
    sheriff: "sh",
    doctor: "dr",
    villagers: ["v1", "v2", "v3"],
};

test "seat_order_for places model in assigned role" {
    let layout1: Role[] = [
        Role.MafiaGoon,
        Role.Villager,
        Role.Sheriff,
        Role.Villager,
        Role.Doctor,
        Role.MafiaGoon,
        Role.Villager,
    ];
    assert.equal(seat_order_for(layout1, TEST_PLAN), [
        "mA",
        "v1",
        "sh",
        "v2",
        "dr",
        "mB",
        "v3",
    ]);
    let layout2: Role[] = [
        Role.Doctor,
        Role.Detective,
        Role.Villager,
        Role.Villager,
        Role.Villager,
        Role.MafiaGoon,
        Role.MafiaGoon,
    ];
    assert.equal(seat_order_for(layout2, TEST_PLAN), [
        "dr",
        "sh",
        "v1",
        "v2",
        "v3",
        "mA",
        "mB",
    ])
}

test "seat_order_for rejects wrong role mix" {
    let bad: string[] = seat_order_for(
        [
            Role.MafiaGoon,
            Role.Villager,
            Role.Villager,
            Role.Villager,
            Role.Villager,
            Role.Sheriff,
            Role.Doctor,
        ],
        TEST_PLAN,
    ) catch (e) {
        baml.errors.InvalidArgument => [],
    };
    assert.equal(bad.length(), 0);
    let short: string[] = seat_order_for([Role.Villager], TEST_PLAN) catch (e) {
        baml.errors.InvalidArgument => [],
    };
    assert.equal(short.length(), 0)
}

test "mafia_chat_order deterministic" {
    let a = mafia_chat_order("seed:3", 2, ["seat_5", "seat_1"]);
    let b = mafia_chat_order("seed:3", 2, ["seat_1", "seat_5"]);
    assert.equal(a, b);
    assert.equal(a.length(), 2);
    assert.is_true(a.includes("seat_1") && a.includes("seat_5"));
    assert.equal(mafia_chat_order("seed:3", 0, ["only"]), ["only"])
}

test "mixed pool balances roles across 12 models and breaks fixed-7 complement lock" {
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
    let plans = plan_mixed_pool("mix1", "mix-seed", pool, 24);
    assert.equal(plans.length(), 24);
    // Deterministic for identical seed.
    assert.equal(plans, plan_mixed_pool("mix1", "mix-seed", pool, 24));
    // Every game has 7 distinct models from the pool.
    let tables: map<string, bool> = {};
    for (let p in plans) {
        let all = p.mafia.concat([p.sheriff, p.doctor]).concat(p.villagers);
        assert.equal(all.length(), 7);
        assert.is_true(
            all.every((m) -> { all.filter((x) -> { x == m }).length() == 1 }),
        );
        tables.set(
            all.map((m) -> { m }).sort_by_key((m) -> { m }).join(","),
            true,
        );
    }
    // Many distinct 7-model tables (not locked to one 7-model subset).
    assert.is_true(tables.keys().length() >= 20);
    // Exact Mafia (4) and Town (10) counts for every model; Sheriff & Doctor balanced near 2 each.
    for (let m in pool) {
        assert.equal(plan_role_count(plans, m, "mafia"), 4);
        assert.equal(
            plan_role_count(plans, m, "sheriff")
                + plan_role_count(plans, m, "doctor")
                + plan_role_count(plans, m, "villager"),
            10,
        );
        let sh = plan_role_count(plans, m, "sheriff");
        let dr = plan_role_count(plans, m, "doctor");
        assert.is_true(sh >= 1 && sh <= 3);
        assert.is_true(dr >= 1 && dr <= 3);
    }
    // Rejects pools smaller than 7 or with duplicates.
    let too_small: GamePlan[] = plan_mixed_pool("x", "s", ["a", "b"], 7) catch (e) {
        baml.errors.InvalidArgument => [],
    };
    assert.equal(too_small.length(), 0)
}
