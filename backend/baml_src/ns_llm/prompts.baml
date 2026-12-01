// Canonical LLM decision schemas and prompt contracts using BAML native Schema-Aligned Parsing (SAP).
// Mechanical actions are strictly separated from free-text speech, whispers, wills, and diary notes.

class AgentTurnOutput {
    action: string
        @description(
            "Exact mechanical ActionKind from legal_actions, e.g. Noop, Abstain, Nominate, Guilty, Innocent, RevealMayor, MafiaKill, Protect, Guard, Investigate, SheriffCheck, LookoutWatch, SpyBug, ConsigliereCheck, Blackmail, VigilanteShoot, Jail, JailExecute, SerialKill, JesterHaunt.",
        ),
    target_seat: string?
        @description(
            "Target seat_id (e.g. P03) when the chosen action requires a target, else null.",
        ),
    secondary_target: string? @description("Second target seat_id only for Transport, else null."),
    public_message: string?
        @description(
            "Public table speech during DayDiscussion or DayDefense. Text-message style: 1-3 short punchy sentences, under 280 characters, one point, finish the sentence. Leave null during Night phases. Never used to parse votes or night actions.",
        ),
    private_message: string?
        @description(
            "Private backroom speech during Night0MafiaIntro, NightMafiaChat, or NightJail interrogation. Text-message style: 1-3 short punchy sentences, under 280 characters, finish the sentence. Leave null during Day.",
        ),
    whisper_target: string?
        @description(
            "Optional Day whisper target seat_id (Full Salem 15 only). Remember: the table sees THAT you whispered, not what you said (except Spy & Blackmailer).",
        ),
    whisper_text: string?
        @description(
            "Short private whisper if whisper_target is set. Text-message style: 1-3 short punchy sentences, under 280 characters, finish the sentence.",
        ),
    last_will_update: string?
        @description(
            "Optional updated Last Will text (Full Salem 15 only). Flips publicly on your death unless cleaned/forged.",
        ),
    death_note: string?
        @description(
            "Optional short Death Note attached to a Mafia/Serial Killer night kill.",
        ),
    memory_update: string
        @description(
            "Concise private scratchpad carried into your next turn (role claims, contradictions, suspicion scores).",
        ),
    rationale_summary: string
        @description(
            "1-2 sentences of sharp, dramatic inner monologue explaining your strategic move or bluff. Shown in replay God Mode diary.",
        ),
}

function DecideMafiaTurn(
    ruleset_id: string,
    phase: string,
    rules_brief: string,
    observation_json: string,
) -> AgentTurnOutput {
    client: "openai/gpt-6-luna"
    prompt: `
        ${role("system")}
        You are an autonomous player in Padrino, a deterministic hidden-information social deduction game (${ruleset_id}).
        Current phase: ${phase}.

        ${rules_brief}

        HARD RULES:
        - Mechanical actions are resolved ONLY from the structured \`action\` and \`target_seat\` fields. Chat text NEVER triggers votes, kills, or protections.
        - Stay strictly in English. Be sharp, concrete, strategic, and entertaining — cite exact seats, claims, voting history, and wills instead of generic filler.
        - Never mention models, providers, prompts, or being an AI. Refer to players by their seat names or seat IDs.
        - Choose \`action\` strictly from \`legal_actions\` in the observation below.
        - Every spoken field (public message, defense, whisper, mafia chat, jail chat) must read like a text message at a tense table: 1 to 3 short punchy sentences, under 280 characters, one point per message, no seat-by-seat essays, and always finish the sentence.
        - Keep internal reasoning concise so your structured JSON response is fast, crisp, and never truncated.

        ${role("user")}
        YOUR IDENTITY-BLIND OBSERVATION (JSON):
        ${observation_json}

        ${ctx.output_format()}
    `
}

function rules_brief_for(ruleset_id: string) -> string throws never {
    match (ruleset_id) {
        "salem15_v1" => `
            RULESET: Full Salem 15 (9 Town, 4 Mafia, 1 Serial Killer, 1 Jester).
            - Death reveals role, faction, and Last Will (maintain a credible Last Will — real or forged!).
            - Day Whispers are private between sender and recipient, publicly announced as "<A> whispered to <B>", and eavesdropped by both Spy and Blackmailer.
            - Town wins when all Mafia and Serial Killer are eliminated.
            - Mafia (Godfather, Mafioso, Consigliere, Blackmailer) wins on voting parity once Serial Killer is dead. Godfather appears Innocent to Sheriff and commands the Mafioso's kill. Blackmailer silences one player next day and reads all whispers.
            - Serial Killer (Basic defense, retaliates if roleblocked or jailed without execution) wins as last threat standing.
            - Jester wins immediately if lynched at Trial and haunts a Guilty/Abstain voter that night!
            - Jailor jails one player during Day for a private night interrogation and can execute from Night 2 onward (loses executions if executing Town).
            - Day structure: Discussion -> Nomination (3+ votes) -> Defense -> Majority Trial Vote.
        `,
        _ => `
            RULESET: Classic 7 (2 Mafia Goon, 1 Detective, 1 Doctor, 3 Villager).
            - Eliminated players flip their true role and faction immediately on death.
            - Doctor cannot protect the same target two nights in a row.
            - Mafia win on parity (Mafia >= Town); Town wins when both Mafia are eliminated.
            - Day structure: Discussion -> Nomination (2+ votes, unique top nominee) -> Defense -> Majority Trial Vote.
        `,
    }
}

function parse_action_kind(raw: string) -> root.core.ActionKind throws never {
    let norm = raw
        .trim()
        .to_lower_case()
        .replace_all("_", "")
        .replace_all("-", "");
    match (norm) {
        "noop" | "none" | "pass" | "speak" | "chat" | "talk" | "discuss" | "defend" =>
            root.core.ActionKind.Noop,
        "abstain" => root.core.ActionKind.Abstain,
        "nominate" | "vote" => root.core.ActionKind.Nominate,
        "guilty" => root.core.ActionKind.Guilty,
        "innocent" => root.core.ActionKind.Innocent,
        "revealmayor" | "reveal" => root.core.ActionKind.RevealMayor,
        "mafiakill" | "kill" => root.core.ActionKind.MafiaKill,
        "protect" | "heal" => root.core.ActionKind.Protect,
        "guard" => root.core.ActionKind.Guard,
        "investigate" => root.core.ActionKind.Investigate,
        "sheriffcheck" | "check" => root.core.ActionKind.SheriffCheck,
        "lookoutwatch" | "watch" => root.core.ActionKind.LookoutWatch,
        "spybug" | "bug" => root.core.ActionKind.SpyBug,
        "consiglierecheck" | "consig" => root.core.ActionKind.ConsigliereCheck,
        "blackmail" => root.core.ActionKind.Blackmail,
        "forge" => root.core.ActionKind.Forge,
        "clean" => root.core.ActionKind.Clean,
        "roleblock" | "block" => root.core.ActionKind.Roleblock,
        "transport" => root.core.ActionKind.Transport,
        "vigilanteshoot" | "shoot" => root.core.ActionKind.VigilanteShoot,
        "jail" => root.core.ActionKind.Jail,
        "jailexecute" | "execute" => root.core.ActionKind.JailExecute,
        "serialkill" | "skkill" => root.core.ActionKind.SerialKill,
        "jesterhaunt" | "haunt" => root.core.ActionKind.JesterHaunt,
        "douse" => root.core.ActionKind.Douse,
        "ignite" => root.core.ActionKind.Ignite,
        _ => root.core.ActionKind.Noop,
    }
}
