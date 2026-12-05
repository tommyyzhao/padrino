// Canonical JSON serialization and SHA-256 event hash chain.
// event_hash = sha256(prev_event_hash + canonical_json(event_without_hash_or_timestamp))

const GENESIS_HASH = "0000000000000000000000000000000000000000000000000000000000000000";

function sha256_hex(text: string) -> string throws never {
    let h = baml.crypto.Sha256.new();
    h.update(text.to_utf8());
    h.finish().to_hex()
}

function escape_json_str(s: string) -> string throws never {
    // Use RFC 8259 JSON string escaping (matching JS JSON.stringify on all C0 control chars).
    baml.json.stringify(s) catch_all (_) {
        _ => {
            let out = s
                .replace_all("\\", "\\\\")
                .replace_all("\"", "\\\"")
                .replace_all("\n", "\\n")
                .replace_all("\r", "\\r")
                .replace_all("\t", "\\t");
            `"${out}"`
        },
    }
}

function canonical_string_map(m: map<string, string>) -> string throws never {
    let sorted_keys = m.keys().sort_by_key((k) -> { k });
    let parts = sorted_keys.map((k) -> {
        let v = m.get(k) ?? "";
        `${escape_json_str(k)}:${escape_json_str(v)}`
    });
    `{${parts.join(",")}}`
}

function canonical_nullable_str(v: string?) -> string throws never {
    if (v != null) {
        escape_json_str(v)
    } else {
        "null"
    }
}

// Canonical UTF-8 JSON with sorted keys and zero insignificant whitespace.
// Excludes prev_event_hash, event_hash, and any wall-clock server timestamps.
function canonical_event_json(
    sequence: int,
    day: int,
    phase: PhaseKind,
    event_type: string,
    visibility: EventVisibility,
    actor_seat: string?,
    target_seat: string?,
    data: map<string, string>,
) -> string throws never {
    let fields = [
        `"actor_seat":${canonical_nullable_str(actor_seat)}`,
        `"data":${canonical_string_map(data)}`,
        `"day":${day}`,
        `"event_type":${escape_json_str(event_type)}`,
        `"phase":${escape_json_str(phase.to_string())}`,
        `"sequence":${sequence}`,
        `"target_seat":${canonical_nullable_str(target_seat)}`,
        `"visibility":${escape_json_str(visibility.to_string())}`,
    ];
    `{${fields.join(",")}}`
}

function compute_event_hash(
    prev_event_hash: string,
    sequence: int,
    day: int,
    phase: PhaseKind,
    event_type: string,
    visibility: EventVisibility,
    actor_seat: string?,
    target_seat: string?,
    data: map<string, string>,
) -> string throws never {
    let canonical = canonical_event_json(
        sequence,
        day,
        phase,
        event_type,
        visibility,
        actor_seat,
        target_seat,
        data,
    );
    sha256_hex(`${prev_event_hash}${canonical}`)
}

function append_event(
    state: GameState,
    event_type: string,
    visibility: EventVisibility,
    actor_seat: string?,
    target_seat: string?,
    data: map<string, string>,
) -> GameEvent throws never {
    let seq = state.events.length() + 1;
    let prev = state.tip_hash;
    let hash = compute_event_hash(
        prev,
        seq,
        state.day,
        state.phase,
        event_type,
        visibility,
        actor_seat,
        target_seat,
        data,
    );
    let ev = GameEvent {
        sequence: seq,
        day: state.day,
        phase: state.phase,
        event_type: event_type,
        visibility: visibility,
        actor_seat: actor_seat,
        target_seat: target_seat,
        data: data,
        prev_event_hash: prev,
        event_hash: hash,
    };
    state.events.push(ev);
    state.tip_hash = hash;
    ev
}

class ChainVerification {
    valid: bool,
    failed_sequence: int?,
    reason: string?,
    computed_tip_hash: string,
}

function verify_event_chain(events: GameEvent[], expected_tip: string) -> ChainVerification
    throws never
{
    let prev = GENESIS_HASH;
    let expected_seq = 1;
    for (let ev in events) {
        if (ev.sequence != expected_seq) {
            return ChainVerification {
                valid: false,
                failed_sequence: ev.sequence,
                reason: `sequence_gap: expected ${expected_seq}, got ${ev.sequence}`,
                computed_tip_hash: prev,
            };
        }
        if (ev.prev_event_hash != prev) {
            return ChainVerification {
                valid: false,
                failed_sequence: ev.sequence,
                reason: "prev_hash_mismatch",
                computed_tip_hash: prev,
            };
        }
        let recomputed = compute_event_hash(
            prev,
            ev.sequence,
            ev.day,
            ev.phase,
            ev.event_type,
            ev.visibility,
            ev.actor_seat,
            ev.target_seat,
            ev.data,
        );
        if (recomputed != ev.event_hash) {
            return ChainVerification {
                valid: false,
                failed_sequence: ev.sequence,
                reason: "event_hash_mismatch",
                computed_tip_hash: recomputed,
            };
        }
        prev = recomputed;
        expected_seq += 1;
    }
    if (prev != expected_tip) {
        return ChainVerification {
            valid: false,
            failed_sequence: null,
            reason: "tip_hash_mismatch",
            computed_tip_hash: prev,
        };
    }
    ChainVerification {
        valid: true,
        failed_sequence: null,
        reason: null,
        computed_tip_hash: prev,
    }
}
