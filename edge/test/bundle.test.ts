import { describe, it } from 'bun:test';
import assert from 'node:assert/strict';
import {
  GENESIS_HASH,
  canonicalEventJson,
  isIngestRuleset,
  sha256Hex,
  verifyEventChain,
  type BundleEvent
} from '../src/bundle.ts';

type Draft = Omit<BundleEvent, 'sequence' | 'prev_event_hash' | 'event_hash'>;

async function chain(drafts: Draft[]): Promise<{ events: BundleEvent[]; tip: string }> {
  const events: BundleEvent[] = [];
  let prev = GENESIS_HASH;
  for (const [i, d] of drafts.entries()) {
    const base = { ...d, sequence: i + 1 };
    const event_hash = await sha256Hex(`${prev}${canonicalEventJson(base)}`);
    events.push({ ...base, prev_event_hash: prev, event_hash });
    prev = event_hash;
  }
  return { events, tip: prev };
}

const ev = (event_type: string, phase: string, data: Record<string, string> = {}, extra: Partial<Draft> = {}): Draft => ({
  day: 1, phase, event_type, visibility: 'Public', actor_seat: null, target_seat: null, data, ...extra
});

const v1Drafts: Draft[] = [
  ev('GameCreated', 'Setup', { ruleset_id: 'classic7_v1' }),
  ev('PublicMessageSubmitted', 'DayDiscussion', { text: 'hi' }, { actor_seat: 'S1' }),
  ev('GameTerminated', 'GameOver', { winner_faction: 'Town' })
];

const v2Drafts: Draft[] = [
  ev('GameCreated', 'Setup', { ruleset_id: 'classic7_v2', chat_v2: 'true', challenges: 'true', protocol_version: 'v2.0' }),
  ev('PublicMessageSubmitted', 'DayDiscussion', { text: 'hi', cut: 'false' }, { actor_seat: 'S1' }),
  ev('ChallengeIssued', 'DayDiscussion', { round: '2' }, { actor_seat: 'S1', target_seat: 'S2' }),
  ev('ReplySubmitted', 'DayReply', { text: 'no', round: '2', cut: 'false' }, { actor_seat: 'S2' }),
  ev('CallFailed', 'DayReply', { phase: 'DayReply', reason_class: 'time_limit', attempts: '2', fallback: 'Noop' }, { actor_seat: 'S3', visibility: 'Private' }),
  ev('GameVoided', 'GameOver', { reason_class: 'no_answer' }),
  ev('GameTerminated', 'GameOver', { winner_faction: 'VOID' })
];

describe('bundle ingest', () => {
  it('accepts classic7_v1, classic7_v2, salem15_v1; rejects unknown ids', () => {
    for (const id of ['classic7_v1', 'classic7_v2', 'salem15_v1']) assert.equal(isIngestRuleset(id), true);
    for (const id of ['classic7_v3', 'classic7', '', undefined, null, 7]) assert.equal(isIngestRuleset(id), false);
  });

  it('verifies a v1 chain and a v2 chain with new event types, phase, keys and VOID outcome', async () => {
    for (const drafts of [v1Drafts, v2Drafts]) {
      const { events, tip } = await chain(drafts);
      assert.deepEqual(await verifyEventChain(events, tip), { valid: true, failed_sequence: null, reason: null });
    }
  });

  it('still rejects a tampered v2 chain', async () => {
    const { events, tip } = await chain(v2Drafts);
    events[3] = { ...events[3], data: { ...events[3].data, text: 'yes' } };
    assert.equal((await verifyEventChain(events, tip)).reason, 'event_hash_mismatch');
  });

  it('matches the BAML golden SHA-256 vector on C0 control chars', async () => {
    const { events, tip } = await chain([
      ev(
        'PublicMessageSubmitted',
        'DayDiscussion',
        { text: 'Bell\u0007 BS\b FF\f ESC\u001b "quote" \\slash' },
        { actor_seat: 'P01' }
      )
    ]);
    assert.equal(tip, '991d8db78cd99807dabae8291adb74e3615688afe076f5ab8de7deb98991f68a');
    assert.equal((await verifyEventChain(events, tip)).valid, true);
  });
});
