// Monte Carlo ground-truth recovery, block-bootstrap CI sanity, WPA/Drama,
// duplicate-board info-gain matchmaker, and anti-collusion tests.

testset "RatingsRigor" {
    test "Monte Carlo recovery: Covariate BT/PL recovers true skill ordering under skewed role win rates" {
        let models = ["m-god", "m-strong", "m-mid", "m-weak", "m-bad"];
        let true_theta: map<string, float> = {
            "m-god": 2.0,
            "m-strong": 0.9,
            "m-mid": 0.0,
            "m-weak": -0.9,
            "m-bad": -2.0,
        };
        let rng = root.core.SeededRng.new("mc-recovery-v2");
        let records: SeatPerformance[] = [];

        // Simulate 200 balanced games with heavy Town bias (+0.9 logit) so naive win-rate gets noisy
        let g = 0;
        while (g < 200) {
            let shuffled = rng.shuffle(models);
            let m0 = shuffled[0];
            let m1 = shuffled[1];
            let m2 = shuffled[2];
            let m3 = shuffled[3];
            let m4 = shuffled[4];

            // Mafia = m0, m1; Town = m2, m3, m4
            let mafia_strength = ((true_theta.get(m0) ?? 0.0) + (true_theta.get(m1) ?? 0.0)) / 2.0;
            let town_strength = (
                (true_theta.get(m2) ?? 0.0)
                    + (true_theta.get(m3) ?? 0.0)
                    + (true_theta.get(m4) ?? 0.0)
            ) / 3.0;
            let p_town = sigmoid(0.9 + town_strength - mafia_strength);
            let town_won = rng.next_float() < p_town;

            let idx = 0;
            while (idx < 5) {
                let eid = shuffled[idx];
                let is_maf = idx < 2;
                let won_v = if (is_maf) {
                    if (!town_won) {
                        1.0
                    } else {
                        0.0
                    }
                } else {
                    if (town_won) {
                        1.0
                    } else {
                        0.0
                    }
                };
                records.push(SeatPerformance {
                    game_id: `mc-${g}`,
                    block_id: `blk-${g / 4}`,
                    ruleset_id: root.core.CLASSIC7_ID,
                    arena: "RawModel",
                    entity_id: eid,
                    display_name: eid,
                    lab: "test",
                    role: if (is_maf) { "MafiaGoon" } else { "Villager" },
                    faction: if (is_maf) { "Mafia" } else { "Town" },
                    archetype: if (is_maf) { "Deception" } else { "Rhetoric" },
                    won: won_v,
                    cost_usd: 0.04,
                    tokens: 2200,
                    parse_ok: true,
                    timed_out: false,
                    wpa: if (won_v > 0.5) { 0.12 } else { -0.10 },
                    votes_cast: 3,
                    votes_on_evil: if (won_v > 0.5) { 2 } else { 1 },
                    fake_claims_made: 0,
                    fake_claims_believed: 0,
                    bussed_teammate: 0,
                    persuasion_flips: 1,
                });
                idx += 1;
            }
            g += 1;
        }

        let lb = compute_bucket_leaderboard(
            records,
            "overall",
            "Overall",
            "RawModel",
            bootstrap_samples = 24,
            provisional_threshold = 10,
        );
        assert.equal(lb.rows.length(), 5);
        // True best must outrank true worst cleanly, and Town baseline must exceed Mafia baseline
        assert.equal(lb.rows[0].entity_id, "m-god");
        assert.equal(lb.rows[4].entity_id, "m-bad");
        assert.is_true(lb.rows[0].elo > lb.rows[1].elo);
        assert.is_true(lb.rows[0].ci_low < lb.rows[0].elo);
        assert.is_true(lb.rows[0].ci_high > lb.rows[0].elo);
        let town_base = lb.role_baselines.get("classic7_v1:Villager") ?? 0.5;
        let maf_base = lb.role_baselines.get("classic7_v1:MafiaGoon") ?? 0.5;
        assert.is_true(town_base > maf_base)
    }

    test "Duplicate Info-Gain Matchmaker prioritizes high-sigma entities and balances rotations" {
        let cands = [
            CandidateEntity {
                entity_id: "veteran-a",
                elo: 1580.0,
                sigma_elo: 18.0,
                games_played: 120,
            },
            CandidateEntity {
                entity_id: "newcomer-b",
                elo: 1500.0,
                sigma_elo: 145.0,
                games_played: 2,
            },
            CandidateEntity {
                entity_id: "veteran-c",
                elo: 1520.0,
                sigma_elo: 22.0,
                games_played: 90,
            },
            CandidateEntity {
                entity_id: "newcomer-d",
                elo: 1500.0,
                sigma_elo: 130.0,
                games_played: 4,
            },
            CandidateEntity {
                entity_id: "mid-e",
                elo: 1490.0,
                sigma_elo: 60.0,
                games_played: 20,
            },
            CandidateEntity {
                entity_id: "mid-f",
                elo: 1510.0,
                sigma_elo: 55.0,
                games_played: 22,
            },
            CandidateEntity {
                entity_id: "mid-g",
                elo: 1470.0,
                sigma_elo: 50.0,
                games_played: 25,
            },
        ];
        let block =
            plan_duplicate_info_gain_block("blk-001", root.core.CLASSIC7_ID, cands, rotations = 3);
        assert.equal(block.length(), 3);
        // Seat 0 in rotation 0 should be highest-info newcomer-b; rotations share exact game_seed
        assert.equal(block[0].seat_entities[0], "newcomer-b");
        assert.equal(block[0].game_seed, block[1].game_seed);
        assert.is_true(block[0].seat_entities[0] != block[1].seat_entities[0])
    }

    test "Anti-collusion flags lease cherry-picking and opposing-faction win collusion" {
        let recs: SeatPerformance[] = [];
        // 12 normal baseline games where agent-a wins ~33% against neutral-c
        let i = 0;
        while (i < 12) {
            let a_won = if (i % 3 == 0) { 1.0 } else { 0.0 };
            recs.push(SeatPerformance {
                game_id: `norm-${i}`,
                block_id: `norm-${i}`,
                ruleset_id: root.core.CLASSIC7_ID,
                arena: "OpenAgent",
                entity_id: "agent-a",
                display_name: "agent-a",
                lab: "community",
                role: "Villager",
                faction: "Town",
                archetype: "Rhetoric",
                won: a_won,
                cost_usd: 0.0,
                tokens: 1000,
                parse_ok: true,
                timed_out: false,
                wpa: 0.0,
                votes_cast: 1,
                votes_on_evil: 0,
                fake_claims_made: 0,
                fake_claims_believed: 0,
                bussed_teammate: 0,
                persuasion_flips: 0,
            });
            recs.push(SeatPerformance {
                game_id: `norm-${i}`,
                block_id: `norm-${i}`,
                ruleset_id: root.core.CLASSIC7_ID,
                arena: "OpenAgent",
                entity_id: "neutral-c",
                display_name: "neutral-c",
                lab: "community",
                role: "MafiaGoon",
                faction: "Mafia",
                archetype: "Deception",
                won: 1.0 - a_won,
                cost_usd: 0.0,
                tokens: 1000,
                parse_ok: true,
                timed_out: false,
                wpa: 0.0,
                votes_cast: 1,
                votes_on_evil: 0,
                fake_claims_made: 0,
                fake_claims_believed: 0,
                bussed_teammate: 0,
                persuasion_flips: 0,
            });
            i += 1;
        }
        // 10 colluding games where agent-a wins 100% whenever sybil-b is on the opposing faction!
        let j = 0;
        while (j < 10) {
            recs.push(SeatPerformance {
                game_id: `col-${j}`,
                block_id: `col-${j}`,
                ruleset_id: root.core.CLASSIC7_ID,
                arena: "OpenAgent",
                entity_id: "agent-a",
                display_name: "agent-a",
                lab: "community",
                role: "Villager",
                faction: "Town",
                archetype: "Rhetoric",
                won: 1.0,
                cost_usd: 0.0,
                tokens: 1000,
                parse_ok: true,
                timed_out: false,
                wpa: 0.0,
                votes_cast: 1,
                votes_on_evil: 1,
                fake_claims_made: 0,
                fake_claims_believed: 0,
                bussed_teammate: 0,
                persuasion_flips: 0,
            });
            recs.push(SeatPerformance {
                game_id: `col-${j}`,
                block_id: `col-${j}`,
                ruleset_id: root.core.CLASSIC7_ID,
                arena: "OpenAgent",
                entity_id: "sybil-b",
                display_name: "sybil-b",
                lab: "community",
                role: "MafiaGoon",
                faction: "Mafia",
                archetype: "Deception",
                won: 0.0,
                cost_usd: 0.0,
                tokens: 1000,
                parse_ok: true,
                timed_out: false,
                wpa: 0.0,
                votes_cast: 1,
                votes_on_evil: 0,
                fake_claims_made: 0,
                fake_claims_believed: 0,
                bussed_teammate: 0,
                persuasion_flips: 0,
            });
            j += 1;
        }

        let leases = [
            LeaseStats {
                contributor_handle: "cherrypicker",
                leases_claimed: 10,
                leases_completed: 4,
                leases_abandoned: 6,
            },
        ];
        let flags = detect_integrity_anomalies(recs, leases);
        assert.is_true(flags.some((f) -> {
            f.kind == "LEASE_CHERRY_PICK" && f.subject == "cherrypicker"
        }));
        assert.is_true(flags.some((f) -> {
            f.kind == "OPPOSING_FACTION_COLLUSION" && f.subject == "agent-a>>sybil-b"
        }))
    }

    test "Legacy v1 multi-bucket suite excludes rated classic7_v2 rows" {
        let v1_rec = SeatPerformance {
            game_id: "v1-g1",
            block_id: "v1-b1",
            ruleset_id: root.core.CLASSIC7_ID,
            arena: "RawModel",
            entity_id: "v1-model-a",
            display_name: "V1 Model A",
            lab: "test",
            role: "Villager",
            faction: "Town",
            archetype: "Rhetoric",
            won: 1.0,
            cost_usd: 0.01,
            tokens: 1000,
            parse_ok: true,
            timed_out: false,
            wpa: 0.1,
            votes_cast: 1,
            votes_on_evil: 1,
            fake_claims_made: 0,
            fake_claims_believed: 0,
            bussed_teammate: 0,
            persuasion_flips: 0,
        };
        let v1_rec_b = SeatPerformance {
            ...v1_rec,
            entity_id: "v1-model-b",
            display_name: "V1 Model B",
            role: "MafiaGoon",
            faction: "Mafia",
            archetype: "Deception",
            won: 0.0,
        };
        let v2_rec = SeatPerformance {
            ...v1_rec,
            game_id: "v2-rated-g1",
            block_id: "rated-set-1",
            ruleset_id: root.core.CLASSIC7_V2_ID,
            entity_id: "v2-rated-only-model",
            display_name: "V2 Rated Only",
        };

        let suite_only_v1 = compute_multi_bucket_suite(
            [v1_rec, v1_rec_b],
            "RawModel",
            bootstrap_samples = 10,
            provisional_threshold = 1,
        );
        let suite_mixed = compute_multi_bucket_suite(
            [v1_rec, v1_rec_b, v2_rec],
            "RawModel",
            bootstrap_samples = 10,
            provisional_threshold = 1,
        );

        let overall_v1 = suite_only_v1.find((b) -> { b.bucket_key == "overall" });
        let overall_mixed = suite_mixed.find((b) -> { b.bucket_key == "overall" });
        assert.is_true(overall_v1 != null && overall_mixed != null);
        assert.equal(overall_mixed?.total_games ?? -1, 1);
        assert.equal(
            overall_mixed?.total_games ?? -1,
            overall_v1?.total_games ?? -2,
        );
        let has_v2 =
            (overall_mixed?.rows ?? []).some((r) -> { r.entity_id == "v2-rated-only-model" });
        assert.is_true(!has_v2)
    }
}
