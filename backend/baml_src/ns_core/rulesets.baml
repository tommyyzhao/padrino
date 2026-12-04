// Data-driven ruleset definitions for Padrino v2 launch tiers:
//   - classic7_v1 (7 players: 2 Mafia Goon, 1 Detective, 1 Doctor, 3 Villager)
//   - salem15_v1  (15 players: 9 Town, 4 Mafia incl. Blackmailer, 1 Serial Killer, 1 Jester)
//   - classic7_v2 (7 players: 2 Mafia Goon, 1 Sheriff, 1 Doctor, 3 Villager; chat v2 protocol)

const CLASSIC7_ID = "classic7_v1";
const SALEM15_ID = "salem15_v1";
const CLASSIC7_V2_ID = "classic7_v2";

class RulesetSpec {
    ruleset_id: string,
    display_name: string,
    tier_label: string,
    player_count: int,
    roles: Role[],
    reveal_role_on_death: bool,
    enable_whispers: bool,
    enable_last_wills: bool,
    enable_death_notes: bool,
    enable_jail: bool,
    discussion_rounds_per_day: int,
    nomination_threshold: int,
    max_days: int,
    public_message_max_chars: int,
    private_message_max_chars: int,
    last_will_max_chars: int,
    memory_max_chars: int,
    temperature: float,
    top_p: float,
    // v2 protocol: simultaneous rounds, sentence cut, day digests. True only for classic7_v2.
    chat_v2: bool,
    // Ruleset default for GameState.challenges.
    challenges: bool,
}

class UnknownRulesetError {
    ruleset_id: string,

    implements baml.ToString {
        function to_string(self) -> string {
            `unknown ruleset: ${self.ruleset_id}`
        }
    }
}

function get_ruleset(ruleset_id: string) -> RulesetSpec throws UnknownRulesetError {
    match (ruleset_id) {
        "classic7_v1" => RulesetSpec {
            ruleset_id: CLASSIC7_ID,
            display_name: "Classic 7",
            tier_label: "Baseline",
            player_count: 7,
            roles: [
                Role.MafiaGoon,
                Role.MafiaGoon,
                Role.Detective,
                Role.Doctor,
                Role.Villager,
                Role.Villager,
                Role.Villager,
            ],
            reveal_role_on_death: true,
            enable_whispers: false,
            enable_last_wills: false,
            enable_death_notes: false,
            enable_jail: false,
            discussion_rounds_per_day: 3,
            nomination_threshold: 2,
            max_days: 5,
            public_message_max_chars: 600,
            private_message_max_chars: 600,
            last_will_max_chars: 0,
            memory_max_chars: 1200,
            temperature: 0.7,
            top_p: 1.0,
            chat_v2: false,
            challenges: false,
        },
        "classic7_v2" => RulesetSpec {
            ruleset_id: CLASSIC7_V2_ID,
            display_name: "Classic 7 (chat v2)",
            tier_label: "Baseline",
            player_count: 7,
            roles: [
                Role.MafiaGoon,
                Role.MafiaGoon,
                Role.Sheriff,
                Role.Doctor,
                Role.Villager,
                Role.Villager,
                Role.Villager,
            ],
            reveal_role_on_death: true,
            enable_whispers: false,
            enable_last_wills: false,
            enable_death_notes: false,
            enable_jail: false,
            discussion_rounds_per_day: 2,
            nomination_threshold: 2,
            max_days: 5,
            public_message_max_chars: V2_MESSAGE_HARD_LIMIT,
            private_message_max_chars: 600,
            last_will_max_chars: 0,
            memory_max_chars: 1200,
            temperature: 0.7,
            top_p: 1.0,
            chat_v2: true,
            challenges: true,
        },
        "salem15_v1" => RulesetSpec {
            ruleset_id: SALEM15_ID,
            display_name: "Full Salem 15",
            tier_label: "Flagship",
            player_count: 15,
            roles: [
                // 9 Town
                Role.Jailor,
                Role.Sheriff,
                Role.Investigator,
                Role.Lookout,
                Role.Spy,
                Role.Doctor,
                Role.Bodyguard,
                Role.Vigilante,
                Role.Mayor,
                // 4 Mafia (frozen with Blackmailer)
                Role.Godfather,
                Role.Mafioso,
                Role.Consigliere,
                Role.Blackmailer,
                // 2 Neutrals
                Role.SerialKiller,
                Role.Jester,
            ],
            reveal_role_on_death: true,
            enable_whispers: true,
            enable_last_wills: true,
            enable_death_notes: true,
            enable_jail: true,
            discussion_rounds_per_day: 2,
            nomination_threshold: 3,
            max_days: 7,
            public_message_max_chars: 600,
            private_message_max_chars: 500,
            last_will_max_chars: 400,
            memory_max_chars: 1600,
            temperature: 0.7,
            top_p: 1.0,
            chat_v2: false,
            challenges: false,
        },
        _ => throw UnknownRulesetError {
            ruleset_id: ruleset_id,
        },
    }
}

function all_ruleset_ids() -> string[] throws never {
    [CLASSIC7_ID, SALEM15_ID, CLASSIC7_V2_ID]
}

// Action used when a seat gives no usable answer. Never Guilty: a failed call must not convict.
function fallback_action(phase: PhaseKind) -> ActionKind throws never {
    match (phase) {
        PhaseKind.DayNomination | PhaseKind.DayTrialVote => ActionKind.Abstain,
        _ => ActionKind.Noop,
    }
}

function role_faction(role: Role) -> Faction throws never {
    match (role) {
        Role.MafiaGoon
        | Role.Godfather
        | Role.Mafioso
        | Role.Consigliere
        | Role.Blackmailer
        | Role.Forger
        | Role.Janitor
        | Role.Consort => Faction.Mafia,
        Role.SerialKiller | Role.Arsonist => Faction.NeutralKilling,
        Role.Jester | Role.Executioner => Faction.NeutralEvil,
        Role.Villager
        | Role.Detective
        | Role.Sheriff
        | Role.Investigator
        | Role.Lookout
        | Role.Spy
        | Role.Doctor
        | Role.Bodyguard
        | Role.Vigilante
        | Role.Jailor
        | Role.Mayor
        | Role.Escort
        | Role.Transporter => Faction.Town,
    }
}

function role_archetype(role: Role) -> RoleArchetype throws never {
    match (role) {
        Role.MafiaGoon
        | Role.Godfather
        | Role.Mafioso
        | Role.Consigliere
        | Role.Blackmailer
        | Role.Forger
        | Role.Janitor
        | Role.Consort => RoleArchetype.Deception,
        Role.Detective | Role.Sheriff | Role.Investigator | Role.Lookout | Role.Spy =>
            RoleArchetype.Deduction,
        Role.Doctor
        | Role.Bodyguard
        | Role.Vigilante
        | Role.Jailor
        | Role.Escort
        | Role.Transporter => RoleArchetype.Tactical,
        Role.Villager | Role.Mayor => RoleArchetype.Rhetoric,
        Role.SerialKiller | Role.Arsonist | Role.Jester | Role.Executioner => RoleArchetype.Chaos,
    }
}

function role_base_defense(role: Role) -> DefenseTier throws never {
    match (role) {
        Role.Godfather | Role.SerialKiller | Role.Arsonist | Role.Executioner => DefenseTier.Basic,
        _ => DefenseTier.None,
    }
}

function is_roleblock_immune(role: Role) -> bool throws never {
    role is Role.SerialKiller | Role.Jailor | Role.Transporter | Role.Escort | Role.Consort
}

// Classic Town of Salem Investigator 3-role buckets: ambiguous enough to reward deduction & fake wills.
function investigator_bucket(role: Role) -> string throws never {
    match (role) {
        Role.Doctor | Role.SerialKiller | Role.Consort => "Doctor / Serial Killer / Consort",
        Role.Bodyguard | Role.Godfather | Role.Arsonist => "Bodyguard / Godfather / Arsonist",
        Role.Vigilante | Role.Mafioso | Role.MafiaGoon => "Vigilante / Mafioso / Mafia Goon",
        Role.Sheriff | Role.Executioner | Role.Detective => "Sheriff / Executioner / Detective",
        Role.Investigator | Role.Consigliere | Role.Mayor => "Investigator / Consigliere / Mayor",
        Role.Lookout | Role.Forger | Role.Jester => "Lookout / Forger / Jester",
        Role.Spy | Role.Blackmailer | Role.Jailor => "Spy / Blackmailer / Jailor",
        Role.Escort | Role.Transporter | Role.Janitor => "Escort / Transporter / Janitor",
        Role.Villager => "Villager / Citizen",
    }
}

// Sheriff / Detective alignment check (Godfather, Arsonist, Jester, Executioner appear Innocent/TOWN).
function is_suspicious_to_sheriff(role: Role) -> bool throws never {
    role is Role.MafiaGoon
        | Role.Mafioso
        | Role.Consigliere
        | Role.Blackmailer
        | Role.Forger
        | Role.Janitor
        | Role.Consort
        | Role.SerialKiller
}

function initial_shots_for(role: Role) -> int throws never {
    match (role) {
        Role.Vigilante => 3,
        Role.Forger | Role.Janitor => 2,
        _ => 0,
    }
}

function initial_executions_for(role: Role) -> int throws never {
    match (role) {
        Role.Jailor => 3,
        _ => 0,
    }
}

function seat_vote_weight(seat: Seat) -> int throws never {
    if (!seat.alive) {
        return 0;
    }
    if (seat.role == Role.Mayor && seat.mayor_revealed) {
        3
    } else {
        1
    }
}

function seat_night_action_kind(role: Role) -> ActionKind? throws never {
    match (role) {
        Role.MafiaGoon | Role.Godfather | Role.Mafioso => ActionKind.MafiaKill,
        Role.Consigliere => ActionKind.ConsigliereCheck,
        Role.Blackmailer => ActionKind.Blackmail,
        Role.Forger => ActionKind.Forge,
        Role.Janitor => ActionKind.Clean,
        Role.Consort | Role.Escort => ActionKind.Roleblock,
        Role.Detective => ActionKind.Investigate,
        Role.Sheriff => ActionKind.SheriffCheck,
        Role.Investigator => ActionKind.Investigate,
        Role.Lookout => ActionKind.LookoutWatch,
        Role.Spy => ActionKind.SpyBug,
        Role.Doctor => ActionKind.Protect,
        Role.Bodyguard => ActionKind.Guard,
        Role.Vigilante => ActionKind.VigilanteShoot,
        Role.Transporter => ActionKind.Transport,
        Role.SerialKiller => ActionKind.SerialKill,
        Role.Arsonist => ActionKind.Douse,
        Role.Villager | Role.Mayor | Role.Jailor | Role.Jester | Role.Executioner => null,
    }
}

// Challenges are open in a discussion round when the game has them on, except day 1 round 1.
function challenge_open(state: GameState) -> bool throws never {
    state.challenges
        && state.phase == PhaseKind.DayDiscussion
        && !(state.day == 1 && state.discussion_round == 1)
}

function legal_actions_for_seat(state: GameState, seat: Seat) -> ActionKind[] throws never {
    if (!seat.alive) {
        if (state.pending_jester_seat == seat.seat_id && state.phase == PhaseKind.NightActions) {
            return [ActionKind.JesterHaunt, ActionKind.Noop];
        }
        return [ActionKind.Noop];
    }
    match (state.phase) {
        PhaseKind.Setup | PhaseKind.Terminal => [ActionKind.Noop],
        PhaseKind.Night0MafiaIntro | PhaseKind.NightMafiaChat => [ActionKind.Noop],
        PhaseKind.DayDiscussion => {
            if (challenge_open(state)) {
                [ActionKind.Noop, ActionKind.Challenge]
            } else if (seat.role == Role.Mayor && !seat.mayor_revealed && !seat.blackmailed) {
                [ActionKind.Noop, ActionKind.RevealMayor]
            } else if (seat.role == Role.Jailor) {
                [ActionKind.Noop, ActionKind.Jail]
            } else {
                [ActionKind.Noop]
            }
        },
        PhaseKind.DayNomination => {
            let base: ActionKind[] = [ActionKind.Nominate, ActionKind.Abstain];
            if (seat.role == Role.Mayor && !seat.mayor_revealed && !seat.blackmailed) {
                base.push(ActionKind.RevealMayor);
            }
            base
        },
        PhaseKind.DayDefense | PhaseKind.DayReply => [ActionKind.Noop],
        PhaseKind.DayTrialVote => {
            if (state.nominee_seat == seat.seat_id) {
                [ActionKind.Noop]
            } else {
                [ActionKind.Guilty, ActionKind.Innocent, ActionKind.Abstain]
            }
        },
        PhaseKind.NightJail => {
            if (
                seat.role == Role.Jailor
                    && state.jailed_seat != null
                    && seat.executions_remaining > 0
                    && state.day >= 2
            ) {
                [ActionKind.JailExecute, ActionKind.Noop]
            } else {
                [ActionKind.Noop]
            }
        },
        PhaseKind.NightActions => {
            if (seat.jailed) {
                return [ActionKind.Noop];
            }
            if (
                seat.role == Role.Vigilante
                    && (seat.shots_remaining <= 0 || state.day < 2 || seat.vigilante_guilty)
            ) {
                return [ActionKind.Noop];
            }
            if ((seat.role is Role.Forger | Role.Janitor) && seat.shots_remaining <= 0) {
                return [ActionKind.Noop];
            }
            if (seat.role == Role.Arsonist) {
                return [ActionKind.Douse, ActionKind.Ignite, ActionKind.Noop];
            }
            let act = seat_night_action_kind(seat.role);
            if (act != null) {
                [act, ActionKind.Noop]
            } else {
                [ActionKind.Noop]
            }
        },
    }
}

function check_win_condition(state: GameState, spec: RulesetSpec) -> GameOutcome? throws never {
    // Jester win takes immediate precedence if triggered during trial (in Classic/Salem solo-evil scoring
    // the Jester wins on lynch, OR in Salem15 Jester gets marked winner while game continues to haunt!
    // For clean multi-faction scoring in Salem15: Jester records jester_winner_seat and game continues
    // until Town, Mafia, or Serial Killer settles the table — giving BOTH Jester and faction elo signal!)
    let alive_town = state.seats.filter((s) -> { s.alive && s.faction == Faction.Town });
    let alive_mafia = state.seats.filter((s) -> { s.alive && s.faction == Faction.Mafia });
    let alive_nk = state.seats.filter((s) -> { s.alive && s.faction == Faction.NeutralKilling });
    let jester_win = state.pending_jester_seat;

    let n_town = alive_town.length();
    let n_mafia = alive_mafia.length();
    let n_nk = alive_nk.length();

    // 1. All killing evils eliminated -> Town wins
    if (n_mafia == 0 && n_nk == 0 && n_town > 0) {
        let winners = state.seats
            .filter((s) -> { s.faction == Faction.Town })
            .map((s) -> { s.seat_id });
        return GameOutcome {
            winner_faction: "TOWN",
            winning_seats: winners,
            reason: "ALL_EVILS_ELIMINATED",
            jester_winner_seat: jester_win,
        };
    }

    // 2. Neutral Killing (Serial Killer / Arsonist) last standing (no Mafia and <= 1 Town)
    if (n_nk > 0 && n_mafia == 0 && n_town <= 1) {
        let winners = state.seats
            .filter((s) -> { s.faction == Faction.NeutralKilling })
            .map((s) -> { s.seat_id });
        return GameOutcome {
            winner_faction: "NEUTRAL_KILLING",
            winning_seats: winners,
            reason: "NK_DOMINANCE",
            jester_winner_seat: jester_win,
        };
    }

    // 3. Mafia parity when no NK remains (Mafia >= Town voting power)
    let town_votes = alive_town.reduce((acc, s) -> { acc + seat_vote_weight(s) }, 0);
    let mafia_votes = alive_mafia.reduce((acc, s) -> { acc + seat_vote_weight(s) }, 0);
    if (n_mafia > 0 && n_nk == 0 && mafia_votes >= town_votes) {
        let winners = state.seats
            .filter((s) -> { s.faction == Faction.Mafia })
            .map((s) -> { s.seat_id });
        return GameOutcome {
            winner_faction: "MAFIA",
            winning_seats: winners,
            reason: "PARITY_REACHED",
            jester_winner_seat: jester_win,
        };
    }

    // 4. Nobody alive
    if (n_town == 0 && n_mafia == 0 && n_nk == 0) {
        return GameOutcome {
            winner_faction: "DRAW",
            winning_seats: [],
            reason: "MUTUAL_ANNIHILATION",
            jester_winner_seat: jester_win,
        };
    }

    // 5. Day cap reached
    if (state.day > spec.max_days) {
        return GameOutcome {
            winner_faction: "DRAW",
            winning_seats: [],
            reason: "MAX_DAYS_REACHED",
            jester_winner_seat: jester_win,
        };
    }

    null
}
