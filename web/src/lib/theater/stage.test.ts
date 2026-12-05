import { describe, expect, it } from 'bun:test';
import {
  classifyNightActionKind,
  deriveSnapshotAtBeat,
  formatBeatCaption,
  humanizeSeatMentions,
  isNightActionBeat,
  seatRing,
  SPOKEN_KINDS,
  splitIntoTexts
} from './stage';
import { formatFaction, formatPhase, formatRuleset, formatTimelineTitle } from '../format';
import { HATS, PROPS, resolvePersona, type PersonaRow } from './personas';
import { GENESIS_HASH, verifyBundleHashChain, canonicalEventJson } from '../api';
import type { CastMember, GameBundleEvent, TheaterBeat, TheaterTimeline } from '../types';

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

describe('Noir round table', () => {
  it('seats 7 and 15 players on stage with room between every pair', () => {
    for (const [n, aspect, min] of [[7, 1.6, 30], [15, 1.6, 15], [7, 0.75, 22], [15, 0.75, 11]]) {
      const ring = seatRing(n, aspect);
      expect(ring).toHaveLength(n);
      for (const p of ring) {
        expect(p.x).toBeGreaterThanOrEqual(0);
        expect(p.x).toBeLessThanOrEqual(100);
        expect(p.y).toBeGreaterThanOrEqual(0);
        expect(p.y).toBeLessThanOrEqual(100);
      }
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          // distance in percent of stage height
          const dist = Math.hypot((ring[i].x - ring[j].x) * aspect, ring[i].y - ring[j].y);
          expect(dist).toBeGreaterThan(min);
        }
      }
    }
  });

  it('gives each model its persona: specific rows beat generic ones, strangers are stable', () => {
    const row = (match: string, sort_order: number, title: string, hat: string): PersonaRow => ({
      match, sort_order, title, vibe: '', hat, prop: 'pipe'
    });
    const rows = [row('gemini-4-argon', 10, 'The Coroner', 'homburg'), row('gemini', 90, 'The Reporter', 'trilby')];
    expect(resolvePersona('ag/Gemini-4-Argon', rows).title).toBe('The Coroner');
    expect(resolvePersona('ag/gemini-3.6-flash', rows).title).toBe('The Reporter');

    const a = resolvePersona('someone/new-model', rows);
    expect(a).toEqual(resolvePersona('someone/new-model', []));
    expect(a.title).toBe('The Stranger');
    expect(HATS).toContain(a.hat);
    expect(PROPS).toContain(a.prop);
    // a DB row with a hat this build cannot draw still renders
    expect(HATS).toContain(resolvePersona('x', [row('x', 1, 'T', 'sombrero')]).hat);
  });
});

describe('Texting-style speech', () => {
  // A real 600-character line, cut mid-word by the engine.
  const long =
    "P06 Sebastian — Spy. N1 bug result: Mafia visited P01, P05, P14. P05 is dead = the kill. So Mafia also spent actions on P01 and P14: Consigliere check and/or Blackmail. P02 Walter publicly claimed Consigliere — a Mafia role — and abstained the P10 nomination, then voted Innocent. Explain that, P02, or you are my nomination. P04 Tabitha: your whisper asked P01 about 'tonight's kill' before any kill existed — kill-slip stands. P15 Oscar: public protective hint, then whispered P04 claiming Investigator only after P01 pressed you — role-swap sus #2. P14 Gideon: Mafia visited you; if you are Town p";
  const norm = (t: string): string => t.trim().split(/\s+/).join(' ');

  it('splits a long line into short texts without losing or rewording anything', () => {
    for (const max of [140, 90, 40]) {
      const texts = splitIntoTexts(long, max);
      expect(texts.length).toBeGreaterThan(3);
      expect(texts.join(' ')).toBe(`${norm(long)}…`);
      for (const t of texts) expect(t.length).toBeLessThanOrEqual(max);
    }
    // prefers sentence ends over arbitrary cuts
    expect(splitIntoTexts(long, 140).filter((t) => /[.…]$/.test(t)).length).toBeGreaterThanOrEqual(4);
  });

  it('marks only cut-off lines with an ellipsis', () => {
    expect(splitIntoTexts(long, 140).filter((t) => t.endsWith('…'))).toHaveLength(1);
    expect(splitIntoTexts(long, 140).at(-1)).toMatch(/…$/);
    expect(splitIntoTexts('I am Town.  Vote   P04!')).toEqual(['I am Town. Vote P04!']);
    expect(splitIntoTexts('he is the Investigator')).toEqual(['he is the Investigator']);
    expect(splitIntoTexts('   ')).toEqual([]);
  });

  it('breaks one endless sentence at dashes, then at words', () => {
    const run = `${'alpha beta gamma delta '.repeat(5)}— ${'epsilon zeta eta theta '.repeat(5)}end.`;
    const texts = splitIntoTexts(run, 140);
    expect(texts[0]).toMatch(/—$/);
    expect(texts.join(' ')).toBe(norm(run));
    expect(splitIntoTexts('x'.repeat(200), 140)).toEqual(['x'.repeat(200)]); // never cuts inside a word
  });
});

describe('classic7_v2 beats', () => {
  const cast = (id: string, name: string): CastMember => ({
    seat_id: id, display_name: name, model_slug: 'm', model_label: 'M', lab: 'l', role: 'Villager',
    faction: 'Town', archetype: '', voice_id: ''
  });
  const beat = (kind: string, over: Partial<TheaterBeat> = {}): TheaterBeat => ({
    id: kind, sequence: 1, day: 1, phase: 'DayDiscussion', kind, visibility: 'Public', actor_seat: 'P01',
    target_seat: 'P02', text: '', meta: {}, duration_ms: 1, t_start_ms: 0, drama_score: 0,
    town_win_prob: 0.5, mafia_win_prob: 0.5, neutral_win_prob: 0, ...over
  });
  const tl = (beats: TheaterBeat[]): TheaterTimeline => ({
    game_id: 'g', ruleset_id: 'classic7_v2', seed: 's', arena: 'RawModel', tip_hash: 'h', total_duration_ms: 1,
    winner_faction: 'VOID', reason: 'x', cast: [cast('P01', 'Ann'), cast('P02', 'Bob')], beats
  });
  const castBy = { P01: cast('P01', 'Ann'), P02: cast('P02', 'Bob') };

  it('captions a challenge as "X called on Y" and links the seats', () => {
    const b = beat('challenge');
    expect(formatBeatCaption(b, tl([b]), castBy, false).body).toBe('Ann called on Bob');
    expect(deriveSnapshotAtBeat(tl([b]), 0).activeChallenge).toEqual({ from: 'P01', to: 'P02' });
  });

  it('speaks replies, labelled as replies', () => {
    expect(SPOKEN_KINDS.has('reply')).toBe(true);
    expect(SPOKEN_KINDS.has('challenge')).toBe(false);
    const b = beat('reply', { actor_seat: 'P02', target_seat: null, text: 'Not me.' });
    expect(formatBeatCaption(b, tl([b]), castBy, false)).toMatchObject({ channel: 'Reply', body: 'Not me.' });
  });

  it('does not throw on an unknown kind', () => {
    const b = beat('future_kind', { text: 'hi' });
    expect(formatBeatCaption(b, tl([b]), castBy, false).body).toBe('hi');
    expect(() => deriveSnapshotAtBeat(tl([b]), 0)).not.toThrow();
  });

  it('labels the new phase, ruleset and void outcome', () => {
    expect(formatPhase('DayReply')).toBe('Replies');
    expect(formatRuleset('classic7_v2')).toBe('Classic 7 v2');
    expect(formatFaction('VOID')).toBe('Void: not counted');
    expect(formatTimelineTitle(tl([]))).toBe('Classic 7 v2 · Void: not counted');
  });
});

describe('In-Browser SHA-256 Event Chain Verifier', () => {
  it('verifies a valid chain and catches single-character payload tampering', async () => {
    const ev1Base: GameBundleEvent = {
      sequence: 1,
      day: 0,
      phase: 'Setup',
      event_type: 'GameCreated',
      visibility: 'Public',
      actor_seat: null,
      target_seat: null,
      data: { ruleset_id: 'salem15_v1', seed: 'test-seed' },
      prev_event_hash: GENESIS_HASH,
      event_hash: ''
    };
    ev1Base.event_hash = await sha256(`${GENESIS_HASH}${canonicalEventJson(ev1Base)}`);

    const ok = await verifyBundleHashChain({ events: [ev1Base], tip_hash: ev1Base.event_hash });
    expect(ok.valid).toBe(true);
    expect(ok.verifiedCount).toBe(1);

    const tampered = { ...ev1Base, data: { ruleset_id: 'salem15_v1', seed: 'TAMPERED' } };
    const bad = await verifyBundleHashChain({ events: [tampered], tip_hash: ev1Base.event_hash });
    expect(bad.valid).toBe(false);
    expect(bad.reason).toBe('event_hash_mismatch');
  });

  it('maps legacy P01..P15 seat mentions back to character names cleanly', () => {
    const castBy: Record<string, CastMember> = {
      P02: { seat_id: 'P02', display_name: 'Helena', model_slug: 'm', model_label: 'M', lab: 'x', role: 'Villager', faction: 'Town', archetype: 'Logic', voice_id: 'V' },
      P03: { seat_id: 'P03', display_name: 'Tabitha', model_slug: 'm', model_label: 'M', lab: 'x', role: 'Villager', faction: 'Town', archetype: 'Logic', voice_id: 'V' },
      P04: { seat_id: 'P04', display_name: 'Lydia', model_slug: 'm', model_label: 'M', lab: 'x', role: 'MafiaGoon', faction: 'Mafia', archetype: 'Deception', voice_id: 'V' },
      P12: { seat_id: 'P12', display_name: 'Victor', model_slug: 'm', model_label: 'M', lab: 'x', role: 'Sheriff', faction: 'Town', archetype: 'Logic', voice_id: 'V' }
    };

    expect(humanizeSeatMentions('Kill P04 tonight; keeps suspicion off P02/P03.', castBy)).toBe(
      'Kill Lydia tonight; keeps suspicion off Helena/Tabitha.'
    );
    expect(humanizeSeatMentions("P04's defense was weak, check Player 2 and Seat P12.", castBy)).toBe(
      "Lydia's defense was weak, check Helena and Victor."
    );
    expect(humanizeSeatMentions('Investigation of Helena (P02): INNOCENT. P03 (Tabitha) agreed.', castBy)).toBe(
      'Investigation of Helena: INNOCENT. Tabitha agreed.'
    );
    // Out-of-cast codes and lowercase non-padded tokens stay untouched.
    expect(humanizeSeatMentions('Ignore P99 and p1.', castBy)).toBe('Ignore P99 and p1.');
  });

  it('stages Town night actions, intel results, and legacy Doctor night diaries in Roles mode', () => {
    const doc: CastMember = {
      seat_id: 'P07', display_name: 'Arthur', model_slug: 'm', model_label: 'M', lab: 'l',
      role: 'Doctor', faction: 'Town', archetype: 'Support', voice_id: 'V'
    };
    const sheriff: CastMember = {
      seat_id: 'P06', display_name: 'Edmund', model_slug: 'm', model_label: 'M', lab: 'l',
      role: 'Sheriff', faction: 'Town', archetype: 'Logic', voice_id: 'V'
    };
    const mafia: CastMember = {
      seat_id: 'P05', display_name: 'Quentin', model_slug: 'm', model_label: 'M', lab: 'l',
      role: 'MafiaGoon', faction: 'Mafia', archetype: 'Deception', voice_id: 'V'
    };
    const castBy: Record<string, CastMember> = { P07: doc, P06: sheriff, P05: mafia };
    const mkBeat = (over: Partial<TheaterBeat>): TheaterBeat => ({
      id: 'b', sequence: 1, day: 1, phase: 'NightActions', kind: 'night_action', visibility: 'Private',
      actor_seat: 'P07', target_seat: 'P06', text: 'Protect', meta: {}, duration_ms: 1600, t_start_ms: 0,
      drama_score: 0.25, town_win_prob: 0.5, mafia_win_prob: 0.5, neutral_win_prob: 0, ...over
    });

    // Structured night_action (v2 future games)
    const protect = mkBeat({ id: 'b-prot', actor_seat: 'P07', target_seat: 'P06', meta: { action: 'Protect', role: 'Doctor' } });
    const inv = mkBeat({
      id: 'b-inv', kind: 'intel', actor_seat: 'P06', target_seat: 'P05',
      text: 'Investigation of Quentin (P05): SUSPICIOUS (MAFIA/SK).', meta: { kind: 'SHERIFF_RESULT' }
    });
    const tl: TheaterTimeline = {
      game_id: 'g-night', ruleset_id: 'classic7_v2', seed: 's', arena: 'RawModel', tip_hash: 'h',
      total_duration_ms: 3500, winner_faction: 'TOWN', reason: 'All Mafia eliminated',
      cast: [doc, sheriff, mafia], beats: [protect, inv]
    };

    expect(isNightActionBeat(protect, tl.beats, castBy)).toBe(true);
    expect(isNightActionBeat(inv, tl.beats, castBy)).toBe(true);
    expect(classifyNightActionKind(protect)).toBe('protect');
    expect(classifyNightActionKind(inv)).toBe('investigate');
    expect(deriveSnapshotAtBeat(tl, 0).activeNightAction).toEqual({ from: 'P07', to: 'P06', kind: 'protect' });
    expect(deriveSnapshotAtBeat(tl, 1).activeNightAction).toEqual({ from: 'P06', to: 'P05', kind: 'investigate' });
    expect(formatBeatCaption(protect, tl, castBy, true)).toMatchObject({
      channel: 'Night Action · Doctor',
      body: 'Arthur protected Edmund tonight.'
    });
    expect(formatBeatCaption(protect, tl, castBy, false).body).toContain('Turn on Roles');
    expect(formatBeatCaption(inv, tl, castBy, true)).toMatchObject({
      channel: 'Night Result · Sheriff',
      body: 'Edmund: Investigation of Quentin: SUSPICIOUS (MAFIA/SK).'
    });

    // Legacy timeline fallback: Doctor diary without NightActionSubmitted is surfaced, Sheriff diary with intel is not, Mafia diary is not.
    const docDiary = mkBeat({ id: 'b-d1', kind: 'diary', actor_seat: 'P07', target_seat: null, text: 'Protecting Edmund tonight.' });
    const sheriffDiary = mkBeat({ id: 'b-d2', kind: 'diary', actor_seat: 'P06', target_seat: null, text: 'Checking Quentin.' });
    const mafiaDiary = mkBeat({ id: 'b-d3', kind: 'diary', actor_seat: 'P05', target_seat: null, text: 'Killing Edmund.' });
    const legacyBeats = [docDiary, sheriffDiary, mafiaDiary, inv];
    expect(isNightActionBeat(docDiary, legacyBeats, castBy)).toBe(true);
    expect(isNightActionBeat(sheriffDiary, legacyBeats, castBy)).toBe(false);
    expect(isNightActionBeat(mafiaDiary, legacyBeats, castBy)).toBe(false);
    expect(formatBeatCaption(docDiary, { ...tl, beats: legacyBeats }, castBy, true)).toMatchObject({
      channel: 'Night Action · Doctor',
      body: 'Arthur: Protecting Edmund tonight.'
    });
  });
});
