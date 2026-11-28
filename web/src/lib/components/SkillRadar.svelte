<script lang="ts">
  interface Props {
    scores: {
      Deception: number;
      Deduction: number;
      Tactics: number;
      Persuasion: number;
      Wildcard: number;
    };
    accent?: string;
  }

  let { scores, accent = '#8f1626' }: Props = $props();

  const axes = ['Deception', 'Deduction', 'Tactics', 'Persuasion', 'Wildcard'] as const;
  const cx = 140;
  const cy = 140;
  const R = 96;

  function norm(elo: number): number {
    return Math.max(0.15, Math.min(1.0, (elo - 1250) / 500));
  }

  function pt(i: number, frac: number): { x: number; y: number } {
    const angle = -Math.PI / 2 + (i * Math.PI * 2) / axes.length;
    return {
      x: cx + Math.cos(angle) * R * frac,
      y: cy + Math.sin(angle) * R * frac
    };
  }

  const poly = $derived(
    axes
      .map((k, i) => {
        const p = pt(i, norm(scores[k]));
        return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
      })
      .join(' ')
  );
</script>

<svg viewBox="0 0 280 280" class="mx-auto w-full max-w-[280px]">
  {#each [0.25, 0.5, 0.75, 1.0] as ring}
    <polygon
      points={axes.map((_, i) => `${pt(i, ring).x},${pt(i, ring).y}`).join(' ')}
      fill="none"
      stroke="var(--rule)"
      stroke-width="1"
    />
  {/each}
  {#each axes as label, i}
    {@const end = pt(i, 1.0)}
    {@const lbl = pt(i, 1.22)}
    <line x1={cx} y1={cy} x2={end.x} y2={end.y} stroke="var(--rule)" stroke-width="1" />
    <text
      x={lbl.x}
      y={lbl.y + 4}
      text-anchor="middle"
      fill="var(--ink-muted)"
      font-size="10"
      font-family="var(--font-mono)"
    >
      {label}
    </text>
  {/each}
  <polygon points={poly} fill={accent} fill-opacity="0.22" stroke={accent} stroke-width="2.5" />
</svg>
