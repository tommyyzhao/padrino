export const RATED_KEY = 'rated:classic7_v2';

export interface RatedRow {
  entity_id: string;
  display_name: string;
  lab: string;
  elo: number;
  ci_low: number;
  ci_high: number;
  town_elo?: number | null;
  town_ci_low?: number | null;
  town_ci_high?: number | null;
  mafia_elo?: number | null;
  mafia_ci_low?: number | null;
  mafia_ci_high?: number | null;
  games: number;
  town_games: number;
  town_wins: number;
  mafia_games: number;
  mafia_wins: number;
  draws: number;
  calls: number;
  failed_calls: number;
  avg_input_tokens?: number;
  avg_output_tokens?: number;
  est_cost_usd?: number | null;
  input_price_per_m?: number | null;
  output_price_per_m?: number | null;
}

export interface RatedBoard {
  bucket_key: string;
  bucket_label: string;
  arena: string;
  ruleset_id: string;
  total_games: number;
  sets_complete: number;
  games_in_progress: number;
  bar_method: 'formula' | 'resample' | string;
  prior_sd_elo: number;
  void_games: Array<{ game_id: string; reason_class: string }>;
  rows: RatedRow[];
  computed_at?: string;
}

/** The rated entry, or null. Every other bucket key is ignored. */
export function pickRated(buckets: Array<{ bucket_key: string }> | null | undefined): RatedBoard | null {
  return (buckets?.find((b) => b.bucket_key === RATED_KEY) as RatedBoard | undefined) ?? null;
}

export function reliability(r: Pick<RatedRow, 'calls' | 'failed_calls'>): number | null {
  return r.calls > 0 ? 1 - r.failed_calls / r.calls : null;
}

export function winRate(wins: number, games: number): number | null {
  return games > 0 ? wins / games : null;
}

/** Whole percent; never shows 100% unless the value is exactly 1. */
export function formatPercent(v: number | null): string {
  if (v === null) return '—';
  return `${Math.min(Math.round(v * 100), v < 1 ? 99 : 100)}%`;
}

export function formatWon(wins: number, games: number): string {
  const w = winRate(wins, games);
  return w === null ? '—' : `${formatPercent(w)} (${wins} of ${games})`;
}

const VOID_TEXT: Record<string, string> = {
  no_answer: 'provider gave no answer',
  time_limit: 'provider ran out of time',
  unusable_answer: 'provider gave an answer that could not be used'
};
export function voidReasonText(reason: string): string {
  return VOID_TEXT[reason] ?? reason;
}

export function barsOverlap(a: Pick<RatedRow, 'ci_low' | 'ci_high'>, b: Pick<RatedRow, 'ci_low' | 'ci_high'>): boolean {
  return a.ci_low <= b.ci_high && b.ci_low <= a.ci_high;
}

/** True when row i's bar lies wholly above row i+1's bar. False for the last row. */
export function settledAbove(rows: RatedRow[], i: number): boolean {
  const next = rows[i + 1];
  return !!next && !barsOverlap(rows[i], next) && rows[i].ci_low > next.ci_high;
}

export function hasRoleSplit(
  rows: Array<Pick<RatedRow, 'town_elo' | 'town_ci_low' | 'town_ci_high' | 'mafia_elo' | 'mafia_ci_low' | 'mafia_ci_high'>>
): boolean {
  return rows.some(
    (r) =>
      r.town_elo != null &&
      r.town_ci_low != null &&
      r.town_ci_high != null &&
      r.mafia_elo != null &&
      r.mafia_ci_low != null &&
      r.mafia_ci_high != null
  );
}

/** Shared horizontal Elo axis, rounded out to multiples of 100. */
export function axisBounds(
  rows: Array<
    Pick<
      RatedRow,
      'elo' | 'ci_low' | 'ci_high' | 'town_elo' | 'town_ci_low' | 'town_ci_high' | 'mafia_elo' | 'mafia_ci_low' | 'mafia_ci_high'
    >
  >
): { min: number; max: number } {
  if (rows.length === 0) return { min: 1000, max: 2000 };
  const vals: number[] = [];
  for (const r of rows) {
    vals.push(r.ci_low, r.elo, r.ci_high);
    if (r.town_ci_low != null) vals.push(r.town_ci_low);
    if (r.town_elo != null) vals.push(r.town_elo);
    if (r.town_ci_high != null) vals.push(r.town_ci_high);
    if (r.mafia_ci_low != null) vals.push(r.mafia_ci_low);
    if (r.mafia_elo != null) vals.push(r.mafia_elo);
    if (r.mafia_ci_high != null) vals.push(r.mafia_ci_high);
  }
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  return { min: Math.floor(lo / 100) * 100, max: Math.ceil(hi / 100) * 100 };
}

export function axisTicks({ min, max }: { min: number; max: number }): number[] {
  const step = [100, 200, 500, 1000].find((s) => (max - min) / s <= 6) ?? 1000;
  const ticks: number[] = [];
  for (let t = Math.ceil(min / step) * step; t <= max; t += step) ticks.push(t);
  return ticks;
}

export function formatComputed(iso: string | undefined): string | null {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return null;
  return `${d.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

/** Approximate direct-API cost per seat-game, e.g. "~$0.0087", "~$0.032", "~$0.18". */
export function formatEstCost(usd: number | null | undefined): string {
  if (usd == null || !Number.isFinite(usd) || usd <= 0) return '—';
  if (usd < 0.01) return `~$${usd.toFixed(4)}`;
  if (usd < 0.1) return `~$${usd.toFixed(3)}`;
  return `~$${usd.toFixed(2)}`;
}

/** Sub-dollar cost in cents for quick scanning, e.g. "0.87¢" or "3.2¢". */
export function formatEstCents(usd: number | null | undefined): string | null {
  if (usd == null || !Number.isFinite(usd) || usd <= 0 || usd >= 0.1) return null;
  const cents = usd * 100;
  return cents < 1 ? `${cents.toFixed(2)}¢` : `${cents.toFixed(1)}¢`;
}

/** Compact token count, e.g. "23.8k" or "850". */
export function formatTokenCompact(tokens: number | null | undefined): string {
  if (tokens == null || !Number.isFinite(tokens) || tokens <= 0) return '—';
  if (tokens >= 1000) return `${(tokens / 1000).toFixed(1)}k`;
  return String(Math.round(tokens));
}

/** Returns entity_ids on the Elo-vs-cost Pareto frontier (cheaper and higher Elo). */
export function paretoFrontier(rows: Array<Pick<RatedRow, 'entity_id' | 'elo' | 'est_cost_usd'>>): Set<string> {
  const priced = rows
    .filter((r): r is Pick<RatedRow, 'entity_id' | 'elo'> & { est_cost_usd: number } =>
      r.est_cost_usd != null && Number.isFinite(r.est_cost_usd) && r.est_cost_usd > 0
    )
    .sort((a, b) => a.est_cost_usd - b.est_cost_usd || b.elo - a.elo);
  const frontier = new Set<string>();
  let bestElo = -Infinity;
  for (const r of priced) {
    if (r.elo > bestElo) {
      frontier.add(r.entity_id);
      bestElo = r.elo;
    }
  }
  return frontier;
}
