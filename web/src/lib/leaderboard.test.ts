import { describe, expect, it } from 'bun:test';
import {
  axisBounds,
  axisTicks,
  barsOverlap,
  formatEstCents,
  formatEstCost,
  formatPercent,
  formatTokenCompact,
  formatWon,
  hasRoleSplit,
  paretoFrontier,
  pickRated,
  reliability,
  settledAbove,
  voidReasonText,
  winRate,
  type RatedRow
} from './leaderboard';

const row = (o: Partial<RatedRow> = {}): RatedRow => ({
  entity_id: 'm/a',
  display_name: 'A',
  lab: 'Lab',
  elo: 1500,
  ci_low: 1400,
  ci_high: 1600,
  games: 21,
  town_games: 15,
  town_wins: 6,
  mafia_games: 6,
  mafia_wins: 3,
  draws: 0,
  calls: 100,
  failed_calls: 0,
  ...o
});

describe('pickRated', () => {
  it('returns null when only old buckets exist', () => {
    expect(pickRated([{ bucket_key: 'overall' }, { bucket_key: 'faction:town' }])).toBeNull();
    expect(pickRated([])).toBeNull();
  });
  it('picks the rated entry among old buckets', () => {
    const rated = { bucket_key: 'rated:classic7_v2', rows: [] } as unknown as ReturnType<typeof pickRated>;
    expect(pickRated([{ bucket_key: 'overall' }, rated as { bucket_key: string }, { bucket_key: 'tier:classic7_v2' }])).toBe(rated);
  });
});

describe('ratios', () => {
  it('reliability', () => {
    expect(reliability(row({ calls: 0, failed_calls: 0 }))).toBeNull();
    expect(reliability(row({ calls: 200, failed_calls: 50 }))).toBe(0.75);
  });
  it('winRate', () => {
    expect(winRate(0, 0)).toBeNull();
    expect(winRate(6, 15)).toBeCloseTo(0.4);
  });
  it('formats', () => {
    expect(formatWon(6, 15)).toBe('40% (6 of 15)');
    expect(formatWon(0, 0)).toBe('—');
    expect(formatPercent(null)).toBe('—');
    expect(formatPercent(0.996)).toBe('99%');
    expect(formatPercent(1)).toBe('100%');
  });
  it('void reasons', () => {
    expect(voidReasonText('no_answer')).toBe('provider gave no answer');
    expect(voidReasonText('weird')).toBe('weird');
  });
});

describe('bars', () => {
  const a = row({ ci_low: 1400, ci_high: 1600 });
  it('overlap', () => {
    expect(barsOverlap(a, row({ ci_low: 1500, ci_high: 1700 }))).toBe(true);
    expect(barsOverlap(a, row({ ci_low: 1600, ci_high: 1700 }))).toBe(true);
    expect(barsOverlap(a, row({ ci_low: 1601, ci_high: 1700 }))).toBe(false);
  });
  it('settledAbove', () => {
    const rows = [
      row({ elo: 1800, ci_low: 1700, ci_high: 1900 }),
      row({ elo: 1500, ci_low: 1400, ci_high: 1600 }),
      row({ elo: 1450, ci_low: 1300, ci_high: 1650 })
    ];
    expect(settledAbove(rows, 0)).toBe(true);
    expect(settledAbove(rows, 1)).toBe(false);
    expect(settledAbove(rows, 2)).toBe(false);
  });
  it('axis covers every bar including Town and Mafia role-split bars', () => {
    const b = axisBounds([
      row({
        ci_low: 1210,
        ci_high: 1855,
        town_elo: 1620,
        town_ci_low: 1120,
        town_ci_high: 2120,
        mafia_elo: 1710,
        mafia_ci_low: 1320,
        mafia_ci_high: 2050
      }),
      row({ ci_low: 1000, ci_high: 1500 })
    ]);
    expect(b.min).toBeLessThanOrEqual(1000);
    expect(b.max).toBeGreaterThanOrEqual(2120);
    expect(hasRoleSplit([row()])).toBe(false);
    expect(
      hasRoleSplit([
        row({
          town_elo: 1600,
          town_ci_low: 1200,
          town_ci_high: 2000,
          mafia_elo: 1700,
          mafia_ci_low: 1400,
          mafia_ci_high: 2000
        })
      ])
    ).toBe(true);
    const t = axisTicks(b);
    expect(t.length).toBeGreaterThan(1);
    expect(t.length).toBeLessThanOrEqual(9);
  });
});

describe('cost estimates', () => {
  it('formats costs and tokens cleanly', () => {
    expect(formatEstCost(null)).toBe('—');
    expect(formatEstCost(0)).toBe('—');
    expect(formatEstCost(0.0087)).toBe('~$0.0087');
    expect(formatEstCost(0.0324)).toBe('~$0.032');
    expect(formatEstCost(0.184)).toBe('~$0.18');
    expect(formatEstCents(0.0087)).toBe('0.87¢');
    expect(formatEstCents(0.0324)).toBe('3.2¢');
    expect(formatEstCents(0.184)).toBeNull();
    expect(formatTokenCompact(23800)).toBe('23.8k');
    expect(formatTokenCompact(850)).toBe('850');
    expect(formatTokenCompact(0)).toBe('—');
  });
  it('identifies the Elo-vs-cost Pareto frontier', () => {
    const f = paretoFrontier([
      row({ entity_id: 'cheap-low', elo: 1450, est_cost_usd: 0.005 }),
      row({ entity_id: 'mid-best', elo: 1800, est_cost_usd: 0.009 }),
      row({ entity_id: 'pricey-dominated', elo: 1700, est_cost_usd: 0.06 }),
      row({ entity_id: 'unpriced', elo: 1900, est_cost_usd: null })
    ]);
    expect([...f]).toEqual(['cheap-low', 'mid-best']);
  });
});
