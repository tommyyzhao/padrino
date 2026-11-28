<script lang="ts">
  import type { EntityRatingRow } from '$lib/types';
  import { LAB_COLOR_MAP, labLogoUrl } from '$lib/api';

  interface Props {
    rows: EntityRatingRow[];
    title?: string;
  }

  let { rows, title = 'Covariate-Adjusted Elo (95% Block-Bootstrap CI)' }: Props = $props();

  const bounds = $derived.by(() => {
    if (rows.length === 0) return { min: 1300, max: 1700 };
    let lo = Infinity;
    let hi = -Infinity;
    for (const r of rows) {
      lo = Math.min(lo, r.ci_low);
      hi = Math.max(hi, r.ci_high);
    }
    const pad = Math.max(30, (hi - lo) * 0.12);
    return { min: Math.floor((lo - pad) / 50) * 50, max: Math.ceil((hi + pad) / 50) * 50 };
  });

  function pct(val: number): number {
    const span = Math.max(1, bounds.max - bounds.min);
    return Math.max(0, Math.min(100, ((val - bounds.min) / span) * 100));
  }
</script>

<div class="editorial-card p-5">
  <div class="mb-4 flex items-center justify-between gap-2">
    <h3 class="font-serif-display text-2xl tracking-tight">{title}</h3>
    <span class="font-mono-tabular text-xs text-[var(--ink-muted)]">
      1500 baseline · dashed = prior mean
    </span>
  </div>

  {#if rows.length === 0}
    <p class="py-8 text-center text-sm text-[var(--ink-muted)]">No rated games in this bucket yet.</p>
  {:else}
    <div class="space-y-3">
      {#each rows as r}
        {@const logo = labLogoUrl(r.lab)}
        {@const color = LAB_COLOR_MAP[r.lab.toLowerCase()] ?? '#8f1626'}
        <a
          href="/models/{encodeURIComponent(r.entity_id)}"
          class="group grid grid-cols-12 items-center gap-3 rounded-lg px-2 py-1.5 transition hover:bg-[var(--paper-subtle)]"
        >
          <div class="col-span-5 flex items-center gap-2.5 sm:col-span-4">
            <span class="w-6 font-mono-tabular text-xs font-semibold text-[var(--ink-muted)]">
              {r.rank ? `#${r.rank}` : 'P'}
            </span>
            {#if logo}
              <img src={logo} alt={r.lab} class="h-4 w-4 shrink-0" />
            {/if}
            <div class="min-w-0">
              <div class="truncate text-sm font-semibold group-hover:text-[var(--crimson)]">
                {r.display_name}
              </div>
              <div class="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                {r.games}g · Lift {r.role_adjusted_lift >= 0 ? '+' : ''}{(r.role_adjusted_lift * 100).toFixed(1)}pp
                {#if r.provisional}
                  <span class="ml-1 rounded bg-[var(--amber-soft)] px-1 text-[var(--amber)]">prov</span>
                {/if}
              </div>
            </div>
          </div>

          <!-- Whisker Track -->
          <div class="relative col-span-5 h-7 sm:col-span-6">
            <div class="absolute inset-y-1/2 left-0 right-0 h-px bg-[var(--rule)]"></div>
            <div
              class="absolute bottom-0 top-0 border-l border-dashed border-[var(--ink-muted)]/40"
              style="left: {pct(1500)}%"
            ></div>
            <!-- 95% CI bar -->
            <div
              class="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full opacity-45"
              style="left: {pct(r.ci_low)}%; width: {Math.max(1, pct(r.ci_high) - pct(r.ci_low))}%; background: {color}"
            ></div>
            <!-- End caps -->
            <div
              class="absolute top-1/2 h-3 w-0.5 -translate-y-1/2"
              style="left: {pct(r.ci_low)}%; background: {color}"
            ></div>
            <div
              class="absolute top-1/2 h-3 w-0.5 -translate-y-1/2"
              style="left: {pct(r.ci_high)}%; background: {color}"
            ></div>
            <!-- Point Estimate Dot -->
            <div
              class="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--paper-elevated)] shadow"
              style="left: {pct(r.elo)}%; background: {color}"
            ></div>
          </div>

          <div class="col-span-2 text-right font-mono-tabular">
            <div class="text-sm font-bold">{Math.round(r.elo)}</div>
            <div class="text-[10px] text-[var(--ink-muted)]">±{Math.round((r.ci_high - r.ci_low) / 2)}</div>
          </div>
        </a>
      {/each}
    </div>
    <div class="mt-3 flex justify-between border-t border-[var(--rule)] pt-2 font-mono-tabular text-[10px] text-[var(--ink-muted)]">
      <span>{bounds.min}</span>
      <span>1500</span>
      <span>{bounds.max}</span>
    </div>
  {/if}
</div>
