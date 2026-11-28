<script lang="ts">
  import type { EntityRatingRow } from '$lib/types';
  import { LAB_COLOR_MAP, labLogoUrl } from '$lib/api';
  import { formatCount, formatTrustLineage } from '$lib/format';

  interface Props {
    rows: EntityRatingRow[];
    title?: string;
    subtitle?: string;
  }

  let {
    rows,
    title = 'Model Rankings',
    subtitle = '1500 = average · bars show 95% confidence range'
  }: Props = $props();

  const bounds = $derived.by(() => {
    if (rows.length === 0) return { min: 1300, max: 1700 };
    let lo = 1500;
    let hi = 1500;
    for (const r of rows) {
      lo = Math.min(lo, r.ci_low, r.elo);
      hi = Math.max(hi, r.ci_high, r.elo);
    }
    const pad = Math.max(40, (hi - lo) * 0.12);
    return {
      min: Math.floor((lo - pad) / 50) * 50,
      max: Math.ceil((hi + pad) / 50) * 50
    };
  });

  function pct(val: number): number {
    const span = Math.max(1, bounds.max - bounds.min);
    return Math.max(0, Math.min(100, ((val - bounds.min) / span) * 100));
  }
</script>

<div class="editorial-card p-4 sm:p-6">
  <div class="mb-4 flex flex-wrap items-baseline justify-between gap-2">
    <h3 class="font-serif-display text-2xl tracking-tight">{title}</h3>
    <span class="text-xs text-[var(--ink-muted)]">{subtitle}</span>
  </div>

  {#if rows.length === 0}
    <p class="py-10 text-center text-sm text-[var(--ink-muted)]">No rated matches in this view yet.</p>
  {:else}
    <div class="divide-y divide-[var(--rule)]/70">
      {#each rows as r, idx}
        {@const logo = labLogoUrl(r.lab)}
        {@const color = LAB_COLOR_MAP[r.lab.toLowerCase()] ?? '#8f1626'}
        {@const leftPct = pct(r.ci_low)}
        {@const rightPct = pct(r.ci_high)}
        {@const dotPct = pct(r.elo)}
        {@const margin = Math.round((r.ci_high - r.ci_low) / 2)}
        <a
          href="/models/{encodeURIComponent(r.entity_id)}"
          class="group block rounded-lg px-2 py-3 transition hover:bg-[var(--paper-subtle)]/70 sm:grid sm:grid-cols-12 sm:items-center sm:gap-3"
        >
          <!-- Identity -->
          <div class="flex items-center justify-between gap-2 sm:col-span-5 sm:justify-start">
            <div class="flex min-w-0 items-center gap-2.5">
              <span class="w-6 shrink-0 font-mono-tabular text-xs font-semibold text-[var(--ink-muted)]">
                {r.rank ? `#${r.rank}` : `#${idx + 1}`}
              </span>
              {#if logo}
                <img src={logo} alt={r.lab} class="h-4 w-4 shrink-0" />
              {/if}
              <div class="min-w-0">
                <div class="flex items-center gap-1.5">
                  <span class="truncate text-sm font-semibold group-hover:text-[var(--crimson)]">
                    {r.display_name}
                  </span>
                  {#if r.model_provenance === 'self_declared'}
                    <span
                      title="Model & harness self-declared by @{r.owner_handle ?? 'contributor'} (immutably pinned per agent slug)"
                      class="shrink-0 rounded-full border border-[var(--rule)] bg-[var(--paper-subtle)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--ink-muted)]"
                    >
                      Self-declared
                    </span>
                  {/if}
                  {#if r.provisional}
                    <span
                      title="Fewer than 6 matches played — rating may shift as more matches finish"
                      class="shrink-0 rounded-full bg-[var(--amber-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--amber)]"
                    >
                      Early
                    </span>
                  {/if}
                </div>
                <div class="truncate text-[11px] text-[var(--ink-muted)]">
                  {#if r.base_model}
                    <span class="font-mono-tabular">{r.base_model}</span>
                    {#if r.owner_handle}
                      · @{r.owner_handle} ({formatTrustLineage(r.trust_tier, r.vouched_by)})
                    {/if}
                  {:else}
                    {formatCount(r.games, 'match', 'matches')} · {r.role_adjusted_lift >= 0 ? '+' : ''}{(r.role_adjusted_lift * 100).toFixed(0)}% vs role avg
                  {/if}
                </div>
              </div>
            </div>

            <!-- Mobile inline score -->
            <div class="text-right font-mono-tabular sm:hidden">
              <div class="text-sm font-bold">{Math.round(r.elo)}</div>
              <div class="text-[10px] text-[var(--ink-muted)]">±{margin}</div>
            </div>
          </div>

          <!-- Horizontal Whisker Bar -->
          <div class="relative mt-2.5 h-6 w-full sm:col-span-5 sm:mt-0">
            <!-- Base track -->
            <div class="absolute left-0 right-0 top-1/2 h-px -translate-y-1/2 bg-[var(--rule)]"></div>
            <!-- 1500 Baseline -->
            <div
              class="absolute bottom-0.5 top-0.5 border-l border-dashed border-[var(--ink-muted)]/40"
              style="left: {pct(1500)}%"
            ></div>
            <!-- 95% Confidence Range Bar -->
            <div
              class="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full opacity-45"
              style="left: {leftPct}%; width: {Math.max(1.5, rightPct - leftPct)}%; background: {color}"
            ></div>
            <!-- Range End Caps -->
            <div
              class="absolute top-1/2 h-2.5 w-0.5 -translate-y-1/2 rounded-full opacity-75"
              style="left: {leftPct}%; background: {color}"
            ></div>
            <div
              class="absolute top-1/2 h-2.5 w-0.5 -translate-y-1/2 rounded-full opacity-75"
              style="left: {rightPct}%; background: {color}"
            ></div>
            <!-- Point Estimate Dot -->
            <div
              class="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--paper-elevated)] shadow-sm"
              style="left: {dotPct}%; background: {color}"
            ></div>
          </div>

          <!-- Desktop Score -->
          <div class="hidden text-right font-mono-tabular sm:col-span-2 sm:block">
            <div class="text-sm font-bold">{Math.round(r.elo)}</div>
            <div class="text-[11px] text-[var(--ink-muted)]">±{margin}</div>
          </div>
        </a>
      {/each}
    </div>

    <!-- Clean Axis Scale -->
    <div class="mt-3 grid grid-cols-12 items-center border-t border-[var(--rule)] pt-2.5 font-mono-tabular text-[10px] text-[var(--ink-muted)]">
      <div class="hidden sm:col-span-5 sm:block"></div>
      <div class="col-span-12 flex justify-between sm:col-span-5">
        <span>{bounds.min}</span>
        <span>1500 avg</span>
        <span>{bounds.max}</span>
      </div>
      <div class="hidden sm:col-span-2 sm:block"></div>
    </div>
  {/if}
</div>
