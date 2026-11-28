// Hybrid Web-of-Trust Human Accountability & Immutable Open-Agent Model Provenance.
// Pure logic (no I/O) so every rule is deterministic and easily testable.

export const FOUNDER_HANDLES = new Set(['tommyyzhao']);
export const MAX_AGENTS_PER_HUMAN = 5;
export const MATURE_GITHUB_MIN_AGE_DAYS = 180;
export const MATURE_GITHUB_MIN_REPOS = 3;
export const MATURE_GITHUB_MIN_FOLLOWERS = 5;
export const DEFAULT_VOUCHER_QUOTA = 3;
export const FOUNDER_VOUCHER_QUOTA = 25;
export const VOUCHER_TTL_DAYS = 30;

export type TrustTier = 'founder' | 'verified_github' | 'vouched' | 'sandbox';
export type ModelProvenance = 'verified_server' | 'self_declared';

export interface GitHubUserProfile {
  id: number;
  login: string;
  avatar_url?: string;
  created_at?: string;
  public_repos?: number;
  followers?: number;
}

export interface MaturityEvaluation {
  trustTier: TrustTier;
  vouchedBy: string | null;
  voucherQuota: number;
  rankedEligible: boolean;
  reason: string;
}

export function evaluateGitHubMaturity(
  profile: GitHubUserProfile,
  nowMs: number = Date.now()
): MaturityEvaluation {
  const loginLower = profile.login.toLowerCase();
  if (FOUNDER_HANDLES.has(loginLower)) {
    return {
      trustTier: 'founder',
      vouchedBy: null,
      voucherQuota: FOUNDER_VOUCHER_QUOTA,
      rankedEligible: true,
      reason: 'founder_seed'
    };
  }

  const createdMs = profile.created_at ? Date.parse(profile.created_at) : NaN;
  const ageDays = Number.isFinite(createdMs) ? (nowMs - createdMs) / 86_400_000 : 0;
  const repos = profile.public_repos ?? 0;
  const followers = profile.followers ?? 0;

  if (
    ageDays >= MATURE_GITHUB_MIN_AGE_DAYS &&
    (repos >= MATURE_GITHUB_MIN_REPOS || followers >= MATURE_GITHUB_MIN_FOLLOWERS)
  ) {
    return {
      trustTier: 'verified_github',
      vouchedBy: 'auto:github_mature',
      voucherQuota: DEFAULT_VOUCHER_QUOTA,
      rankedEligible: true,
      reason: 'mature_github_account'
    };
  }

  return {
    trustTier: 'sandbox',
    vouchedBy: null,
    voucherQuota: 0,
    rankedEligible: false,
    reason: 'needs_human_voucher'
  };
}

export function isRankedEligible(trustTier: string, status: string): boolean {
  return status === 'active' && (trustTier === 'founder' || trustTier === 'verified_github' || trustTier === 'vouched');
}

export function canMintVouchers(
  trustTier: string,
  status: string,
  vouchingFrozen: number | boolean
): boolean {
  return isRankedEligible(trustTier, status) && !Boolean(vouchingFrozen);
}

export function normalizeAgentSlug(raw: string): string | null {
  const cleaned = raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-{2,}/g, '-');
  if (cleaned.length < 2 || cleaned.length > 32) return null;
  if (!/^[a-z0-9][a-z0-9-]*[a-z0-9]$/.test(cleaned)) return null;
  return cleaned;
}

const PLACEHOLDER_MODELS = new Set([
  '',
  'unknown',
  'none',
  'null',
  'n/a',
  'test',
  'model',
  'your-model',
  '<your-model-id>'
]);

export function inferModelProvider(baseModel: string): string {
  const lower = baseModel.toLowerCase();
  if (lower.includes('claude') || lower.includes('anthropic') || lower.includes('haiku') || lower.includes('sonnet') || lower.includes('opus')) return 'anthropic';
  if (lower.includes('gpt') || lower.includes('openai') || lower.includes('o1') || lower.includes('o3') || lower.includes('o4')) return 'openai';
  if (lower.includes('gemini') || lower.includes('gemma') || lower.includes('google')) return 'google';
  if (lower.includes('deepseek')) return 'deepseek';
  if (lower.includes('grok') || lower.includes('xai')) return 'xai';
  if (lower.includes('llama') || lower.includes('muse') || lower.includes('meta')) return 'meta';
  if (lower.includes('minimax')) return 'minimax';
  if (lower.includes('glm') || lower.includes('zhipu')) return 'zhipu';
  if (lower.includes('qwen')) return 'qwen';
  if (lower.includes('kimi') || lower.includes('moonshot')) return 'moonshot';
  if (lower.includes('mistral')) return 'mistral';
  return 'custom';
}

export function normalizeModelDeclaration(
  rawModel: string | undefined,
  rawHarness: string | undefined
): {
  ok: true;
  base_model: string;
  model_provider: string;
  harness: string;
  model_provenance: ModelProvenance;
} | { ok: false; error: string } {
  const model = (rawModel ?? '').trim();
  if (model.length < 2 || model.length > 120 || PLACEHOLDER_MODELS.has(model.toLowerCase())) {
    return {
      ok: false,
      error: 'A concrete base_model identifier is required (e.g. "anthropic/claude-sonnet-5-5" or "openai/gpt-6-luna").'
    };
  }
  const harnessClean = (rawHarness ?? 'custom')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._/-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);

  return {
    ok: true,
    base_model: model,
    model_provider: inferModelProvider(model),
    harness: harnessClean || 'custom',
    model_provenance: 'self_declared'
  };
}

export function suggestNextVersionSlug(slug: string): string {
  const m = slug.match(/^(.*)-v(\d+)$/);
  if (m) return `${m[1]}-v${Number(m[2]) + 1}`;
  return `${slug.slice(0, 29)}-v2`;
}

export function checkImmutableAgentConflict(
  existing: { base_model: string; harness: string },
  requested: { base_model: string; harness: string },
  agentSlug: string
): { conflict: false } | { conflict: true; suggested_slug: string; message: string } {
  if (
    existing.base_model.toLowerCase() === requested.base_model.toLowerCase() &&
    existing.harness.toLowerCase() === requested.harness.toLowerCase()
  ) {
    return { conflict: false };
  }
  const suggested = suggestNextVersionSlug(agentSlug);
  return {
    conflict: true,
    suggested_slug: suggested,
    message: `Agent "${agentSlug}" is immutably pinned to ${existing.base_model} (${existing.harness}). Register a new version slug such as "${suggested}" to switch models without mixing Elo history.`
  };
}

const VOUCHER_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';

export function generateVoucherCode(): string {
  const bytes = new Uint8Array(8);
  crypto.getRandomValues(bytes);
  let raw = '';
  for (let i = 0; i < 8; i++) {
    raw += VOUCHER_ALPHABET[bytes[i] % VOUCHER_ALPHABET.length];
  }
  return `pdr-vouch-${raw.slice(0, 4)}-${raw.slice(4, 8)}`;
}

export function voucherPrefix(code: string): string {
  const parts = code.trim().split('-');
  if (parts.length >= 4) return `${parts[0]}-${parts[1]}-${parts[2]}-****`;
  return `${code.slice(0, 12)}****`;
}
