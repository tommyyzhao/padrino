export const RATED_KEY = 'rated:classic7_v2';

export interface RatedRow {
  entity_id: string;
  display_name: string;
  lab: string;
  elo: number;
  ci_low: number;
  ci_high: number;
  games: number;
  town_games: number;
  town_wins: number;
  mafia_games: number;
  mafia_wins: number;
  draws: number;
  calls: number;
  failed_calls: number;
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

/** Shared horizontal Elo axis, rounded out to multiples of 100. */
export function axisBounds(rows: Array<Pick<RatedRow, 'elo' | 'ci_low' | 'ci_high'>>): { min: number; max: number } {
  if (rows.length === 0) return { min: 1000, max: 2000 };
  const lo = Math.min(...rows.map((r) => Math.min(r.ci_low, r.elo)));
  const hi = Math.max(...rows.map((r) => Math.max(r.ci_high, r.elo)));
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
