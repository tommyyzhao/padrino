// Pure replay-state helpers for the noir round table: seat ring geometry, table state at a beat,
// and plain-English captions. No rendering here; NoirTheater.svelte draws with DOM + SVG.

import type { CastMember, TheaterBeat, TheaterTimeline } from '../types';
import { formatPhase, formatReason, formatRole, formatWinner } from '../format';

export const SECRET_KINDS = new Set(['mafia_chat', 'jail_chat', 'whisper_secret']);
// Beats with spoken text. Kinds not listed (challenge, night_action, intel) show as a caption card.
export const SPOKEN_KINDS = new Set(['speech', 'reply', 'defense', 'blackmailed', ...SECRET_KINDS]);

export type NightActionVisualKind = 'protect' | 'investigate' | 'attack' | 'other';

/**
 * True when a beat should be staged as a private Night Action / Night Result card in Roles (God) mode.
 * Covers structured `night_action` & `intel` beats as well as legacy `NightActions` diaries from
 * Town active roles (e.g. Doctor protects in replays recorded before `NightActionSubmitted` existed).
 */
export function isNightActionBeat(
  beat: TheaterBeat,
  beats: TheaterBeat[],
  castBy: Record<string, CastMember>
): boolean {
  if (beat.kind === 'night_action' || beat.kind === 'intel') return true;
  if (beat.kind !== 'diary' || beat.phase !== 'NightActions' || !beat.actor_seat || !beat.text.trim()) {
    return false;
  }
  const actor = castBy[beat.actor_seat];
  if (!actor || actor.faction !== 'Town' || actor.role === 'Villager' || actor.role === 'Mayor') {
    return false;
  }
  const hasExplicit = beats.some(
    (other) =>
      other.day === beat.day &&
      other.phase === 'NightActions' &&
      other.actor_seat === beat.actor_seat &&
      (other.kind === 'night_action' || other.kind === 'intel')
  );
  return !hasExplicit;
}

export function classifyNightActionKind(beat: TheaterBeat): NightActionVisualKind {
  const action = (beat.meta?.action ?? '').toLowerCase();
  const intelKind = (beat.meta?.kind ?? '').toUpperCase();
  if (
    action === 'protect' ||
    action === 'guard' ||
    intelKind === 'ATTACK_SURVIVED' ||
    intelKind === 'BODYGUARD_SAVE'
  ) {
    return 'protect';
  }
  if (
    action === 'investigate' ||
    action === 'watch' ||
    action === 'bug' ||
    intelKind === 'SHERIFF_RESULT' ||
    intelKind === 'INVESTIGATOR_RESULT' ||
    intelKind === 'LOOKOUT_RESULT' ||
    intelKind === 'SPY_RESULT' ||
    intelKind === 'CONSIGLIERE_RESULT'
  ) {
    return 'investigate';
  }
  if (
    action === 'mafiakill' ||
    action === 'serialkill' ||
    action === 'vigilanteshoot' ||
    action === 'jailexecute' ||
    action === 'blackmail'
  ) {
    return 'attack';
  }
  return 'other';
}

// Seats evenly spaced by arc length round the table. Percent coordinates of the stage, first seat
// at 12 o'clock, clockwise. `aspect` = stage width / height, so spacing is even in pixels.
// `square` 2 is an ellipse; higher squares the corners off, which fits more seats on a phone.
export function seatRing(n: number, aspect = 1.6, rx = 43, ry = 37, square = 2): Array<{ x: number; y: number }> {
  const bend = (v: number): number => Math.sign(v) * Math.abs(v) ** (2 / square);
  const K = 720;
  const pts: Array<{ x: number; y: number }> = [];
  const cum = [0];
  for (let k = 0; k <= K; k++) {
    const a = -Math.PI / 2 + (k / K) * 2 * Math.PI;
    pts.push({ x: 50 + rx * bend(Math.cos(a)), y: 50 + ry * bend(Math.sin(a)) });
    if (k) cum.push(cum[k - 1] + Math.hypot((pts[k].x - pts[k - 1].x) * aspect, pts[k].y - pts[k - 1].y));
  }
  let k = 0;
  return Array.from({ length: n }, (_, i) => {
    const t = (i / n) * cum[K];
    while (cum[k] < t) k++;
    return pts[k];
  });
}

const SENTENCE_END = /[.!?…]["'”’)\]]*$/;
const CLAUSE_END = /[;:—]$/; // " — " arrives as its own word and stays with the left half

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Replaces internal seat codes (P04, P4, p04, Player 4, Seat P04, "Helena (P02)", "P02 (Helena)")
 * with the seat's character display name for replay readability. Display-only; raw hash-chained
 * bundles remain untouched for verification.
 */
export function humanizeSeatMentions(text: string, castBy: Record<string, CastMember>): string {
  if (!text) return text;
  const seats = Object.values(castBy);
  if (seats.length === 0) return text;

  const lookup = (numStr: string): string | null => {
    const n = Number.parseInt(numStr, 10);
    if (!Number.isFinite(n) || n <= 0) return null;
    const padded = `P${String(n).padStart(2, '0')}`;
    const raw = `P${n}`;
    return castBy[padded]?.display_name ?? castBy[raw]?.display_name ?? null;
  };

  let out = text;

  for (const cm of seats) {
    const m = /^P0?(\d+)$/i.exec(cm.seat_id);
    if (!m || !cm.display_name) continue;
    const num = Number.parseInt(m[1], 10);
    const codePat = `(?:(?:player|seat)\\s+#?)?P0?${num}`;
    const namePat = escapeRegExp(cm.display_name);
    out = out.replace(new RegExp(`\\b(${namePat})\\s*[\\(\\[]\\s*${codePat}\\s*[\\)\\]]`, 'gi'), '$1');
    out = out.replace(new RegExp(`\\b${codePat}\\s*[\\(\\[]\\s*(${namePat})\\s*[\\)\\]]`, 'gi'), '$1');
  }

  out = out.replace(/\b(?:player|seat)\s+#?P?0?([1-9]\d?)\b/gi, (full, num) => lookup(num) ?? full);
  out = out.replace(
    /\b(?:P0?([1-9]\d?)|p0([1-9]))\b/g,
    (full, upperNum, lowerNum) => lookup(upperNum ?? lowerNum) ?? full
  );

  return out;
}

// Break a spoken line into text-message sized pieces, the way a person sends several short texts
// instead of one wall. Splits at sentence ends, then (only for pieces over `max`) at dashes,
// semicolons and colons, then at word boundaries; neighbours are merged back up to `max`.
// Nothing is dropped or reworded: joining the result with spaces gives the whitespace-normalised
// input. Lines the engine cut off mid-sentence (`cutAt`+ characters, no closing punctuation) get
// a trailing "…"; short lines that simply lack a full stop are left as written.
export function splitIntoTexts(text: string, max = 140, cutAt = 400): string[] {
  const words = text.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  if (text.length >= cutAt && !SENTENCE_END.test(words[words.length - 1])) words[words.length - 1] += '…';

  const cut = (parts: string[], closes: (cur: string, w: string) => boolean): string[] =>
    parts.flatMap((part) => {
      if (part.length <= max) return [part];
      const out: string[] = [];
      let cur = '';
      for (const w of part.split(' ')) {
        if (cur && closes(cur, w)) {
          out.push(cur);
          cur = '';
        }
        cur = cur ? `${cur} ${w}` : w;
      }
      return cur ? [...out, cur] : out;
    });

  const lastWord = (s: string): string => s.slice(s.lastIndexOf(' ') + 1);
  let parts = cut([words.join(' ')], (cur) => SENTENCE_END.test(lastWord(cur)));
  parts = cut(parts, (cur) => CLAUSE_END.test(lastWord(cur)));
  parts = cut(parts, (cur, w) => cur.length + 1 + w.length > max);

  const out: string[] = [];
  for (const p of parts) {
    const prev = out[out.length - 1];
    if (prev !== undefined && prev.length + 1 + p.length <= max) out[out.length - 1] = `${prev} ${p}`;
    else out.push(p);
  }
  return out;
}

export interface StageStateSnapshot {
  alive: Record<string, boolean>;
  revealedByTable: Set<string>;
  votes: Record<string, string>;
  activeWhisper: { from: string; to: string; text: string } | null;
  activeLastWill: { seat: string; name: string; role: string; text: string } | null;
  activeJail: { jailor: string; prisoner: string; speaker: string; text: string } | null;
  activeChallenge: { from: string; to: string } | null;
  activeNightAction: { from: string; to: string; kind: NightActionVisualKind } | null;
  mayorRevealed: Set<string>;
}

export function deriveSnapshotAtBeat(timeline: TheaterTimeline, beatIndex: number): StageStateSnapshot {
  const alive: Record<string, boolean> = {};
  const revealedByTable = new Set<string>();
  const votes: Record<string, string> = {};
  const mayorRevealed = new Set<string>();
  let activeWhisper: StageStateSnapshot['activeWhisper'] = null;
  let activeLastWill: StageStateSnapshot['activeLastWill'] = null;
  let activeJail: StageStateSnapshot['activeJail'] = null;
  let activeChallenge: StageStateSnapshot['activeChallenge'] = null;
  let activeNightAction: StageStateSnapshot['activeNightAction'] = null;

  for (const c of timeline.cast) alive[c.seat_id] = true;
  const castBy = Object.fromEntries(timeline.cast.map((c) => [c.seat_id, c]));

  const end = Math.min(beatIndex, timeline.beats.length - 1);
  for (let i = 0; i <= end; i++) {
    const b = timeline.beats[i];
    if (b.kind === 'phase') {
      if (b.phase.includes('Night') || b.phase === 'DayDiscussion') {
        for (const k of Object.keys(votes)) delete votes[k];
      }
      activeWhisper = null;
      activeLastWill = null;
      activeChallenge = null;
      activeNightAction = null;
      if (!b.phase.includes('Jail')) activeJail = null;
    } else if (b.kind === 'nomination' || b.kind === 'vote') {
      if (b.actor_seat && b.target_seat && b.meta?.verdict !== 'INNOCENT' && b.meta?.verdict !== 'ABSTAIN') {
        votes[b.actor_seat] = b.target_seat;
      }
    } else if (b.kind === 'mayor_reveal' && b.actor_seat) {
      mayorRevealed.add(b.actor_seat);
      revealedByTable.add(b.actor_seat);
    } else if (b.kind === 'death' && b.target_seat) {
      alive[b.target_seat] = false;
      if (b.meta?.cleaned !== 'true') {
        revealedByTable.add(b.target_seat);
      }
      if (i === end && b.meta?.last_will) {
        const cm = castBy[b.target_seat];
        activeLastWill = {
          seat: b.target_seat,
          name: cm?.display_name ?? b.target_seat,
          role: formatRole(b.meta?.revealed_role ?? cm?.role ?? 'Unknown'),
          text: humanizeSeatMentions(b.meta.last_will, castBy)
        };
      }
    } else if ((b.kind === 'whisper_announce' || b.kind === 'whisper_secret') && b.actor_seat && b.target_seat) {
      if (i >= end - 1) {
        const prevText: string = activeWhisper !== null ? activeWhisper.text : '';
        activeWhisper = {
          from: b.actor_seat,
          to: b.target_seat,
          text: b.kind === 'whisper_secret' ? humanizeSeatMentions(b.text, castBy) : prevText
        };
      }
    } else if (b.kind === 'challenge' && b.actor_seat && b.target_seat) {
      if (i === end) activeChallenge = { from: b.actor_seat, to: b.target_seat };
    } else if ((b.kind === 'night_action' || b.kind === 'intel') && b.actor_seat && b.target_seat) {
      if (i === end) {
        activeNightAction = {
          from: b.actor_seat,
          to: b.target_seat,
          kind: classifyNightActionKind(b)
        };
      }
    } else if (b.kind === 'jail_chat' && b.actor_seat && b.target_seat) {
      if (i === end) {
        activeJail = {
          jailor: b.meta?.speaker_role === 'JAILOR' ? b.actor_seat : 'Jailor',
          prisoner: b.target_seat,
          speaker: b.actor_seat,
          text: humanizeSeatMentions(b.text, castBy)
        };
      }
    }
  }

  return {
    alive,
    revealedByTable,
    votes,
    activeWhisper,
    activeLastWill,
    activeJail,
    activeChallenge,
    activeNightAction,
    mayorRevealed
  };
}

export function formatBeatCaption(
  beat: TheaterBeat,
  timeline: TheaterTimeline,
  castBy: Record<string, CastMember>,
  godMode: boolean
): { channel: string; headline: string; body: string } {
  const actor = beat.actor_seat ? castBy[beat.actor_seat] : null;
  const target = beat.target_seat ? castBy[beat.target_seat] : null;
  const isPrivateNight =
    beat.kind === 'night_action' ||
    beat.kind === 'intel' ||
    (beat.kind === 'diary' && beat.phase === 'NightActions');
  const isSecret =
    beat.visibility === 'Mafia' ||
    beat.visibility === 'Whisper' ||
    beat.visibility === 'Jail' ||
    isPrivateNight;

  const roleTag = actor ? formatRole(beat.meta?.role ?? actor.role) : '';
  const channel =
    beat.kind === 'mafia_chat'
      ? 'Mafia Backroom'
      : beat.kind === 'jail_chat'
        ? 'Jail Interrogation'
        : beat.kind === 'night_action'
          ? roleTag
            ? `Night Action · ${roleTag}`
            : 'Night Action'
          : beat.kind === 'intel'
            ? beat.meta?.kind === 'ATTACK_SURVIVED' || beat.meta?.kind === 'BODYGUARD_SAVE'
              ? 'Saved in the Dark'
              : roleTag
                ? `Night Result · ${roleTag}`
                : 'Night Intel'
            : beat.kind === 'diary' && beat.phase === 'NightActions'
              ? roleTag
                ? `Night Action · ${roleTag}`
                : 'Night Action'
              : beat.kind === 'defense'
                ? 'Defense on Trial'
                : beat.kind === 'death'
                  ? 'Elimination'
                  : beat.kind === 'verdict'
                    ? 'Final Verdict'
                    : beat.kind === 'mayor_reveal'
                      ? 'Mayor Reveals'
                      : beat.kind === 'whisper_announce' || beat.kind === 'whisper_secret'
                        ? 'Private Whisper'
                        : beat.kind === 'challenge'
                          ? 'Challenge'
                          : beat.kind === 'reply'
                            ? 'Reply'
                            : beat.kind === 'nomination' || beat.kind === 'vote'
                              ? 'Vote Cast'
                              : beat.kind === 'phase'
                                ? formatPhase(beat.phase)
                                : 'Table Discussion';

  const headline = actor ? `${actor.display_name} · ${actor.model_label}` : formatPhase(beat.phase);

  if (isSecret && !godMode) {
    return {
      channel,
      headline,
      body: isPrivateNight
        ? 'Hidden night action. Turn on Roles to see night moves.'
        : 'Private conversation. Turn on Roles to listen in.'
    };
  }
  if (beat.kind === 'night_action' && actor) {
    const action = beat.meta?.action ?? beat.text;
    const actorName = actor.display_name;
    const targetName = target?.display_name ?? beat.target_seat ?? '';
    const selfTarget = beat.target_seat != null && beat.target_seat === beat.actor_seat;
    const bodyByAction: Record<string, string> = {
      Protect: selfTarget ? `${actorName} protected themselves tonight.` : `${actorName} protected ${targetName} tonight.`,
      Investigate: `${actorName} investigated ${targetName} tonight.`,
      Guard: `${actorName} stood guard over ${targetName}.`,
      Watch: `${actorName} watched ${targetName} through the night.`,
      Bug: `${actorName} bugged ${targetName} to track Mafia visits.`,
      VigilanteShoot: `${actorName} took aim at ${targetName}.`,
      MafiaKill: `${actorName} targeted ${targetName} for the Mafia kill.`,
      SerialKill: `${actorName} stalked ${targetName} in the dark.`,
      Blackmail: `${actorName} blackmailed ${targetName}.`,
      JailExecute: `${actorName} ordered the execution of ${targetName}.`,
      Roleblock: `${actorName} distracted ${targetName} for the night.`
    };
    return {
      channel,
      headline,
      body: bodyByAction[action] ?? (targetName ? `${actorName} used ${action} on ${targetName}.` : `${actorName} acted (${action}).`)
    };
  }
  if (beat.kind === 'intel') {
    const clean = humanizeSeatMentions(beat.text, castBy);
    const body =
      actor && beat.meta?.kind === 'ATTACK_SURVIVED'
        ? `${actor.display_name} was attacked, but someone nursed them back to health!`
        : actor && !clean.toLowerCase().includes(actor.display_name.toLowerCase())
          ? `${actor.display_name}: ${clean}`
          : clean;
    return { channel, headline, body };
  }
  if (beat.kind === 'diary' && beat.phase === 'NightActions' && actor) {
    return {
      channel,
      headline,
      body: `${actor.display_name}: ${humanizeSeatMentions(beat.text, castBy)}`
    };
  }
  if (beat.kind === 'verdict') {
    return {
      channel,
      headline: formatWinner(timeline.winner_faction, 'Victory'),
      body: formatReason(timeline.reason)
    };
  }
  if (beat.kind === 'death') {
    const victimName = target?.display_name ?? beat.target_seat ?? 'A player';
    const cause =
      beat.meta?.cause === 'TrialExecution'
        ? 'voted out at trial'
        : beat.meta?.cause === 'MafiaKill'
          ? 'eliminated by the Mafia'
          : beat.meta?.cause === 'SerialKill'
            ? 'eliminated by the Serial Killer'
            : beat.meta?.cause === 'JailExecute'
              ? 'executed by the Jailor'
              : beat.meta?.cause === 'VigilanteShoot'
                ? 'shot by the Vigilante'
                : 'eliminated';
    const flip = beat.meta?.revealed_role ? ` Role revealed: ${formatRole(beat.meta.revealed_role)}.` : '';
    return { channel, headline: `${victimName} Eliminated`, body: `${victimName} was ${cause}.${flip}` };
  }
  if (beat.kind === 'phase') {
    const descMap: Record<string, string> = {
      Night0MafiaIntro: 'The Mafia meet in private to plan their opening bluffs.',
      DayDiscussion: `Day ${beat.day} begins. Players debate claims and look for contradictions.`,
      DayNomination: `Day ${beat.day} nominations open to put a suspect on trial.`,
      DayReply: 'Challenged players answer in turn.',
      DayDefense: 'The accused takes the stand to defend themselves.',
      DayTrialVote: 'The table casts final Guilty or Innocent votes.',
      NightJail: 'The Jailor privately interrogates a detainee under cover of night.',
      NightMafiaChat: 'The Mafia confer in secret to choose tonight’s target.',
      NightActions: 'Night falls as special roles act in the dark.',
      Terminal: 'The table falls silent.'
    };
    return {
      channel,
      headline: `Day ${beat.day} · ${formatPhase(beat.phase)}`,
      body: descMap[beat.phase] ?? `Transitioning to ${formatPhase(beat.phase)}.`
    };
  }
  if (beat.kind === 'vote' && actor && target) {
    const v = (beat.meta?.verdict ?? 'GUILTY').toLowerCase();
    return {
      channel,
      headline,
      body: `${actor.display_name} voted ${v} on ${target.display_name}.`
    };
  }
  if (beat.kind === 'nomination' && actor && target) {
    return {
      channel,
      headline,
      body: `${actor.display_name} nominated ${target.display_name} for trial.`
    };
  }
  if (beat.kind === 'challenge' && actor && target) {
    return { channel, headline, body: `${actor.display_name} called on ${target.display_name}` };
  }
  if (beat.kind === 'mayor_reveal' && actor) {
    return {
      channel,
      headline,
      body: `${actor.display_name} revealed as the Mayor (votes now count 3×).`
    };
  }
  if (beat.kind === 'defense' && actor && !beat.text.trim()) {
    return { channel, headline, body: `${actor.display_name} offered no defense.` };
  }
  if (beat.kind === 'trial_result') {
    const g = beat.meta?.guilty_weight ?? '0';
    const inn = beat.meta?.innocent_weight ?? '0';
    const name = target?.display_name ?? 'The accused';
    return {
      channel: 'Trial Result',
      headline: beat.meta?.convicted === 'true' ? `${name} Convicted` : `${name} Acquitted`,
      body: `Guilty ${g} · Innocent ${inn}`
    };
  }
  if (beat.kind === 'night_summary') {
    const d = Number(beat.meta?.death_count ?? 0);
    const sv = Number(beat.meta?.saved_count ?? 0);
    return {
      channel: 'Dawn',
      headline: d === 0 ? 'A Quiet Night' : d === 1 ? 'One Dead by Morning' : `${d} Dead by Morning`,
      body: sv > 0 ? `${sv} saved in the dark.` : ''
    };
  }
  if (beat.kind === 'jester' && actor) {
    return {
      channel: 'Jester',
      headline: 'The Jester Wins',
      body: `${actor.display_name} wanted to be voted out all along.`
    };
  }
  if (beat.kind === 'whisper_announce' && actor && target) {
    return {
      channel,
      headline,
      body: `${actor.display_name} whispered privately to ${target.display_name}.`
    };
  }
  return {
    channel,
    headline,
    body: humanizeSeatMentions(beat.text, castBy) || formatPhase(beat.phase)
  };
}
