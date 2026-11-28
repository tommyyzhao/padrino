import type {
  BucketLeaderboard,
  GameBundle,
  GameBundleEvent,
  GameSummary,
  LiveStatusResponse,
  OpenAgentRecord,
  TimelinePayload
} from './types';

export const GENESIS_HASH = '0000000000000000000000000000000000000000000000000000000000000000';

const LAB_LOGO_MAP: Record<string, string> = {
  anthropic: '/logos/claude-color.svg',
  openai: '/logos/openai.svg',
  google: '/logos/gemini-color.svg',
  xai: '/logos/grok.svg',
  deepseek: '/logos/deepseek-color.svg',
  minimax: '/logos/minimax-color.svg',
  meta: '/logos/muse-color.svg',
  zhipu: '/logos/zhipu-color.svg',
  qwen: '/logos/qwen-color.svg',
  mistral: '/logos/mistral-color.svg'
};

export const LAB_COLOR_MAP: Record<string, string> = {
  anthropic: '#D97757',
  openai: '#10A37F',
  google: '#4796E3',
  xai: '#C9CED6',
  deepseek: '#4D6BFE',
  minimax: '#F2405A',
  meta: '#0082FB',
  zhipu: '#3859FF',
  qwen: '#615CED',
  mistral: '#FA520F',
  moonshot: '#8B7AE8',
  community: '#B37D1E'
};

export function labLogoUrl(lab: string): string | null {
  return LAB_LOGO_MAP[lab.toLowerCase()] ?? null;
}

export async function fetchLeaderboard(
  arena = 'RawModel',
  bucket?: string
): Promise<{ arena: string; buckets: BucketLeaderboard[] }> {
  const qs = new URLSearchParams({ arena });
  if (bucket) qs.set('bucket', bucket);
  const r = await fetch(`/api/v1/leaderboard?${qs.toString()}`);
  if (!r.ok) throw new Error(`Leaderboard error ${r.status}`);
  return r.json();
}

export async function fetchGames(params?: {
  ruleset?: string;
  arena?: string;
  sort?: 'drama' | 'recent';
  limit?: number;
}): Promise<{ games: GameSummary[] }> {
  const qs = new URLSearchParams();
  if (params?.ruleset) qs.set('ruleset', params.ruleset);
  if (params?.arena) qs.set('arena', params.arena);
  if (params?.sort) qs.set('sort', params.sort);
  if (params?.limit) qs.set('limit', String(params.limit));
  const r = await fetch(`/api/v1/games?${qs.toString()}`);
  if (!r.ok) throw new Error(`Games error ${r.status}`);
  return r.json();
}

export async function fetchGameDetail(id: string): Promise<GameSummary> {
  const r = await fetch(`/api/v1/games/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error(`Game detail error ${r.status}`);
  return r.json();
}

export async function fetchTimeline(id: string): Promise<TimelinePayload> {
  const r = await fetch(`/api/v1/games/${encodeURIComponent(id)}/timeline`);
  if (!r.ok) throw new Error(`Timeline error ${r.status}`);
  return r.json();
}

export async function fetchBundle(id: string): Promise<GameBundle> {
  const r = await fetch(`/api/v1/games/${encodeURIComponent(id)}/bundle`);
  if (!r.ok) throw new Error(`Bundle error ${r.status}`);
  return r.json();
}

export async function fetchLiveStatus(): Promise<LiveStatusResponse> {
  const r = await fetch('/api/v1/live');
  if (!r.ok) throw new Error(`Live status error ${r.status}`);
  return r.json();
}

export async function fetchAgents(): Promise<{ agents: OpenAgentRecord[] }> {
  const r = await fetch('/api/v1/agents');
  if (!r.ok) throw new Error(`Agents error ${r.status}`);
  return r.json();
}

export async function fetchModelDossier(slug: string): Promise<{
  entity_id: string;
  model_provenance?: 'verified_server' | 'self_declared' | string;
  agent_profile?: OpenAgentRecord | null;
  bucket_ratings: Array<Record<string, unknown>>;
  recent_matches: Array<Record<string, unknown>>;
}> {
  const r = await fetch(`/api/v1/models/${encodeURIComponent(slug)}`);
  if (!r.ok) throw new Error(`Model dossier error ${r.status}`);
  return r.json();
}

export async function requestTtsSynthesis(id: string): Promise<{ ok: boolean; lease_id?: string }> {
  const r = await fetch(`/api/v1/games/${encodeURIComponent(id)}/synthesize-audio`, { method: 'POST' });
  return r.json();
}

// Canonical JSON encoding matching backend/baml_src/ns_core/hash_chain.baml byte-for-byte.
export function canonicalEventJson(ev: GameBundleEvent): string {
  const sortedKeys = Object.keys(ev.data ?? {}).sort();
  const dataJson =
    '{' + sortedKeys.map((k) => `${JSON.stringify(k)}:${JSON.stringify(ev.data[k] ?? '')}`).join(',') + '}';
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

async function sha256Hex(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

// Cryptographically verifies every single event hash from genesis to tip right in the browser!
export async function verifyBundleHashChain(
  bundle: Pick<GameBundle, 'events' | 'tip_hash'>
): Promise<{ valid: boolean; verifiedCount: number; failedSequence: number | null; reason: string | null }> {
  let prev = GENESIS_HASH;
  let seq = 1;
  for (const ev of bundle.events) {
    if (ev.sequence !== seq) {
      return { valid: false, verifiedCount: seq - 1, failedSequence: ev.sequence, reason: 'sequence_gap' };
    }
    if (ev.prev_event_hash !== prev) {
      return { valid: false, verifiedCount: seq - 1, failedSequence: ev.sequence, reason: 'prev_hash_mismatch' };
    }
    const recomputed = await sha256Hex(`${prev}${canonicalEventJson(ev)}`);
    if (recomputed !== ev.event_hash) {
      return { valid: false, verifiedCount: seq - 1, failedSequence: ev.sequence, reason: 'event_hash_mismatch' };
    }
    prev = recomputed;
    seq += 1;
  }
  if (prev !== bundle.tip_hash) {
    return { valid: false, verifiedCount: bundle.events.length, failedSequence: null, reason: 'tip_hash_mismatch' };
  }
  return { valid: true, verifiedCount: bundle.events.length, failedSequence: null, reason: null };
}
