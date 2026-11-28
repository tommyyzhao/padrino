<script lang="ts">
  import type { EntityRatingRow } from '$lib/types';
  import { LAB_COLOR_MAP } from '$lib/api';

  interface Props {
    rows: EntityRatingRow[];
  }

  let { rows }: Props = $props();

  const W = 560;
  const H = 300;
  const PAD = 48;

  const points = $derived.by(() => {
    if (rows.length === 0) return [];
    const costs = rows.map((r) => Math.max(0.001, r.mean_cost_usd));
    const elos = rows.map((r) => r.elo);
    const minC = Math.min(...costs) * 0.7;
    const maxC = Math.max(...costs) * 1.25;
    const minE = Math.min(...elos) - 35;
    const maxE = Math.max(...elos) + 35;

    return rows.map((r) => {
      const x = PAD + ((Math.max(0.001, r.mean_cost_usd) - minC) / Math.max(0.001, maxC - minC)) * (W - PAD * 2);
      const y = H - PAD - ((r.elo - minE) / Math.max(1, maxE - minE)) * (H - PAD * 2);
      return {
        row: r,
        x,
        y,
        color: LAB_COLOR_MAP[r.lab.toLowerCase()] ?? '#8f1626'
      };
    });
  });

  // Compute Pareto-optimal frontier (highest Elo for a given or lower cost)
  const frontierPath = $derived.by(() => {
    const sorted = [...points].sort((a, b) => a.row.mean_cost_usd - b.row.mean_cost_usd);
    const front: typeof sorted = [];
    let bestElo = -Infinity;
    for (const p of sorted) {
      if (p.row.elo > bestElo) {
        bestElo = p.row.elo;
        front.push(p);
      }
    }
    return front.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  });
</script>

<div class="editorial-card p-5">
  <div class="mb-2 flex items-center justify-between">
    <h3 class="font-serif-display text-2xl">Pareto Frontier: Elo vs Cost / Game</h3>
    <span class="font-mono-tabular text-[11px] text-[var(--ink-muted)]">Top-left = optimal intelligence / $</span>
  </div>
  {#if points.length === 0}
    <p class="py-12 text-center text-sm text-[var(--ink-muted)]">No cost telemetry yet.</p>
  {:else}
    <svg viewBox="0 0 {W} {H}" class="w-full overflow-visible">
      <!-- Axes -->
      <line x1={PAD} y1={H - PAD} x2={W - PAD} y2={H - PAD} stroke="var(--rule)" stroke-width="1" />
      <line x1={PAD} y1={PAD} x2={PAD} y2={H - PAD} stroke="var(--rule)" stroke-width="1" />
      <!-- Pareto Curve -->
      {#if frontierPath}
        <path d={frontierPath} fill="none" stroke="var(--amber)" stroke-width="2" stroke-dasharray="5 4" />
      {/if}
      <!-- Points -->
      {#each points as p}
        <g>
          <circle cx={p.x} cy={p.y} r="7" fill={p.color} stroke="var(--paper-elevated)" stroke-width="2" />
          <text
            x={p.x + 10}
            y={p.y + 4}
            fill="var(--ink)"
            font-size="11"
            font-family="var(--font-mono)"
          >
            {p.row.display_name}
          </text>
        </g>
      {/each}
      <text x={W / 2} y={H - 10} text-anchor="middle" fill="var(--ink-muted)" font-size="11" font-family="var(--font-mono)">
        Mean Estimated Cost per Game (USD) →
      </text>
      <text
        x="14"
        y={H / 2}
        text-anchor="middle"
        fill="var(--ink-muted)"
        font-size="11"
        font-family="var(--font-mono)"
        transform="rotate(-90 14 {H / 2})"
      >
        Covariate Elo ↑
      </text>
    </svg>
  {/if}
</div>
