// Pure domain types for Padrino v2 (Classic 7 + Full Salem 15 + Clocktower hooks).
// Zero I/O, zero wall-clock, zero non-seeded RNG.

enum Faction {
    Town,
    Mafia,
    NeutralKilling,
    NeutralEvil,
    NeutralBenign,
}

enum Role {
    // Classic + Town
    Villager,
    Detective,
    Sheriff,
    Investigator,
    Lookout,
    Spy,
    Doctor,
    Bodyguard,
    Vigilante,
    Jailor,
    Mayor,
    Escort,
    Transporter,
    // Mafia
    MafiaGoon,
    Godfather,
    Mafioso,
    Consigliere,
    Blackmailer,
    Forger,
    Janitor,
    Consort,
    // Neutrals
    SerialKiller,
    Arsonist,
    Jester,
    Executioner,
}

enum RoleArchetype {
    Deception,
    Deduction,
    Tactical,
    Rhetoric,
    Chaos,
}

enum ArenaKind {
    RawModel,
    OpenAgent,
    CommunityFederated,
    HumanBeta,
}

enum IdentityMode {
    Anonymous,
    Transparent,
}

enum PhaseKind {
    Setup,
    Night0MafiaIntro,
    DayDiscussion,
    DayNomination,
    DayDefense,
    DayTrialVote,
    // v2: challenged seats answer after a discussion round.
    DayReply,
    NightJail,
    NightMafiaChat,
    NightActions,
    Terminal,
}

enum ActionKind {
    Noop,
    Abstain,
    Nominate,
    Guilty,
    Innocent,
    RevealMayor,
    MafiaKill,
    Protect,
    Guard,
    Investigate,
    SheriffCheck,
    LookoutWatch,
    SpyBug,
    ConsigliereCheck,
    Blackmail,
    Forge,
    Clean,
    Roleblock,
    Transport,
    VigilanteShoot,
    Jail,
    JailExecute,
    SerialKill,
    JesterHaunt,
    Douse,
    Ignite,
    // v2: call on another living seat to answer in the next DayReply.
    Challenge,
}

enum DeathCause {
    TrialExecution,
    MafiaKill,
    SerialKill,
    VigilanteShot,
    VigilanteGuilt,
    BodyguardCounter,
    JailorExecution,
    JesterHaunt,
    ArsonistIgnite,
}

// Reserved extension hooks for Blood on the Clocktower / asymmetric modifiers.
enum SeatModifier {
    Drunk,
    Poisoned,
    GhostVote,
}

enum DefenseTier {
    None,
    Basic,
    Powerful,
    Invincible,
}

enum AttackTier {
    None,
    Basic,
    Powerful,
    Unstoppable,
}

enum EventVisibility {
    Public,
    Mafia,
    Jail,
    Whisper,
    Private,
    System,
}

class Seat {
    seat_id: string,
    seat_index: int,
    display_name: string,
    role: Role,
    faction: Faction,
    alive: bool,
    revealed_role: Role?,
    revealed_faction: Faction?,
    mayor_revealed: bool,
    blackmailed: bool,
    jailed: bool,
    last_protected_target: string?,
    last_will: string,
    forged_will: string?,
    forged_role: Role?,
    cleaned: bool,
    shots_remaining: int,
    executions_remaining: int,
    vigilante_guilty: bool,
    jester_haunt_pending: bool,
    doused: bool,
    modifiers: SeatModifier[],
}

class WhisperRecord {
    day: int,
    from_seat: string,
    to_seat: string,
    text: string,
    sequence: int,
}

class PrivateResult {
    day: int,
    phase: PhaseKind,
    seat_id: string,
    kind: string,
    summary: string,
    target_seat: string?,
}

class TurnSubmission {
    actor_seat: string,
    action: ActionKind,
    target_seat: string?,
    secondary_target: string?,
    public_message: string,
    private_message: string,
    whisper_target: string?,
    whisper_text: string,
    last_will_update: string?,
    death_note: string?,
    rationale_summary: string,
    forged_will_text: string?,
    forged_role: Role?,
    coerced: bool,
    coercion_reason: string?,
}

class GameEvent {
    sequence: int,
    day: int,
    phase: PhaseKind,
    event_type: string,
    visibility: EventVisibility,
    actor_seat: string?,
    target_seat: string?,
    // Key-value string payload (strictly float-free for deterministic canonical JSON hashing).
    data: map<string, string>,
    prev_event_hash: string,
    event_hash: string,
}

class GameOutcome {
    winner_faction: string,
    winning_seats: string[],
    reason: string,
    jester_winner_seat: string?,
}

class GameState {
    game_id: string,
    ruleset_id: string,
    seed: string,
    arena: ArenaKind,
    identity_mode: IdentityMode,
    day: int,
    phase: PhaseKind,
    discussion_round: int,
    // v2 per-game switch; always false for v1 rulesets.
    challenges: bool,
    seats: Seat[],
    nominee_seat: string?,
    trial_guilty_voters: string[],
    jailed_seat: string?,
    jailor_seat: string?,
    pending_jester_seat: string?,
    pending_jester_candidates: string[],
    whispers: WhisperRecord[],
    private_results: PrivateResult[],
    events: GameEvent[],
    tip_hash: string,
    outcome: GameOutcome?,
}

// Identity-blind observation delivered to a single seat.
// Never contains model names, provider slugs, ratings, or hidden roles of other seats.
class SeatPublicView {
    seat_id: string,
    display_name: string,
    alive: bool,
    mayor_revealed: bool,
    revealed_role: string?,
    revealed_faction: string?,
    revealed_last_will: string?,
}

class PublicEventView {
    sequence: int,
    day: int,
    phase: string,
    event_type: string,
    actor_seat: string?,
    target_seat: string?,
    summary: string,
}

class Observation {
    game_id: string,
    ruleset_id: string,
    day: int,
    phase: PhaseKind,
    discussion_round: int,
    your_seat: string,
    your_name: string,
    your_role: Role,
    your_faction: Faction,
    your_alive: bool,
    your_blackmailed: bool,
    your_jailed: bool,
    your_last_will: string,
    your_shots_remaining: int,
    your_executions_remaining: int,
    mafia_teammates: string[],
    legal_actions: ActionKind[],
    legal_targets: string[],
    nominee_seat: string?,
    seats: SeatPublicView[],
    public_log: PublicEventView[],
    // v2: one engine-written summary per earlier day (built from Public events only); empty for v1.
    day_digests: string[],
    mafia_log: PublicEventView[],
    jail_log: PublicEventView[],
    whisper_log: WhisperRecord[],
    private_results: PrivateResult[],
    memory: string,
}
