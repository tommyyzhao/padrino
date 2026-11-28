import { describe, expect, it } from 'vitest';
import { auditStageLayout } from './stage';
import { GENESIS_HASH, verifyBundleHashChain, canonicalEventJson } from '../api';
import type { CastMember, GameBundleEvent } from '../types';

function makeCast(n: number): CastMember[] {
  return Array.from({ length: n }, (_, i) => ({
    seat_id: i + 1 < 10 ? `P0${i + 1}` : `P${i + 1}`,
    display_name: `Player${i + 1}`,
    model_slug: `lab/model-${i}`,
    model_label: `Frontier Model ${i + 1}`,
    lab: 'anthropic',
    role: i < 2 ? 'MafiaGoon' : 'Villager',
    faction: i < 2 ? 'Mafia' : 'Town',
    archetype: i < 2 ? 'Deception' : 'Rhetoric',
    voice_id: 'Gacrux'
  }));
}

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

describe('Noir Theater Stage Layout Audit', () => {
  it('renders Classic 7 with zero seat overlaps and zero out-of-bounds cards', () => {
    const audit = auditStageLayout(makeCast(7));
    expect(audit.overlaps).toEqual([]);
    expect(audit.outOfBounds).toEqual([]);
  });

  it('renders Full Salem 15 with zero seat overlaps and zero out-of-bounds cards', () => {
    const audit = auditStageLayout(makeCast(15));
    expect(audit.overlaps).toEqual([]);
    expect(audit.outOfBounds).toEqual([]);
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
