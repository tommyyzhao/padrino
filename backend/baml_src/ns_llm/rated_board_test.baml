// Offline tests for the rated set plan, the leaderboard file and the dry-run publish.
// Games are played by the scripted fake gateway of v2_runner_test.baml; no network call.

class TimelineFile {
    timeline: root.core.TheaterTimeline,
}

function rated_tmp_dir(name: string) -> string {
    let tmp = (baml.env.get("TMPDIR") ?? "/tmp")
        .trim_end()
        .replace_all("//", "/");
    `${tmp}/padrino-rated-${name}-${baml.time.Instant.now().to_timestamp_nanoseconds()}`
}

// Preflight and the rated plan in `out`; the first attempt of slot 0 voids (no answer).
function rated_fixture(out: string) -> Gateway {
    let gw = Gateway {
        url: "http://fake.invalid/v1",
        key: TEST_KEY,
        time_limit_s: V2_CALL_TIME_LIMIT_SECONDS,
        transport: fake_transport(TEST_KEY, "-g0-a1"),
    };
    preflight_with(out, TEST_MODELS, gw);
    plan_set_file(out, "t", "rated-seed", TEST_MODELS.join(","));
    gw
}

function sorted_pair(xs: string[]) -> string {
    xs.map((x) -> { x }).sort_by_key((x) -> { x }).join("+")
}

testset "RatedBoard" {
    test "rated plan: 21 games, distinct seeds, every Mafia pair once, challenges off" {
        let out = rated_tmp_dir("plan");
        defer {
            baml.fs.remove_dir_all(out) catch_all (_) {
                _ => null,
            }
        }
        assert.contains(
            plan_set_file(out, "s1", "seed", TEST_MODELS.join(","), time_limit_s = 90),
            "21 games",
        );
        let plan = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/rated/plan.json`));
        assert.equal(plan.arm, "rated");
        assert.is_true(!plan.challenges);
        assert.equal(plan.time_limit_s, 90);
        assert.equal(plan.local_url, null);
        assert.equal(
            plan.protocol_version,
            protocol_version(root.core.CLASSIC7_V2_ID, false, 90),
        );
        assert.equal(plan.games.length(), 21);
        let seeds: map<string, bool> = {};
        let pairs: map<string, bool> = {};
        for (let gp in plan.games) {
            seeds.set(gp.seed, true);
            pairs.set(sorted_pair(gp.mafia), true);
        }
        assert.equal(seeds.keys().length(), 21);
        assert.equal(pairs.keys().length(), 21);
        assert.equal(slot_game_id("s1", plan.arm, 3, 1), "s1-rated-g3-a1");

        // Explicit local_url is persisted in the rated plan file for run_block verification.
        plan_set_file(
            out,
            "s1",
            "seed",
            TEST_MODELS.join(","),
            time_limit_s = 90,
            local_url = "http://127.0.0.1:11434/v1",
        );
        let local_plan = baml.json.decode<BlockPlanFile>(baml.fs.read(`${out}/rated/plan.json`));
        assert.equal(local_plan.local_url, "http://127.0.0.1:11434/v1")
    }

    test "house labels for the pilot lineup" {
        let want = [
            [
                "clinepass/cline-pass/glm-5.3-flash",
                "GLM 5.3 Flash",
                "zhipu",
            ],
            [
                "clinepass/cline-pass/deepseek-v4.1-flash-1017",
                "DeepSeek V4.1 Flash",
                "deepseek",
            ],
            ["cerebras/gpt-oss-120b", "GPT-OSS 120B", "openai"],
            ["muse/muse-spark-1.3", "Muse Spark 1.3", "meta"],
            ["gemini/gemini-4-hydrogen", "Gemini 4 Hydrogen", "google"],
            [
                "minimax/MiniMax-M3.1-Flash",
                "MiniMax M3.1 Flash",
                "minimax",
            ],
            ["muse/muse-ember-1.0", "Muse Ember 1.0", "meta"],
            [
                "mistral/mistral-medium-3-5",
                "Mistral Medium 3.5",
                "mistral",
            ],
        ];
        for (let w in want) {
            let m = model_visual_meta(w[0]);
            assert.equal([m.display_label, m.lab], [w[1], w[2]]);
        }
        // The thinking level is part of the label; unknown slugs keep the raw name.
        assert.equal(
            model_visual_meta("mistral/zai-glm-5-3-flash(high)").display_label,
            "GLM 5.3 Flash (high)",
        );
        assert.equal(
            model_visual_meta("kr/claude-haiku-5.5-thinking(high)").display_label,
            "Claude Haiku 5.5 (high)",
        );
        assert.equal(
            model_visual_meta("x/unknown(high)").display_label,
            "unknown(high)",
        );
        let ergo = model_visual_meta("kr/amazon-ergo-thinking(low)");
        assert.equal([ergo.display_label, ergo.lab], [
            "Amazon Ergo (low)",
            "amazon",
        ]);
        let ml4 = model_visual_meta("mistral/mistral-large-4(low)");
        assert.equal([ml4.display_label, ml4.lab], [
            "Mistral Large 4 (low)",
            "mistral",
        ]);
        let glm = model_visual_meta("mistral/zai-glm-5-3(low)");
        assert.equal([glm.display_label, glm.lab], ["GLM 5.3 (low)", "zhipu"]);
        let ds_p = model_list_pricing("ocg/deepseek-v4.1-flash(low)");
        assert.equal([ds_p?.input_per_million, ds_p?.output_per_million], [
            0.15,
            0.60,
        ]);
        let glm_p = model_list_pricing("mistral/zai-glm-5-3(low)");
        assert.equal([glm_p?.input_per_million, glm_p?.output_per_million], [
            1.40,
            4.40,
        ]);
        let glmf_p = model_list_pricing("mistral/zai-glm-5-3-flash(low)");
        assert.equal([glmf_p?.input_per_million, glmf_p?.output_per_million], [
            0.15,
            0.50,
        ]);
        assert.is_true(model_list_pricing("local/gemma-4-12b-q4") == null);
        assert.is_true(model_list_pricing("unknown/foo") == null);
    }

    test "set end to end: in progress, complete board, draw, void replay, dry-run publish" {
        let out = rated_tmp_dir("set");
        defer {
            baml.fs.remove_dir_all(out) catch_all (_) {
                _ => null,
            }
        }
        let caller = gateway_caller(rated_fixture(out));

        //# 20 of 21 slots: no rows, 20 in progress, the void attempt listed
        run_block_with(
            out,
            "rated",
            caller,
            max_games = 20,
            retry_waits_ms = NO_WAITS,
        );
        assert.contains(
            rated_leaderboard_file(out, "2026-12-03T00:00:00Z"),
            "NO complete set",
        );
        let partial = baml.json.decode<RatedBoard>(baml.fs.read(`${out}/leaderboard.json`));
        assert.equal(partial.rows.length(), 0);
        assert.equal(partial.sets_complete, 0);
        assert.equal(partial.total_games, 0);
        assert.equal(partial.games_in_progress, 20);
        assert.equal(partial.void_games, [
            VoidGame {
                game_id: "t-rated-g0-a1",
                reason_class: "no_answer",
            },
        ]);

        //# 21 of 21: 7 rows, role counts, wins add up to the outcomes, sorted by Elo
        run_block_with(out, "rated", caller, retry_waits_ms = NO_WAITS);
        rated_leaderboard_file(out, "2026-12-03T01:00:00Z");
        let board = baml.json.decode<RatedBoard>(baml.fs.read(`${out}/leaderboard.json`));
        assert.equal(board.sets_complete, 1);
        assert.equal(board.total_games, 21);
        assert.equal(board.games_in_progress, 0);
        assert.equal(board.bar_method, "formula");
        assert.equal(board.bucket_key, "rated:classic7_v2");
        assert.equal(board.void_games.length(), 1);
        assert.equal(board.rows.length(), 7);
        assert.is_true(board.rows.every((r) -> {
            r.games == 21 && r.mafia_games == 6 && r.town_games == 15 && r.calls > 0
        }));
        let set = load_rated_set(out);
        let counted = counted_games(set);
        assert.equal(counted.length(), 21);
        // The void slot counts once, through its replay.
        assert.equal(
            counted.filter((g) -> { g.game_index == 0 }).map((g) -> {
                g.game_id
            }),
            ["t-rated-g0-a2"],
        );
        let n = (w: string) -> int {
            counted
                .filter((g) -> { g.outcome?.winner_faction == w })
                .length()
        };
        let sum = (f: (RatedRow) -> int throws never) -> int {
            board.rows.reduce((a, r) -> { a + f(r) }, 0)
        };
        assert.equal(sum((r) -> { r.town_wins }), 5 * n("TOWN"));
        assert.equal(sum((r) -> { r.mafia_wins }), 2 * n("MAFIA"));
        assert.equal(sum((r) -> { r.draws }), 7 * n("DRAW"));
        assert.equal(
            sum((r) -> { r.calls }),
            counted.reduce((a, g) -> { a + g.calls.length() }, 0),
        );
        let elos = board.rows.map((r) -> { r.elo });
        assert.equal(elos.map((e) -> { e }).sort_by_key((e) -> { 0.0 - e }), elos);
        assert.equal(board.rows[0].lab, "community");

        //# A draw adds to draws and to neither win column
        let first = counted[0];
        let towns_before = n("TOWN");
        let mafias_before = n("MAFIA");
        first.outcome = root.core.GameOutcome {
            winner_faction: "DRAW",
            winning_seats: [],
            reason: "MAX_DAYS_REACHED",
            jester_winner_seat: null,
        };
        let drawn = build_rated_board([set], "x", "rated-v1");
        let dsum = (f: (RatedRow) -> int throws never) -> int {
            drawn.rows.reduce((a, r) -> { a + f(r) }, 0)
        };
        assert.equal(dsum((r) -> { r.draws }), 7 * n("DRAW"));
        assert.equal(dsum((r) -> { r.town_wins }), 5 * n("TOWN"));
        assert.equal(dsum((r) -> { r.mafia_wins }), 2 * n("MAFIA"));
        assert.equal(n("TOWN") + n("MAFIA"), towns_before + mafias_before - 1);

        //# Dry-run publish: 21 bundles and timelines, rows file, no key, void not published
        assert.contains(publish_set(out, "2026-12-03T02:00:00Z"), "nothing sent");
        let preview = `${out}/publish-preview`;
        let bundles = baml.fs.read_dir(`${preview}/bundles`).map((e) -> {
            e.name
        });
        let timelines = baml.fs.read_dir(`${preview}/timelines`).map((e) -> {
            e.name
        });
        assert.equal(bundles.length(), 21);
        assert.equal(timelines.length(), 21);
        assert.is_true(!bundles.includes("t-rated-g0-a1.json"));
        assert.is_true(bundles.includes("t-rated-g0-a2.json"));
        let rows = baml.json.decode<PublishRows>(baml.fs.read(`${preview}/rows.json`));
        assert.equal(rows.games.length(), 21);
        assert.equal(rows.seat_performances.length(), 147);
        assert.is_true(rows.games.every((g) -> {
            g.block_id == "t" && g.arena == "RawModel" && g.status == "COMPLETED"
        }));
        assert.equal(rows.rating_snapshot.bucket_key, "rated:classic7_v2");
        assert.equal(rows.rating_snapshot.total_games, 21);
        assert.equal(
            rows.rating_snapshot.payload_json,
            baml.fs.read(`${out}/leaderboard.json`),
        );
        assert.is_true(rows.seat_performances.every((p) -> {
            p.tokens >= 0 && p.cost_usd == 0.0 && p.votes_cast == 0 && !p.timed_out
        }));
        assert.is_true(
            rows.seat_performances.reduce((a, p) -> { a + p.tokens }, 0) > 0,
        );
        let tl =
            baml.json.decode<TimelineFile>(baml.fs.read(`${preview}/timelines/${timelines[0]}`));
        let kinds = tl.timeline.beats.map((b) -> { b.kind });
        assert.is_true(!kinds.includes("challenge") && !kinds.includes("reply"));
        let files = bundles
            .map((f) -> { `bundles/${f}` })
            .concat(timelines.map((f) -> { `timelines/${f}` }))
            .concat(["rows.json"]);
        for (let f in files) {
            assert.is_true(!baml.fs.read(`${preview}/${f}`).includes(TEST_KEY));
        }

        //# A tampered chain is refused
        let g = read_game(`${out}/rated/t-rated-g1-a1.json`) ?? throw "missing g1";
        g.events[5].data.set("text", "edited after the fact");
        let refused = publish_game(g, "now").summary.game_id catch_all (e) {
            _ => `${e}`,
        };
        assert.contains(refused, "hash chain does not verify")
    }
}
