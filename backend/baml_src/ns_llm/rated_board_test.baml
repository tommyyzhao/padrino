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

        // Canonicalization merges contributor tiers & release aliases while separating thinking levels.
        assert.equal(
            canonical_model_slug("muse/muse-spark-1.3-contributor(low)"),
            "muse/muse-spark-1.3(low)",
        );
        assert.equal(
            canonical_model_slug("muse/muse-spark-1.3-contributor(high)"),
            "muse/muse-spark-1.3(high)",
        );
        assert.equal(
            canonical_model_slug("muse/muse-wonder-1.0-contributor(low)"),
            "muse/muse-wonder-1.0(low)",
        );
        assert.equal(
            canonical_model_slug("mistral/mistral-medium-latest(high)"),
            "mistral/mistral-medium-3-5(high)",
        );
        assert.equal(
            canonical_model_slug("mistral/mistral-medium-3-5"),
            "mistral/mistral-medium-3-5",
        );
        assert.equal(
            canonical_model_slug("mistral/deepseek-v4-1-flash-1017(low)"),
            "ocg/deepseek-v4.1-flash(low)",
        );
        assert.equal(
            model_visual_meta("clinepass/cline-pass/deepseek-v4-pro(low)").display_label,
            "DeepSeek V4 Pro (low)",
        );
        assert.equal(
            model_visual_meta("clinepass/cline-pass/qwen3.8-max(low)").display_label,
            "Qwen 3.8 Max (low)",
        );
        assert.equal(
            model_list_pricing("clinepass/cline-pass/kimi-k3.1-pro(low)")?.output_per_million,
            10.00,
        );
        let wonder = model_visual_meta("muse/muse-wonder-1.0-contributor(low)");
        assert.equal([wonder.display_label, wonder.lab], [
            "Muse Wonder 1.0 (low)",
            "meta",
        ]);
        let wonder_p = model_list_pricing("muse/muse-wonder-1.0-contributor(low)");
        assert.equal(
            [wonder_p?.input_per_million, wonder_p?.output_per_million],
            [4.00, 20.00],
        );
        let mml = model_visual_meta("mistral/mistral-medium-latest(high)");
        assert.equal([mml.display_label, mml.lab], [
            "Mistral Medium 3.5 (high)",
            "mistral",
        ]);
        let mml_p = model_list_pricing("mistral/mistral-medium-latest(high)");
        assert.equal([mml_p?.input_per_million, mml_p?.output_per_million], [
            1.50,
            7.50,
        ]);
    }

    test "contributor tier merges into base model Elo while thinking levels stay separate" {
        let out_a = rated_tmp_dir("canon-a");
        let out_b = rated_tmp_dir("canon-b");
        defer {
            baml.fs.remove_dir_all(out_a) catch_all (_) {
                _ => null,
            };
            baml.fs.remove_dir_all(out_b) catch_all (_) {
                _ => null,
            }
        }
        let lineup_a = [
            "muse/muse-spark-1.3(low)",
            "muse/muse-wonder-1.0(low)",
            "mistral/mistral-large-4(low)",
            "mistral/mistral-large-4(high)",
            "mistral/zai-glm-5-3-flash(low)",
            "mistral/zai-glm-5-3-flash(high)",
            "mistral/mistral-medium-3-5",
        ];
        let lineup_b = [
            "muse/muse-spark-1.3-contributor(low)",
            "muse/muse-wonder-1.0-contributor(low)",
            "mistral/mistral-large-4(low)",
            "mistral/mistral-large-4(high)",
            "mistral/zai-glm-5-3-flash(low)",
            "mistral/zai-glm-5-3-flash(high)",
            "mistral/mistral-medium-latest(high)",
        ];
        let gw = Gateway {
            url: "http://fake.invalid/v1",
            key: TEST_KEY,
            time_limit_s: V2_CALL_TIME_LIMIT_SECONDS,
            transport: fake_transport(TEST_KEY, ""),
        };
        preflight_with(out_a, lineup_a, gw);
        plan_set_file(out_a, "ca", "canon-a", lineup_a.join(","));
        run_block_with(
            out_a,
            "rated",
            gateway_caller(gw),
            retry_waits_ms = NO_WAITS,
        );
        preflight_with(out_b, lineup_b, gw);
        plan_set_file(out_b, "cb", "canon-b", lineup_b.join(","));
        run_block_with(
            out_b,
            "rated",
            gateway_caller(gw),
            retry_waits_ms = NO_WAITS,
        );
        let board = build_rated_board(
            [load_rated_set(out_a), load_rated_set(out_b)],
            "2026-12-07T00:00:00Z",
            "canon-seed",
        );
        // 6 shared canonical models (42 games each) + medium-3-5 (21G) + medium-3-5(high) (21G) = 8 rows.
        assert.equal(board.rows.length(), 8);
        let spark = board.rows.find((r) -> { r.entity_id == "muse/muse-spark-1.3(low)" });
        assert.equal(spark?.games, 42);
        let wonder = board.rows.find((r) -> { r.entity_id == "muse/muse-wonder-1.0(low)" });
        assert.equal(wonder?.games, 42);
        let med_base = board.rows.find((r) -> { r.entity_id == "mistral/mistral-medium-3-5" });
        let med_high =
            board.rows.find((r) -> { r.entity_id == "mistral/mistral-medium-3-5(high)" });
        assert.equal(med_base?.games, 21);
        assert.equal(med_high?.games, 21);
        let ml4_low = board.rows.find((r) -> { r.entity_id == "mistral/mistral-large-4(low)" });
        let ml4_high = board.rows.find((r) -> { r.entity_id == "mistral/mistral-large-4(high)" });
        assert.equal(ml4_low?.games, 42);
        assert.equal(ml4_high?.games, 42);
        let pub = publish_game(
            read_game(`${out_b}/rated/cb-rated-g0-a1.json`) ?? throw "missing cb g0",
            "2026-12-07T00:00:00Z",
        );
        assert.is_true(
            pub.performances.some((p) -> { p.entity_id == "muse/muse-spark-1.3(low)" }),
        );
        assert.is_true(
            !pub.performances.some((p) -> { p.entity_id.includes("-contributor") }),
        )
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
