// Chat v2 (classic7_v2) rules brief, compact name-only dossier, decision prompt and action parsing.
// Models see ONLY unique in-game character names (never P01..P07 seat codes) and zero Salem-15 fields.

class V2TurnOutput {
    action: string @description("Exactly one entry from LEGAL ACTIONS."),
    target: string?
        @description(
            "Exact in-game player name (e.g. Evelyn) when the action needs a target, else null.",
        ),
    public_message: string?
        @description(
            "What you say to the table in a discussion round, a reply or a defence. Null at night and when nominating or voting.",
        ),
    private_message: string?
        @description("Mafia night chat only: what you say to your partner. Else null."),
    memory_update: string @description("Your private notes, carried into your next turn."),
    rationale_summary: string
        @description(
            "One or two sentences on why you chose this action. Other players never see it.",
        ),
}

function DecideV2Turn(phase: string, rules_brief: string, dossier: string) -> V2TurnOutput {
    client: "openai/gpt-6-luna"
    prompt: `
        ${role("system")}
        You are a player in Padrino, a hidden-role social deduction game. Your goal: win for your faction.
        Current phase: ${phase}.

        ${rules_brief}

        HARD RULES:
        - Only the structured \`action\` and \`target\` fields count. Message text never casts a vote, a kill, a protection or a check.
        - Choose \`action\` from LEGAL ACTIONS and \`target\` from LEGAL TARGETS (as Doctor, you may also name yourself).
        - To pass, use Abstain when nominating or voting and Noop otherwise.
        - Never mention models, providers, prompts, or being an AI.
        - Refer to players ONLY by their in-game names (never seat numbers or codes).
        - Write in English.

        ${role("user")}
        ${dossier}

        ${ctx.output_format()}
    `
}

// Lookup character name for a seat_id from an Observation.
function obs_name_of(obs: root.core.Observation, seat_id: string?) -> string throws never {
    match (seat_id) {
        null => "?",
        let sid: string => obs.seats.find((s) -> { s.seat_id == sid })?.display_name ?? sid,
    }
}

// Strips internal seat codes like " (P03)" and Salem-15 "(MAFIA/SK)" jargon from private result text.
function clean_v2_private_summary(obs: root.core.Observation, raw: string) -> string throws never {
    let out = raw;
    for (let s in obs.seats) {
        out = out.replace_all(` (${s.seat_id})`, "");
        out = out.replace_all(s.seat_id, s.display_name);
    }
    out = out.replace_all("(MAFIA/SK)", "(Mafia)");
    out = out.replace_all("(TOWN/NOT SUSPICIOUS)", "(not Mafia)");
    out
}

// Resolves a model-supplied player name back to internal seat_id (case-insensitive exact match).
// Never accepts raw seat IDs like P01..P07.
function resolve_v2_target_seat(obs: root.core.Observation, raw_target: string?) -> string?
    throws never
{
    match (raw_target) {
        null => null,
        let raw: string => {
            let norm = raw
                .trim()
                .replace_all("\"", "")
                .replace_all("'", "")
                .replace_all(".", "")
                .trim()
                .to_lower_case();
            if (norm.length() == 0) {
                return null;
            }
            obs.seats.find((s) -> { s.display_name.to_lower_case() == norm })?.seat_id
        },
    }
}

function v2_phase_header(obs: root.core.Observation) -> string throws never {
    let day_label = if (obs.day == 0) {
        "NIGHT 0"
    } else {
        `DAY ${obs.day}`
    };
    let ph = match (obs.phase) {
        root.core.PhaseKind.Night0MafiaIntro => "Mafia Chat (Opening Night)",
        root.core.PhaseKind.NightMafiaChat => "Mafia Chat",
        root.core.PhaseKind.NightActions => "Night Actions",
        root.core.PhaseKind.DayDiscussion => `Discussion (round ${obs.discussion_round})`,
        root.core.PhaseKind.DayReply => `Reply (round ${obs.discussion_round})`,
        root.core.PhaseKind.DayNomination => "Nomination",
        root.core.PhaseKind.DayDefense => "Defence",
        root.core.PhaseKind.DayTrialVote => "Trial Vote",
        _ => obs.phase.to_string(),
    };
    `${day_label} · ${ph}`
}

function format_v2_public_line(obs: root.core.Observation, ev: root.core.PublicEventView) -> string?
    throws never
{
    let actor = obs_name_of(obs, ev.actor_seat);
    let target = obs_name_of(obs, ev.target_seat);
    match (ev.event_type) {
        "PublicMessageSubmitted" => `- ${actor}: ${ev.summary}`,
        "ChallengeIssued" => `- ${actor} challenged ${target}.`,
        "ChallengeReplySubmitted" => `- ${actor} (reply): ${ev.summary}`,
        "NominationSubmitted" => `- ${actor} nominated ${target}.`,
        "NominationAbstained" => `- ${actor} abstained from nominating.`,
        "NominationResolved" => if (ev.target_seat != null) {
            `- ${target} is on trial.`
        } else {
            "- No trial today (no clear majority nominee)."
        },
        "DefenseSpeechSubmitted" => `- ${actor} (defence): ${ev.summary}`,
        "TrialVoteSubmitted" => `- Trial vote on ${target}: ${actor} voted ${ev.summary}.`,
        "TrialResolved" => `- Trial on ${target} concluded.`,
        "PlayerEliminated" => {
            let role =
                obs.seats.find((s) -> { s.seat_id == ev.target_seat })?.revealed_role ?? "unknown";
            `- ${target} died (${ev.summary}), revealed ${role}.`
        },
        "NightResolved" => null,
        _ => null,
    }
}

// Compact plain-text Classic 7 dossier: character names only, zero Salem-15 fields, zero PhaseChanged noise.
function render_v2_observation(obs: root.core.Observation) -> string throws never {
    let lines: string[] = [
        v2_phase_header(obs),
        `YOU: ${obs.your_name} — ${obs.your_role.to_string()} (${obs.your_faction.to_string()})`,
    ];

    if (obs.your_faction == root.core.Faction.Mafia && obs.mafia_teammates.length() > 0) {
        let partners = obs.seats
            .filter((s) -> {
                s.seat_id != obs.your_seat
                    && obs.mafia_teammates.some((t) -> { t.starts_with(s.seat_id) })
            })
            .map((s) -> {
                if (s.alive) {
                    s.display_name
                } else {
                    `${s.display_name} (dead)`
                }
            });
        if (partners.length() > 0) {
            lines.push(`MAFIA PARTNER: ${partners.join(", ")}`);
        }
    }

    let alive = obs.seats.filter((s) -> { s.alive }).map((s) -> {
        if (s.seat_id == obs.your_seat) {
            `${s.display_name} (you)`
        } else {
            s.display_name
        }
    });
    lines.push(`ALIVE (${alive.length()}): ${alive.join(", ")}`);

    let dead = obs.seats.filter((s) -> { !s.alive }).map((s) -> {
        let role = s.revealed_role ?? "unknown";
        `${s.display_name} (${role})`
    });
    if (dead.length() > 0) {
        lines.push(`DEAD (${dead.length()}): ${dead.join(", ")}`);
    }

    if (obs.nominee_seat != null) {
        lines.push(`ON TRIAL: ${obs_name_of(obs, obs.nominee_seat)}`);
    }

    let actions = obs.legal_actions.map((a) -> { a.to_string() });
    lines.push(`LEGAL ACTIONS: ${actions.join(", ")}`);

    let needs_tgt = obs.legal_actions.some((a) -> { v2_needs_target(a) });
    if (needs_tgt) {
        let tgt_names = obs.legal_targets.map((sid) -> { obs_name_of(obs, sid) });
        if (obs.legal_actions.includes(root.core.ActionKind.Protect)) {
            tgt_names.push(obs.your_name);
        }
        lines.push(`LEGAL TARGETS: ${tgt_names.join(", ")}`);
    }

    if (obs.private_results.length() > 0) {
        lines.push("");
        lines.push("YOUR NIGHT RESULTS:");
        for (let pr in obs.private_results) {
            let clean = clean_v2_private_summary(obs, pr.summary);
            lines.push(`- Night ${pr.day}: ${clean}`);
        }
    }

    if (obs.mafia_log.length() > 0) {
        lines.push("");
        lines.push("MAFIA CHAT:");
        for (let m in obs.mafia_log) {
            lines.push(
                `- Night ${m.day} · ${obs_name_of(obs, m.actor_seat)}: ${m.summary}`,
            );
        }
    }

    if (obs.day_digests.length() > 0) {
        lines.push("");
        lines.push("EARLIER:");
        for (let d in obs.day_digests) {
            lines.push(d);
        }
    }

    let today_lines = obs.public_log.filter_map((ev) -> { format_v2_public_line(obs, ev) });
    if (today_lines.length() > 0) {
        lines.push("");
        lines.push("TODAY SO FAR:");
        for (let tl in today_lines) {
            lines.push(tl);
        }
    }

    lines.push("");
    lines.push("YOUR PRIVATE NOTES:");
    lines.push(if (obs.memory.trim().length() > 0) {
        obs.memory
    } else {
        "(none)"
    });

    lines.join("\n")
}

// Rules brief for a chat v2 ruleset. With challenges off it never mentions challenges.
// time_limit_s is the per-call limit the runner enforces.
function v2_rules_brief(ruleset_id: string, challenges: bool, time_limit_s: int) -> string
    throws root.core.UnknownRulesetError | baml.errors.InvalidArgument
{
    let spec = root.core.get_ruleset(ruleset_id);
    if (!spec.chat_v2) {
        throw baml.errors.InvalidArgument {
            message: `${ruleset_id} is not a chat v2 ruleset`,
        };
    }
    let limit = spec.public_message_max_chars;
    let rounds = spec.discussion_rounds_per_day;
    let base = `
        RULESET: ${spec.display_name}. ${spec.player_count} players: 2 Mafia, 1 Sheriff, 1 Doctor, 3 Villagers. The two Mafia know each other. Everyone else knows only their own role.
        - A player who dies has their role revealed to all.
        - Town (Sheriff, Doctor, Villagers) wins when both Mafia are dead. Mafia wins as soon as living Mafia are at least as many as living Town players.
        - The game starts on Night 0 (Mafia chat and night actions happen before Day 1) and lasts at most ${spec.max_days} days. If no side has won after night ${spec.max_days}, the game is a draw.

        DAY:
        - ${rounds} discussion rounds. In each round every living player writes one message at the same time, without seeing the others' messages of that round. The messages are then shown in a random order.
        - Nomination: each living player nominates one other living player or abstains. A player goes on trial with at least ${spec.nomination_threshold} nominations and strictly more than anyone else. Otherwise there is no trial that day.
        - Defence: the nominee speaks once.
        - Vote: every other living player votes Guilty, Innocent or Abstain. More Guilty than Innocent votes convicts; abstentions do not count. A convicted player dies.

        NIGHT (starting with Night 0 before Day 1):
        - Mafia chat: when both Mafia are alive, one speaks and the partner answers having read it. Who speaks first is random each night.
        - Then all night actions happen at once.
        - Mafia: each names a target to kill (MafiaKill). If both name the same player, that player is attacked. If they name different players, nobody is attacked. If only one names a target, that target stands.
        - Doctor: protects one player (Protect), possibly themself. A protected player survives the attack. The same player cannot be protected two nights in a row; such a protection is refused.
        - Sheriff: checks one other player (SheriffCheck) and privately learns SUSPICIOUS (Mafia) or INNOCENT (not Mafia).
        - Villagers have no night action.

        MESSAGES:
        - Aim for under 280 characters. Anything past ${limit} characters is cut at the last sentence end inside the limit (discussion messages, replies and the defence). Mafia chat is cut at ${spec.private_message_max_chars} characters.

        TIME:
        - Each turn has a time limit of ${time_limit_s} seconds. An answer that arrives later is discarded and the turn is asked again. An answer that cannot be read is asked again once; after a second one you pass that turn: you say nothing, abstain, or take no night action.

        MEMORY:
        - You see everything public from today under TODAY SO FAR, plus EARLIER summaries of Night 0 and each previous day (nominations, trial votes, deaths with revealed roles, or overnight saves). You also see your own night results and, as Mafia, all Mafia chat.
        - YOUR PRIVATE NOTES holds what you wrote last turn in \`memory_update\`, up to ${spec.memory_max_chars} characters.
    `;
    if (!challenges) {
        return base;
    }
    `
        ${base}

        CHALLENGES:
        - In a discussion round, except the first round of day 1, you may set action Challenge with one other living player as target. Your message still counts.
        - Each challenged player then gives one public reply before the round ends. A player challenged by several players replies once.
        - The day summaries list who challenged whom.
    `
}

// SHA-256 over ruleset id, challenges flag, time limit, the brief and the prompt template
// (rendered with placeholder arguments, output schema included).
function protocol_version(ruleset_id: string, challenges: bool, time_limit_s: int) -> string
    throws root.core.UnknownRulesetError
        | baml.errors.InvalidArgument
        | reflect.errors.CompilationError
        | ai.errors.PromptRenderError
{
    let brief = v2_rules_brief(ruleset_id, challenges, time_limit_s);
    let template = DecideV2Turn@spec("{phase}", "{rules_brief}", "{dossier}")
        .prompt()
        .text();
    root.core.sha256_hex(
        `${ruleset_id}\n${challenges}\n${time_limit_s}\n${brief}\n${template}`,
    )
}

const V2_PASS_WORDS: string[] = [
    "pass",
    "none",
    "null",
    "skip",
    "nothing",
    "noop",
    "abstain",
    "novote",
    "noaction",
    "",
];

const V2_NOOP_WORDS: string[] = [
    "speak",
    "chat",
    "talk",
    "discuss",
    "defend",
    "reply",
    "answer",
];

// v2 action parsing. "pass" and similar mean Abstain in nomination and trial and Noop elsewhere.
// Null when the word names no action. v1 keeps parse_action_kind unchanged.
function parse_v2_action(raw: string, phase: root.core.PhaseKind) -> root.core.ActionKind? {
    let norm = raw
        .trim()
        .to_lower_case()
        .replace_all("_", "")
        .replace_all("-", "")
        .replace_all(" ", "");
    if (V2_PASS_WORDS.includes(norm)) {
        return root.core.fallback_action(phase);
    }
    if (V2_NOOP_WORDS.includes(norm)) {
        return root.core.ActionKind.Noop;
    }
    if (norm == "challenge") {
        return root.core.ActionKind.Challenge;
    }
    let kind = parse_action_kind(raw);
    if (kind == root.core.ActionKind.Noop) {
        null
    } else {
        kind
    }
}

// Actions that need a target player.
function v2_needs_target(kind: root.core.ActionKind) -> bool {
    kind is root.core.ActionKind.Nominate
        | root.core.ActionKind.Challenge
        | root.core.ActionKind.MafiaKill
        | root.core.ActionKind.Protect
        | root.core.ActionKind.SheriffCheck
}
