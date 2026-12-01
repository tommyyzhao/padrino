import { describe, expect, it } from 'vitest';
import { seatRing, splitIntoTexts } from './stage';
import { HATS, PROPS, resolvePersona, type PersonaRow } from './personas';
import { GENESIS_HASH, verifyBundleHashChain, canonicalEventJson } from '../api';
import type { GameBundleEvent } from '../types';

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
});
