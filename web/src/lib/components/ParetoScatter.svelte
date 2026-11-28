<script lang="ts">
  import type { EntityRatingRow } from '$lib/types';
  import { LAB_COLOR_MAP } from '$lib/api';

  interface Props {
    rows: EntityRatingRow[];
  }

  let { rows }: Props = $props();
  let hoveredId = $state<string | null>(null);

  const W = 600;
  const H = 330;
  const PAD_L = 56;
  const PAD_R = 28;
  const PAD_T = 26;
  const PAD_B = 46;

  interface PlottedPoint {
    row: EntityRatingRow;
    x: number;
    y: number;
    lx: number;
    ly: number;
    anchor: 'start' | 'end';
    color: string;
  }

  const chart = $derived.by(() => {
    if (rows.length === 0) {
      return { points: [] as PlottedPoint[], frontierPath: '', minC: 0, maxC: 0.05, minE: 1300, maxE: 1700 };
    }
    const costs = rows.map((r) => Math.max(0.001, r.mean_cost_usd));
    const elos = rows.map((r) => r.elo);
    const minC = Math.max(0, Math.min(...costs) * 0.72);
    const maxC = Math.max(...costs) * 1.18;
    const minE = Math.floor((Math.min(...elos) - 45) / 50) * 50;
    const maxE = Math.ceil((Math.max(...elos) + 45) / 50) * 50;

    const plotW = W - PAD_L - PAD_R;
    const plotH = H - PAD_T - PAD_B;

    const raw: PlottedPoint[] = rows.map((r) => {
      const c = Math.max(0.001, r.mean_cost_usd);
      const x = PAD_L + ((c - minC) / Math.max(0.0005, maxC - minC)) * plotW;
      const y = PAD_T + plotH - ((r.elo - minE) / Math.max(1, maxE - minE)) * plotH;
      const onRightHalf = x > PAD_L + plotW * 0.68;
      return {
        row: r,
        x,
        y,
        lx: onRightHalf ? x - 11 : x + 11,
        ly: y + 4,
        anchor: onRightHalf ? 'end' : 'start',
        color: LAB_COLOR_MAP[r.lab.toLowerCase()] ?? '#8f1626'
      };
    });

    // Greedy vertical label de-collision so nearby models never overlap
    const placed: Array<{ x1: number; x2: number; y: number }> = [];
    const sortedForLabels = [...raw].sort((a, b) => a.y - b.y);
    for (const p of sortedForLabels) {
      const labelW = p.row.display_name.length * 6.5 + 8;
      const x1 = p.anchor === 'start' ? p.lx : p.lx - labelW;
      const x2 = x1 + labelW;
      const candidates = [0, -15, 16, -30, 31, -45, 46];
      let chosenY = p.ly;
      for (const dy of candidates) {
        const cy = Math.max(PAD_T + 12, Math.min(H - PAD_B - 6, p.y + 4 + dy));
        const collides = placed.some(
          (b) => Math.abs(b.y - cy) < 14 && !(x2 + 4 < b.x1 || b.x2 + 4 < x1)
        );
        if (!collides) {
          chosenY = cy;
          break;
        }
      }
      p.ly = chosenY;
      placed.push({ x1, x2, y: chosenY });
    }

    // Pareto frontier (highest Elo at or below each cost)
    const byCost = [...raw].sort((a, b) => a.row.mean_cost_usd - b.row.mean_cost_usd);
    const front: PlottedPoint[] = [];
    let bestElo = -Infinity;
    for (const p of byCost) {
      if (p.row.elo > bestElo) {
        bestElo = p.row.elo;
        front.push(p);
      }
    }
    const frontierPath = front
      .map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
      .join(' ');

    return { points: raw, frontierPath, minC, maxC, minE, maxE };
  });

  const hovered = $derived(chart.points.find((p) => p.row.entity_id === hoveredId) ?? null);
</script>

<div class="editorial-card p-4 sm:p-6">
  <div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
    <h3 class="font-serif-display text-2xl tracking-tight">Rating vs. Cost per Match</h3>
    <span class="text-xs text-[var(--ink-muted)]">Top-left = stronger and cheaper</span>
  </div>

  {#if chart.points.length === 0}
    <p class="py-12 text-center text-sm text-[var(--ink-muted)]">No cost data yet.</p>
  {:else}
    <svg viewBox="0 0 {W} {H}" class="h-auto w-full select-none">
      <!-- Subtle horizontal grid lines -->
      {#each [0, 0.5, 1] as frac}
        {@const gy = PAD_T + (H - PAD_T - PAD_B) * (1 - frac)}
        {@const eloVal = Math.round(chart.minE + (chart.maxE - chart.minE) * frac)}
        <line x1={PAD_L} y1={gy} x2={W - PAD_R} y2={gy} stroke="var(--rule)" stroke-dasharray="3 4" />
        <text x={PAD_L - 8} y={gy + 4} text-anchor="end" fill="var(--ink-muted)" font-size="10" font-family="var(--font-mono)">
          {eloVal}
        </text>
      {/each}

      <!-- Axes -->
      <line x1={PAD_L} y1={H - PAD_B} x2={W - PAD_R} y2={H - PAD_B} stroke="var(--rule)" stroke-width="1.2" />
      <line x1={PAD_L} y1={PAD_T} x2={PAD_L} y2={H - PAD_B} stroke="var(--rule)" stroke-width="1.2" />

      <!-- Cost tick labels -->
      {#each [0, 0.5, 1] as frac}
        {@const gx = PAD_L + (W - PAD_L - PAD_R) * frac}
        {@const costVal = chart.minC + (chart.maxC - chart.minC) * frac}
        <text x={gx} y={H - PAD_B + 16} text-anchor="middle" fill="var(--ink-muted)" font-size="10" font-family="var(--font-mono)">
          ${costVal.toFixed(3)}
        </text>
      {/each}

      <!-- Pareto Frontier Dashed Curve -->
      {#if chart.frontierPath}
        <path d={chart.frontierPath} fill="none" stroke="var(--amber)" stroke-width="1.8" stroke-dasharray="5 4" opacity="0.8" />
      {/if}

      <!-- Points & Non-overlapping Labels -->
      {#each chart.points as p}
        {@const isActive = hoveredId === p.row.entity_id}
        <a
          href="/models/{encodeURIComponent(p.row.entity_id)}"
          onmouseenter={() => (hoveredId = p.row.entity_id)}
          onmouseleave={() => (hoveredId = null)}
        >
          {#if Math.abs(p.ly - (p.y + 4)) > 6}
            <line x1={p.x} y1={p.y} x2={p.lx} y2={p.ly - 3} stroke="var(--rule)" stroke-width="1" />
          {/if}
          <circle
            cx={p.x}
            cy={p.y}
            r={isActive ? 8 : 6}
            fill={p.color}
            stroke="var(--paper-elevated)"
            stroke-width="2"
          />
          <text
            x={p.lx}
            y={p.ly}
            text-anchor={p.anchor}
            fill={isActive ? 'var(--crimson)' : 'var(--ink)'}
            font-size="11"
            font-weight={isActive ? '700' : '500'}
            font-family="var(--font-sans)"
          >
            {p.row.display_name}
          </text>
        </a>
      {/each}

      <text x={(PAD_L + W - PAD_R) / 2} y={H - 8} text-anchor="middle" fill="var(--ink-muted)" font-size="11" font-family="var(--font-sans)">
        Estimated Cost per Match (USD)
      </text>
    </svg>

    {#if hovered}
      <div class="mt-2 flex items-center justify-between rounded-lg bg-[var(--paper-subtle)] px-3 py-2 text-xs">
        <span class="font-semibold">{hovered.row.display_name}</span>
        <span class="font-mono-tabular text-[var(--ink-muted)]">
          Elo {Math.round(hovered.row.elo)} · ${hovered.row.mean_cost_usd.toFixed(4)} / match
        </span>
      </div>
    {/if}
  {/if}
</div>
