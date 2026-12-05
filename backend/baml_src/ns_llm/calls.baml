// Pure helpers for the failed-call rule. Reason classes: "no_answer", "time_limit", "unusable_answer".

// One seat decision: its attempts in `tries`, outcome of the last one ("ok" or a reason class);
// fallback is true when the engine's fallback action was used. Token counts are the sums of the
// counts the attempts reported (null when none did); latency_ms is the sum over attempts.
class CallRecord {
    seat_id: string,
    phase: string,
    requested_model: string,
    resolved_model: string?,
    attempts: int,
    outcome: string,
    fallback: bool,
    prompt_tokens: int?,
    completion_tokens: int?,
    latency_ms: int,
    prompt_sha256: string?,
    response_sha256: string?,
    tries: CallTry[],
}

class ModelReliability {
    calls: int,
    failed: int,
}

// Reason class of free text (used when the error type is not matched structurally).
function classify_text(text: string) -> string {
    let t = text.to_lower_case();
    let has = (words: string[]) -> bool { words.some((w) -> { t.includes(w) }) };
    if (has(["timeout", "timed out", "time limit", "deadline"])) {
        "time_limit"
    } else if (
        has([
            "parse",
            "invalid response",
            "finish reason",
            "refusal",
            "empty",
            "illegal",
            "not legal",
            "unusable",
        ])
    ) {
        "unusable_answer"
    } else {
        "no_answer"
    }
}

// Reason class of an error a model call raised: typed match first, else its message text.
function classify_call_error(e: unknown) -> string {
    match (e) {
        let _e: baml.errors.Timeout => "time_limit",
        let _e: ai.errors.RateLimited => "no_answer",
        let _e: ai.errors.NetworkFailure => "no_answer",
        let _e: ai.errors.ProviderError => "no_answer",
        let _e: ai.errors.InvalidRequest => "no_answer",
        let _e: ai.errors.ParseFailed => "unusable_answer",
        let _e: ai.errors.InvalidResponse => "unusable_answer",
        let _e: ai.errors.FinishReasonError => "unusable_answer",
        let _e: ai.errors.Refused => "unusable_answer",
        _ => classify_text(e.to_string()),
    }
}

// Provider failures (no answer, or no answer in time) are retried and never become an empty turn:
// owner 2026-12-04, slow or less reliable providers must not be scored down for it.
function is_provider_failure(reason_class: string) -> bool {
    reason_class == "no_answer" || reason_class == "time_limit"
}

// Retries before giving up: 3 for provider failures, 1 for an unusable answer.
function retry_budget(reason_class: string) -> int {
    if (is_provider_failure(reason_class)) {
        3
    } else {
        1
    }
}

// What happens when retries run out: "void" (slot replayed) for provider failures, else "fallback".
function after_retries(reason_class: string) -> string {
    if (is_provider_failure(reason_class)) {
        "void"
    } else {
        "fallback"
    }
}

// Removes one trailing parenthesised effort suffix such as "(xhigh)" and surrounding spaces.
function strip_effort_suffix(name: string) -> string {
    let n = name.trim();
    let open = n.last_index_of("(") ?? 0;
    if (n.ends_with(")") && open > 0) {
        n.slice(0, open).trim()
    } else {
        n
    }
}

function pinned_key(name: string) -> string {
    strip_effort_suffix(name).to_lower_case()
}

// True when the returned model name is the one pinned at the test call (case and a trailing
// effort suffix ignored). No pinned name means no check; a pinned name with no returned name fails.
function matches_pinned(pinned: string?, returned: string?) -> bool {
    if (!pinned) {
        return true;
    }
    returned != null && pinned_key(pinned) == pinned_key(returned)
}

// What the gateway answered for one call: reported values unchanged, null when absent.
class GatewayAnswer {
    text: string,
    model: string?,
    prompt_tokens: int?,
    completion_tokens: int?,
}

// One attempt within a seat decision. outcome is "ok" or a reason class.
class CallTry {
    outcome: string,
    resolved_model: string?,
    prompt_tokens: int?,
    completion_tokens: int?,
    latency_ms: int,
    response_sha256: string?,
}

function answer_meta(text: string, model_src: json, usage_src: json) -> GatewayAnswer {
    GatewayAnswer {
        text: text,
        model: baml.json.path_or<string?>(model_src, ".model", null),
        prompt_tokens: baml.json.path_or<int?>(usage_src, ".usage.prompt_tokens", null),
        completion_tokens: baml.json.path_or<int?>(usage_src, ".usage.completion_tokens", null),
    }
}

function gateway_error(message: string) -> ai.errors.ProviderError {
    ai.errors.ProviderError {
        provider: "gateway",
        message: message,
        error_type: null,
        error_code: null,
        raw_body: null,
        status_code: null,
    }
}

// Reads a chat-completions body. Some gateways answer with SSE even when stream is false:
// the text is the joined deltas, the model the first chunk naming one, usage the last chunk carrying it.
function parse_gateway_body(body: string) -> GatewayAnswer
    throws ai.errors.ProviderError | ai.errors.InvalidResponse
{
    let trimmed = body.trim();
    let is_sse = trimmed.starts_with("data:") || trimmed.includes("\ndata:");
    let chunks: json[] = if (is_sse) {
        trimmed
            .lines()
            .map((l) -> { l.trim() })
            .filter((l) -> { l.starts_with("data:") })
            .map((l) -> { l.slice(5, l.length()).trim() })
            .filter((p) -> { p.length() > 0 && p != "[DONE]" })
            .filter_map((p) -> {
                baml.json.parse(p) catch_all (_) {
                    _ => null,
                }
            })
    } else {
        [
            baml.json.parse(trimmed) catch_all (_) {
                _ => throw ai.errors.InvalidResponse {
                    provider: "gateway",
                    message: "body is not JSON",
                    raw_body: null,
                    status_code: null,
                },
            },
        ]
    };
    if (
        chunks.some((c) -> {
            baml.json.path_or<json>(c, ".error", null) != null
        })
    ) {
        throw gateway_error("gateway reported an error");
    }
    let with_model = chunks.find((c) -> {
        baml.json.path_or<string?>(c, ".model", null) != null
    });
    let with_usage = chunks
        .filter((c) -> {
            baml.json.path_or<json>(c, ".usage", null) != null
        })
        .at(-1);
    let text = if (is_sse) {
        reassemble_sse_content(trimmed)
    } else {
        baml.json.path_or<string>(chunks[0], ".choices[0].message.content", "")
    };
    answer_meta(text, with_model ?? null, with_usage ?? null)
}

// Sum of the counts that were reported; null when none was.
function sum_reported(counts: int?[]) -> int? {
    let reported = counts.filter_map((c) -> { c });
    if (reported.length() == 0) {
        null
    } else {
        reported.reduce((a, b) -> { a + b }, 0)
    }
}

// Calls and failed calls (outcome other than "ok") per requested model.
function reliability(records: CallRecord[]) -> map<string, ModelReliability> {
    let out: map<string, ModelReliability> = {};
    for (let r in records) {
        let prev = out.get(r.requested_model)
            ?? ModelReliability {
                calls: 0,
                failed: 0,
            };
        out.set(r.requested_model, ModelReliability {
            calls: prev.calls + 1,
            failed: prev.failed + if (r.outcome == "ok") { 0 } else { 1 },
        });
    }
    out
}
