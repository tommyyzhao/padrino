// Chat v2 (classic7_v2) rules brief, decision prompt and action parsing.
// The brief states only what the engine does (ns_core/engine.baml, nar.baml, rulesets.baml).

// Same field names as AgentTurnOutput minus the Salem 15 fields, with no style words: the
// descriptions render into the prompt through ctx.output_format().
class V2TurnOutput {
    action: string @description("Exactly one entry of legal_actions in the observation."),
    target_seat: string?
        @description("Seat id (e.g. P03) when the action needs a target, else null."),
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

function DecideV2Turn(
    phase: string,
    rules_brief: string,
    observation_json: string,
) -> V2TurnOutput {
    client: "openai/gpt-6-luna"
    prompt: `
        ${role("system")}
        You are a player in Padrino, a hidden-role social deduction game. Your goal: win for your faction.
        Current phase: ${phase}.

        ${rules_brief}

        HARD RULES:
        - Only the structured \`action\` and \`target_seat\` fields count. Message text never casts a vote, a kill, a protection or a check.
        - Choose \`action\` from \`legal_actions\` in the observation and \`target_seat\` from \`legal_targets\` (the Doctor may also name their own seat).
        - To pass, use Abstain when nominating or voting and Noop otherwise.
        - Never mention models, providers, prompts, or being an AI. Refer to players by seat id or name.
        - Write in English.

        ${role("user")}
        YOUR OBSERVATION (JSON):
        ${observation_json}

        ${ctx.output_format()}
    `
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
        - The game lasts at most ${spec.max_days} days. If no side has won after night ${spec.max_days}, the game is a draw.

        DAY:
        - ${rounds} discussion rounds. In each round every living player writes one message at the same time, without seeing the others' messages of that round. The messages are then shown in a random order.
        - Nomination: each living player nominates one other living player or abstains. A player goes on trial with at least ${spec.nomination_threshold} nominations and strictly more than anyone else. Otherwise there is no trial that day.
        - Defence: the nominee speaks once.
        - Vote: every other living player votes Guilty, Innocent or Abstain. More Guilty than Innocent votes convicts; abstentions do not count. A convicted player dies.

        NIGHT:
        - Mafia chat: when both Mafia are alive, one speaks and the partner answers having read it. Who speaks first is random each night. Night 0, before day 1, has only this chat.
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
        - You see everything public from today, plus \`day_digests\`: an engine summary of each earlier day (nominations, every trial vote, deaths with revealed roles). You also see your own night results and, as Mafia, all Mafia chat.
        - \`memory\` holds the notes you wrote last turn in \`memory_update\`, up to ${spec.memory_max_chars} characters.
    `;
    if (!challenges) {
        return base;
    }
    `
        ${base}

        CHALLENGES:
        - In a discussion round, except the first round of day 1, you may set action Challenge with one other living player as target_seat. Your message still counts.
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
    let template = DecideV2Turn@spec("{phase}", "{rules_brief}", "{observation_json}")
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

// Actions that need a target_seat.
function v2_needs_target(kind: root.core.ActionKind) -> bool {
    kind is root.core.ActionKind.Nominate
        | root.core.ActionKind.Challenge
        | root.core.ActionKind.MafiaKill
        | root.core.ActionKind.Protect
        | root.core.ActionKind.SheriffCheck
}
