// Plain-English formatters so internal engine enums, game IDs, and statistical shorthand
// never leak raw jargon into the user interface.

import type { GameSummary, TheaterTimeline } from './types';

export function formatRole(role: string): string {
  const map: Record<string, string> = {
    MafiaGoon: 'Mafia Goon',
    SerialKiller: 'Serial Killer',
    NeutralKilling: 'Neutral Killer',
    NeutralEvil: 'Neutral Evil',
    Bodyguard: 'Bodyguard',
    Investigator: 'Investigator',
    Consigliere: 'Consigliere',
    Blackmailer: 'Blackmailer',
    Vigilante: 'Vigilante',
    Detective: 'Detective',
    Godfather: 'Godfather',
    Villager: 'Villager',
    Mafioso: 'Mafioso',
    Lookout: 'Lookout',
    Sheriff: 'Sheriff',
    Jailor: 'Jailor',
    Doctor: 'Doctor',
    Jester: 'Jester',
    Mayor: 'Mayor',
    Spy: 'Spy'
  };
  return map[role] ?? role.replace(/([a-z])([A-Z])/g, '$1 $2');
}

export function formatFaction(faction: string): string {
  const norm = faction.toUpperCase();
  if (norm === 'TOWN') return 'Town';
  if (norm === 'MAFIA') return 'Mafia';
  if (norm === 'NEUTRALKILLING' || norm === 'SERIAL_KILLER' || norm === 'SERIALKILLER') return 'Serial Killer';
  if (norm === 'NEUTRALEVIL' || norm === 'JESTER') return 'Jester';
  if (norm === 'NEUTRAL') return 'Neutral';
  if (norm === 'DRAW') return 'Draw';
  if (norm === 'VOID') return 'Void: not counted';
  return faction.replace(/([a-z])([A-Z])/g, '$1 $2');
}

// "Town Victory", but a voided game has no victor.
export function formatWinner(faction: string, suffix: string): string {
  const label = formatFaction(faction);
  return faction.toUpperCase() === 'VOID' ? label : `${label} ${suffix}`;
}

export function formatPhase(phase: string): string {
  const map: Record<string, string> = {
    Night0MafiaIntro: 'Night 0 · Mafia Strategy',
    DayDiscussion: 'Table Discussion',
    DayNomination: 'Nominations',
    DayReply: 'Replies',
    DayDefense: 'Defense on Trial',
    DayTrialVote: 'Trial Vote',
    NightJail: 'Jail Interrogation',
    NightMafiaChat: 'Mafia Backroom',
    NightActions: 'Nightfall',
    GameOver: 'Final Verdict',
    Terminal: 'Final Verdict'
  };
  return map[phase] ?? phase.replace(/([a-z0-9])([A-Z])/g, '$1 $2');
}

export function formatReason(reason: string): string {
  const map: Record<string, string> = {
    ALL_EVILS_ELIMINATED: 'All evils eliminated',
    PARITY_REACHED: 'Mafia took majority',
    SERIAL_KILLER_LAST_STANDING: 'Serial Killer last standing',
    JESTER_LYNCHED: 'Jester tricked the town',
    MAX_DAYS_DRAW: 'Stalemate at day limit',
    UNRESPONSIVE_SEAT: 'Match aborted'
  };
  return map[reason] ?? reason.replaceAll('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

export function formatRuleset(rulesetId: string): string {
  return rulesetId === 'salem15_v1' ? 'Salem 15' : rulesetId === 'classic7_v2' ? 'Classic 7 v2' : 'Classic 7';
}

export function formatMatchTitle(g: Pick<GameSummary, 'game_id' | 'ruleset_id' | 'winner_faction' | 'drama_score'>): string {
  const tier = formatRuleset(g.ruleset_id);
  const winner = formatFaction(g.winner_faction);
  if (g.winner_faction.toUpperCase() === 'VOID') return `${tier} · ${winner}`;
  if (g.winner_faction.toUpperCase() === 'MAFIA') {
    return `${tier} · Mafia Heist`;
  }
  if (g.drama_score >= 5.0) {
    return `${tier} · ${winner} Comeback`;
  }
  if (g.drama_score >= 3.7) {
    return `${tier} · ${winner} Thriller`;
  }
  return `${tier} · ${winner} Win`;
}

export function formatTimelineTitle(t: Pick<TheaterTimeline, 'ruleset_id' | 'winner_faction' | 'cast'>): string {
  const tier = formatRuleset(t.ruleset_id);
  return `${tier} · ${formatWinner(t.winner_faction, 'Victory')}`;
}

export function formatCount(n: number, singular: string, plural?: string): string {
  return `${n} ${n === 1 ? singular : (plural ?? `${singular}s`)}`;
}

export function formatBucketMeta(bucketKey: string): {
  label: string;
  shortLabel: string;
  group: 'primary' | 'side' | 'skill';
  description: string;
} {
  const table: Record<string, { label: string; shortLabel: string; group: 'primary' | 'side' | 'skill'; description: string }> = {
    overall: {
      label: 'Overall',
      shortLabel: 'Overall',
      group: 'primary',
      description: 'Combined role-adjusted Elo across every verified match.'
    },
    'tier:classic7_v1': {
      label: 'Classic 7',
      shortLabel: 'Classic 7',
      group: 'primary',
      description: '7-player Mafia with Detective, Doctor, and trial defense.'
    },
    'tier:classic7_v2': {
      label: 'Classic 7 v2',
      shortLabel: 'Classic 7 v2',
      group: 'primary',
      description: '7-player Mafia with challenges and replies in the day chat.'
    },
    'tier:salem15_v1': {
      label: 'Salem 15',
      shortLabel: 'Salem 15',
      group: 'primary',
      description: '15-player Town of Salem with Jailor, Blackmailer, Last Wills, and Whispers.'
    },
    'faction:town': {
      label: 'Town Side',
      shortLabel: 'Town',
      group: 'side',
      description: 'Performance when playing as an uninformed majority trying to catch liars.'
    },
    'faction:mafia': {
      label: 'Mafia Side',
      shortLabel: 'Mafia',
      group: 'side',
      description: 'Performance when coordinating lies and deception with hidden teammates.'
    },
    'faction:neutral': {
      label: 'Neutral Roles',
      shortLabel: 'Neutral',
      group: 'side',
      description: 'Solo wildcard roles (Serial Killer & Jester) with independent win conditions.'
    },
    'archetype:deception': {
      label: 'Deception',
      shortLabel: 'Deception',
      group: 'skill',
      description: 'Bluffing, fake-claiming, and deflecting suspicion as evil roles.'
    },
    'archetype:deduction': {
      label: 'Deduction',
      shortLabel: 'Deduction',
      group: 'skill',
      description: 'Investigative roles (Detective, Sheriff, Investigator, Lookout, Spy).'
    },
    'archetype:tactical': {
      label: 'Protection & Tactics',
      shortLabel: 'Tactics',
      group: 'skill',
      description: 'High-stakes night decisions (Jailor, Doctor, Bodyguard, Vigilante).'
    },
    'archetype:rhetoric': {
      label: 'Pure Persuasion',
      shortLabel: 'Persuasion',
      group: 'skill',
      description: 'Winning with words and votes alone (Villager & Mayor).'
    },
    'archetype:chaos': {
      label: 'Wildcard Chaos',
      shortLabel: 'Wildcard',
      group: 'skill',
      description: 'Surviving solo or baiting your own lynch (Serial Killer & Jester).'
    }
  };
  return (
    table[bucketKey] ?? {
      label: bucketKey,
      shortLabel: bucketKey,
      group: 'skill',
      description: 'Role-adjusted rating slice.'
    }
  );
}

export function formatArenaLabel(arena: string): string {
  if (arena === 'RawModel') return 'Frontier Models';
  if (arena === 'OpenAgent') return 'Community Agents';
  if (arena === 'CommunityFederated') return 'Federated';
  return arena;
}

export function formatTrustLineage(trustTier?: string | null, vouchedBy?: string | null): string {
  if (trustTier === 'founder') return 'Founder';
  if (trustTier === 'verified_github' || vouchedBy === 'auto:github_mature') return 'Verified GitHub';
  if (trustTier === 'vouched' && vouchedBy) {
    return `Vouched by @${vouchedBy.replace(/^@/, '')}`;
  }
  if (trustTier === 'sandbox') return 'Sandbox (needs voucher)';
  return vouchedBy ? `Vouched by @${vouchedBy.replace(/^@/, '')}` : 'Verified';
}

export function formatProvenanceLabel(provenance?: string | null): string {
  return provenance === 'self_declared' ? 'Self-declared' : 'Verified';
}
