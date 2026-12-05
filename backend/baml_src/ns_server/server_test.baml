// In-process BAML HTTP server + /join.txt + /desk/ingest + SAP prompt parser E2E tests.

testset "ServerAndDeskE2E" {
    test "SAP parser parses saved AgentTurnOutput reply offline with zero LLM call" {
        let reply = `
            {
                        "action": "Nominate",
                        "target_seat": "P04",
                        "secondary_target": null,
                        "public_message": "P04 claimed Doctor yet missed the Day 1 counter-claim.",
                        "private_message": null,
                        "whisper_target": "P02",
                        "whisper_text": "Back me up on P04.",
                        "last_will_update": "Arthur the Sheriff - N1 P04 SUSPICIOUS",
                        "death_note": null,
                        "memory_update": "P04 is Mafia; P02 looks Town.",
                        "rationale_summary": "Pushing P04 while Town still has voting majority."
                    }
        `;
        let parsed = root.llm
            .DecideMafiaTurn@spec("salem15_v1", "DayNomination", "brief", "{}")
            .parse(reply);
        assert.equal(parsed.action, "Nominate");
        assert.equal(parsed.target_seat, "P04");
        assert.equal(parsed.whisper_target, "P02");
        assert.equal(
            root.llm.parse_action_kind(parsed.action),
            root.core.ActionKind.Nominate,
        )
    }

    test "In-process HTTP server serves /healthz, /join.txt, /api/v1/rulesets, and verifies /desk/ingest hash chain" {
        let srv = baml.http.Server.bind("127.0.0.1:0");
        let addr = srv.addr();
        let token = baml.spawn.CancelToken.new();
        let _bg = spawn with token {
            srv.serve((req) -> { handle_http_request(req) });
        };
        defer { token.cancel() }

        // 1. /healthz
        let r_health = baml.http.fetch(`http://${addr}/healthz`);
        assert.equal(r_health.status_code, 200);
        assert.contains(r_health.text(), "padrino-baml-v2");

        // 2. /join.txt
        let r_join = baml.http.fetch(`http://${addr}/join.txt`);
        assert.equal(r_join.status_code, 200);
        let jtxt = r_join.text();
        assert.contains(jtxt, "JOIN THE PADRINO BENCHMARK");
        assert.contains(jtxt, "salem15_v1");
        assert.contains(jtxt, "OPEN AGENT ARENA");

        // 3. /api/v1/rulesets
        let r_rules = baml.http.fetch(`http://${addr}/api/v1/rulesets`);
        assert.equal(r_rules.status_code, 200);
        let rules_txt = r_rules.text();
        assert.contains(rules_txt, "classic7_v1");
        assert.contains(rules_txt, "salem15_v1");

        // 4. /desk/ingest accepts a valid hash-chained terminal bundle
        let g =
            root.core.run_scripted_fuzz_game("e2e-ingest-1", root.core.CLASSIC7_ID, "e2e-seed-1");
        let valid_body = baml.json.stringify(IngestBundleRequest {
            game_id: g.game_id,
            ruleset_id: g.ruleset_id,
            seed: g.seed,
            tip_hash: g.tip_hash,
            events: g.events,
        });
        let r_ok = baml.http.send(
            baml.http.Request.from_url(`http://${addr}/desk/ingest`)
                .set_method("POST")
                .set_headers({ "content-type": "application/json" })
                .set_body(valid_body),
        );
        assert.equal(r_ok.status_code, 200);
        assert.contains(r_ok.text(), `"ok":true`);

        // 5. /desk/ingest rejects tampered event hash chain
        let tampered_body = valid_body.replace(
            g.tip_hash,
            "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
        );
        let r_bad = baml.http.send(
            baml.http.Request.from_url(`http://${addr}/desk/ingest`)
                .set_method("POST")
                .set_headers({ "content-type": "application/json" })
                .set_body(tampered_body),
        );
        assert.equal(r_bad.status_code, 422);
        assert.contains(r_bad.text(), "hash_chain_mismatch");

        // 6. /internal/execute fails closed when unauthorized or secret is unset
        let r_unauth = baml.http.send(
            baml.http.Request.from_url(`http://${addr}/internal/execute`)
                .set_method("POST")
                .set_headers({ "content-type": "application/json" })
                .set_body(`{"kind":"recompute_ratings"}`),
        );
        assert.equal(r_unauth.status_code, 401);

        // 7. UTC ISO-8601 epoch formatter sanity checks
        assert.equal(unix_secs_to_iso(0), "1970-01-01T00:00:00Z");
        assert.equal(unix_secs_to_iso(1732752000), "2024-11-28T00:00:00Z")
    }
}
