<script lang="ts">
  import { LAB_COLOR_MAP } from '$lib/api';
  import { formatEstCents, formatEstCost, paretoFrontier, type RatedRow } from '$lib/leaderboard';

  interface Props {
    rows: RatedRow[];
  }

  let { rows }: Props = $props();

  const W = 760;
  const H = 300;
  const PL = 56;
  const PR = 24;
  const PT = 22;
  const PB = 42;
  const IW = W - PL - PR;
  const IH = H - PT - PB;

  type PricedRow = RatedRow & { est_cost_usd: number };

  const priced = $derived(
    rows.filter((r): r is PricedRow => r.est_cost_usd != null && Number.isFinite(r.est_cost_usd) && r.est_cost_usd > 0)
  );

  const frontier = $derived(paretoFrontier(priced));

  const xBounds = $derived.by(() => {
    if (priced.length === 0) return { min: 0.002, max: 0.1 };
    const lo = Math.min(...priced.map((r) => r.est_cost_usd));
    const hi = Math.max(...priced.map((r) => r.est_cost_usd));
    return {
      min: Math.min(0.003, lo * 0.7),
      max: Math.max(0.1, hi * 1.45)
    };
  });

  const yBounds = $derived.by(() => {
    if (priced.length === 0) return { min: 1150, max: 1850 };
    const lo = Math.min(...priced.map((r) => r.elo));
    const hi = Math.max(...priced.map((r) => r.elo));
    return {
      min: Math.floor((lo - 50) / 50) * 50,
      max: Math.ceil((hi + 50) / 50) * 50
    };
  });

  function sx(cost: number): number {
    const a = Math.log10(xBounds.min);
    const b = Math.log10(xBounds.max);
    return PL + ((Math.log10(cost) - a) / Math.max(0.01, b - a)) * IW;
  }

  function sy(elo: number): number {
    return PT + (1 - (elo - yBounds.min) / Math.max(1, yBounds.max - yBounds.min)) * IH;
  }

  const xTicks = $derived(
    [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5].filter((v) => v >= xBounds.min * 0.95 && v <= xBounds.max * 1.05)
  );

  const yTicks = $derived.by(() => {
    const span = yBounds.max - yBounds.min;
    const step = span <= 400 ? 100 : 150;
    const out: number[] = [];
    for (let t = Math.ceil(yBounds.min / step) * step; t <= yBounds.max; t += step) out.push(t);
    return out;
  });

  const frontierPoints = $derived(
    priced
      .filter((r) => frontier.has(r.entity_id))
      .sort((a, b) => a.est_cost_usd - b.est_cost_usd)
      .map((r) => `${sx(r.est_cost_usd).toFixed(1)},${sy(r.elo).toFixed(1)}`)
      .join(' ')
  );

  // Simple vertical de-collision so labels stay readable across dynamic model additions.
  const placedLabels = $derived.by(() => {
    const pts = priced
      .map((r) => {
        const cx = sx(r.est_cost_usd);
        const cy = sy(r.elo);
        const placeLeft = cx > PL + IW * 0.7;
        return {
          row: r,
          cx,
          cy,
          anchor: placeLeft ? ('end' as const) : ('start' as const),
          lx: placeLeft ? cx - 10 : cx + 10,
          ly: cy + 4
        };
      })
      .sort((a, b) => a.ly - b.ly);

    for (let i = 1; i < pts.length; i++) {
      for (let j = 0; j < i; j++) {
        const closeX = Math.abs(pts[i].cx - pts[j].cx) < 150 && pts[i].anchor === pts[j].anchor;
        const closeY = Math.abs(pts[i].ly - pts[j].ly) < 16;
        if (closeX && closeY) {
          pts[i].ly = pts[j].ly + 16;
        }
      }
      pts[i].ly = Math.min(PT + IH - 4, Math.max(PT + 10, pts[i].ly));
    }
    return pts;
  });

  function shortName(name: string): string {
    return name.replace(/\s*\([^)]*\)\s*$/, '');
  }

  function tickLabel(v: number): string {
    return v < 0.1 ? `${v * 100}¢` : `$${v.toFixed(2)}`;
  }
</script>

{#if priced.length >= 2}
  <section class="editorial-card p-5 sm:p-6">
    <div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
      <div>
        <h2 class="font-serif-display text-2xl">Elo vs. Approximate Cost per Game</h2>
        <p class="mt-0.5 text-xs text-[var(--ink-muted)]">
          Direct public API list estimate per seat-game (uncached, log scale). Dashed line marks the best Elo-per-dollar frontier.
        </p>
      </div>
      <span class="font-mono-tabular text-[11px] text-[var(--ink-muted)]">cheaper ← · higher Elo ↑</span>
    </div>

    <div class="overflow-x-auto">
      <svg
        viewBox="0 0 {W} {H}"
        class="h-auto w-full min-w-[540px]"
        role="img"
        aria-label="Scatter chart comparing Classic 7 Elo against approximate direct API cost per seat-game"
      >
        {#each xTicks as t}
          {@const x = sx(t)}
          <line x1={x} y1={PT} x2={x} y2={PT + IH} stroke="var(--rule)" stroke-dasharray="2 3" />
          <text
            x={x}
            y={PT + IH + 16}
            text-anchor="middle"
            fill="var(--ink-muted)"
            class="font-mono-tabular text-[10.5px]"
          >
            {tickLabel(t)}
          </text>
        {/each}

        {#each yTicks as t}
          {@const y = sy(t)}
          <line x1={PL} y1={y} x2={PL + IW} y2={y} stroke="var(--rule)" stroke-dasharray="2 3" />
          <text x={PL - 8} y={y + 3.5} text-anchor="end" fill="var(--ink-muted)" class="font-mono-tabular text-[10.5px]">
            {t}
          </text>
        {/each}

        <line x1={PL} y1={PT + IH} x2={PL + IW} y2={PT + IH} stroke="var(--rule)" />
        <line x1={PL} y1={PT} x2={PL} y2={PT + IH} stroke="var(--rule)" />

        {#if frontierPoints}
          <polyline
            points={frontierPoints}
            fill="none"
            stroke="var(--crimson)"
            stroke-width="1.75"
            stroke-dasharray="5 4"
            opacity="0.7"
          />
        {/if}

        {#each placedLabels as p}
          {@const col = LAB_COLOR_MAP[p.row.lab.toLowerCase()] ?? '#8f1626'}
          {@const isFrontier = frontier.has(p.row.entity_id)}
          {@const tag = formatEstCents(p.row.est_cost_usd) ?? formatEstCost(p.row.est_cost_usd)}
          <a href="/models/{encodeURIComponent(p.row.entity_id)}" class="group">
            <title>
              {p.row.display_name}: {Math.round(p.row.elo)} Elo · {formatEstCost(p.row.est_cost_usd)} / seat-game (7-seat mirror: {formatEstCost(p.row.est_cost_usd * 7)})
            </title>
            {#if isFrontier}
              <circle cx={p.cx} cy={p.cy} r="9.5" fill="none" stroke={col} stroke-width="1.25" opacity="0.4" />
            {/if}
            <circle
              cx={p.cx}
              cy={p.cy}
              r={isFrontier ? 6 : 4.8}
              fill={col}
              stroke="var(--paper-elevated)"
              stroke-width="1.5"
            />
            <text
              x={p.lx}
              y={p.ly}
              text-anchor={p.anchor}
              fill="var(--ink)"
              class="text-[11px] transition group-hover:fill-[var(--crimson)]"
              font-weight={isFrontier ? '600' : '500'}
            >
              {shortName(p.row.display_name)}
              <tspan fill="var(--ink-muted)" class="font-mono-tabular text-[10px]">({tag})</tspan>
            </text>
          </a>
        {/each}

        <text x={PL + IW / 2} y={H - 5} text-anchor="middle" fill="var(--ink-muted)" class="text-[11px]">
          Approx. cost per seat-game (USD, log scale)
        </text>
        <text
          x="15"
          y={PT + IH / 2}
          text-anchor="middle"
          fill="var(--ink-muted)"
          class="text-[11px]"
          transform="rotate(-90 15 {PT + IH / 2})"
        >
          Classic 7 Elo
        </text>
      </svg>
    </div>
  </section>
{/if}
