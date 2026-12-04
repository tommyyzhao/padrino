function reason_of(e: unknown) -> string {
    classify_call_error(e)
}

test "classify maps errors to three classes" {
    assert.equal(
        reason_of(baml.errors.Timeout {
            message: "slow",
            duration: null,
            timeout_type: "total",
        }),
        "time_limit",
    );
    assert.equal(
        reason_of(ai.errors.RateLimited {
            provider: "p",
            retry_after_ms: null,
            status_code: 429,
            raw_body: null,
        }),
        "no_answer",
    );
    assert.equal(
        reason_of(ai.errors.NetworkFailure {
            provider: "p",
            detail: "reset",
            status_code: null,
            raw_body: null,
        }),
        "no_answer",
    );
    assert.equal(
        reason_of(ai.errors.ProviderError {
            provider: "p",
            message: "boom",
            error_type: null,
            error_code: null,
            raw_body: null,
            status_code: 500,
        }),
        "no_answer",
    );
    assert.equal(
        reason_of(ai.errors.InvalidRequest {
            provider: "p",
            status_code: 401,
            detail: "bad key",
            raw_body: null,
        }),
        "no_answer",
    );
    assert.equal(
        reason_of(ai.errors.ParseFailed {
            provider: "p",
            raw_output: "x",
            message: null,
        }),
        "unusable_answer",
    );
    assert.equal(
        reason_of(ai.errors.InvalidResponse {
            provider: "p",
            message: "bad envelope",
            raw_body: null,
            status_code: 200,
        }),
        "unusable_answer",
    );
    assert.equal(
        reason_of(ai.errors.FinishReasonError {
            provider: "p",
            finish_reason: ai.content.StopReason.MaxTokens,
            raw_output: "",
        }),
        "unusable_answer",
    );
    assert.equal(
        reason_of(ai.errors.Refused {
            provider: "p",
            reason: "policy",
            raw_body: null,
        }),
        "unusable_answer",
    )
}

test "classify falls back to message text for unmatched errors" {
    assert.equal(
        reason_of(baml.errors.Io {
            message: "request timed out after 75s",
        }),
        "time_limit",
    );
    assert.equal(
        reason_of(baml.errors.InvalidArgument {
            message: "empty text",
        }),
        "unusable_answer",
    );
    assert.equal(
        reason_of(baml.errors.InvalidArgument {
            message: "illegal action Guilty",
        }),
        "unusable_answer",
    );
    assert.equal(
        reason_of(baml.errors.Io {
            message: "connection refused",
        }),
        "no_answer",
    )
}

test "classify_text covers sign-in and quota text" {
    assert.equal(
        classify_text("401 Unauthorized: sign in required"),
        "no_answer",
    );
    assert.equal(classify_text("quota exceeded"), "no_answer");
    assert.equal(classify_text("deadline exceeded"), "time_limit");
    assert.equal(
        classify_text("model returned empty text"),
        "unusable_answer",
    );
    assert.equal(classify_text("could not parse JSON"), "unusable_answer")
}

test "retry budget" {
    assert.equal(retry_budget("no_answer"), 3);
    assert.equal(retry_budget("time_limit"), 3);
    assert.equal(retry_budget("unusable_answer"), 1);
    assert.equal(after_retries("no_answer"), "void");
    assert.equal(after_retries("time_limit"), "void");
    assert.equal(after_retries("unusable_answer"), "fallback")
}

test "strip_effort_suffix" {
    assert.equal(strip_effort_suffix("muse-ember-1.0(max)"), "muse-ember-1.0");
    assert.equal(strip_effort_suffix("gpt-6.1-sol(xhigh)"), "gpt-6.1-sol");
    assert.equal(strip_effort_suffix("glm-5.3-flash(high)"), "glm-5.3-flash");
    assert.equal(strip_effort_suffix("plain-model"), "plain-model");
    assert.equal(strip_effort_suffix("name (high)"), "name");
    assert.equal(strip_effort_suffix("mid(x)dle"), "mid(x)dle")
}

test "matches_pinned compares against the name pinned at the test call" {
    // Cline Pass answers as a route name that never equals the slug.
    assert.is_true(matches_pinned(
        "vmc/cw-glm-53-flash-fallbacks",
        "vmc/cw-glm-53-flash-fallbacks",
    ));
    assert.is_true(
        !matches_pinned(
            "vmc/cw-glm-53-flash-fallbacks",
            "clinepass/cline-pass/glm-5.3-flash",
        ),
    );
    assert.is_true(matches_pinned("muse-ember-1.0", "Muse-Ember-1.0(max)"));
    assert.is_true(matches_pinned("gpt-oss-120b(xhigh)", "GPT-OSS-120B"));
    assert.is_true(!matches_pinned("muse-ember-1.0", "MiniMax-M3.1-Flash"));
    assert.is_true(!matches_pinned("muse-ember-1.0", null));
    assert.is_true(matches_pinned(null, "anything"));
    assert.is_true(matches_pinned("", null))
}

test "parse_gateway_body reads JSON and SSE bodies unchanged" {
    let plain = parse_gateway_body(
        `{"model":"m-1","choices":[{"message":{"content":"hi"}}],"usage":{"prompt_tokens":2049,"completion_tokens":7}}`,
    );
    assert.equal(plain.text, "hi");
    assert.equal(plain.model, "m-1");
    assert.equal(plain.prompt_tokens, 2049);
    assert.equal(plain.completion_tokens, 7);
    let no_usage = parse_gateway_body(`{"choices":[{"message":{"content":"x"}}]}`);
    assert.equal(no_usage.model, null);
    assert.equal(no_usage.prompt_tokens, null);
    assert.equal(no_usage.completion_tokens, null);
    let sse = parse_gateway_body(`
        data: {"model":"m-2","choices":[{"delta":{"content":"he"}}]}

        data: {"model":"m-2","choices":[{"delta":{"content":"llo"}}]}

        data: {"choices":[],"usage":{"prompt_tokens":15,"completion_tokens":3}}

        data: [DONE]
    `);
    assert.equal(sse.text, "hello");
    assert.equal(sse.model, "m-2");
    assert.equal(sse.prompt_tokens, 15);
    assert.equal(sse.completion_tokens, 3);
    let err = parse_gateway_body(`{"error":{"message":"quota"}}`) catch (e) {
        ai.errors.ProviderError => null,
    };
    assert.equal(err, null);
    let junk = parse_gateway_body("<html>") catch (e) {
        ai.errors.InvalidResponse => null,
    };
    assert.equal(junk, null)
}

test "sum_reported keeps null when nothing was reported" {
    assert.equal(sum_reported([null, null]), null);
    assert.equal(sum_reported([3, null, 4]), 7)
}

test "reliability aggregates per model" {
    let recs = [
        call_record("m1", "ok", false),
        call_record("m1", "no_answer", false),
        call_record("m1", "unusable_answer", true),
        call_record("m2", "ok", false),
    ];
    let r = reliability(recs);
    assert.equal(r.get("m1")?.calls, 3);
    assert.equal(r.get("m1")?.failed, 2);
    assert.equal(r.get("m2")?.calls, 1);
    assert.equal(r.get("m2")?.failed, 0);
    assert.equal(r.get("m3"), null)
}

function call_record(model: string, outcome: string, fallback: bool) -> CallRecord {
    CallRecord {
        seat_id: "seat_0",
        phase: "DayDiscussion",
        requested_model: model,
        resolved_model: model,
        attempts: 1,
        outcome: outcome,
        fallback: fallback,
        prompt_tokens: null,
        completion_tokens: null,
        latency_ms: 10,
        tries: [],
    }
}
