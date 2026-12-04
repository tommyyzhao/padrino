// Pure bundle-ingest logic (no I/O) so it is testable under node --test.

export const GENESIS_HASH = '0000000000000000000000000000000000000000000000000000000000000000';

// Rulesets whose finished house-runner bundles /desk/ingest accepts.
// Not the same as the matchmaking rulesets: classic7_v2 is not open to outside agents yet.
export const INGEST_RULESETS = new Set(['classic7_v1', 'classic7_v2', 'salem15_v1']);

export function isIngestRuleset(id: unknown): boolean {
  return typeof id === 'string' && INGEST_RULESETS.has(id);
}

export async function sha256Hex(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export interface BundleEvent {
  sequence: number;
  day: number;
  phase: string;
  event_type: string;
  visibility: string;
  actor_seat: string | null;
  target_seat: string | null;
  data: Record<string, string>;
  prev_event_hash: string;
  event_hash: string;
}

export function canonicalEventJson(ev: Omit<BundleEvent, 'prev_event_hash' | 'event_hash'>): string {
  const sortedDataKeys = Object.keys(ev.data ?? {}).sort();
  const dataJson =
    '{' + sortedDataKeys.map((k) => `${JSON.stringify(k)}:${JSON.stringify(ev.data[k] ?? '')}`).join(',') + '}';
  return (
    '{' +
    [
      `"actor_seat":${ev.actor_seat === null ? 'null' : JSON.stringify(ev.actor_seat)}`,
      `"data":${dataJson}`,
      `"day":${ev.day}`,
      `"event_type":${JSON.stringify(ev.event_type)}`,
      `"phase":${JSON.stringify(ev.phase)}`,
      `"sequence":${ev.sequence}`,
      `"target_seat":${ev.target_seat === null ? 'null' : JSON.stringify(ev.target_seat)}`,
      `"visibility":${JSON.stringify(ev.visibility)}`
    ].join(',') +
    '}'
  );
}

// No allow-list of event types, phases or data keys: only sequence, prev-hash and hash are checked.
export async function verifyEventChain(
  events: BundleEvent[],
  expectedTip: string
): Promise<{ valid: boolean; failed_sequence: number | null; reason: string | null }> {
  let prev = GENESIS_HASH;
  let seq = 1;
  for (const ev of events) {
    if (ev.sequence !== seq) return { valid: false, failed_sequence: ev.sequence, reason: 'sequence_gap' };
    if (ev.prev_event_hash !== prev) return { valid: false, failed_sequence: ev.sequence, reason: 'prev_hash_mismatch' };
    const recomputed = await sha256Hex(`${prev}${canonicalEventJson(ev)}`);
    if (recomputed !== ev.event_hash) return { valid: false, failed_sequence: ev.sequence, reason: 'event_hash_mismatch' };
    prev = recomputed;
    seq += 1;
  }
  if (prev !== expectedTip) return { valid: false, failed_sequence: null, reason: 'tip_hash_mismatch' };
  return { valid: true, failed_sequence: null, reason: null };
}
