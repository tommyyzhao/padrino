<script lang="ts">
  import { LAB_COLOR_MAP, labLogoUrl } from '$lib/api';
  import {
    axisBounds,
    axisTicks,
    formatEstCents,
    formatEstCost,
    formatPercent,
    formatTokenCompact,
    formatWon,
    reliability,
    settledAbove,
    type RatedRow
  } from '$lib/leaderboard';

  interface Props {
    rows: RatedRow[];
    /** Home page version: Elo, bar, and approx. cost per game. */
    compact?: boolean;
  }

  let { rows, compact = false }: Props = $props();

  const bounds = $derived(axisBounds(rows));
  const ticks = $derived(axisTicks(bounds));
  const hasCost = $derived(rows.some((r) => r.est_cost_usd != null && r.est_cost_usd > 0));

  function pct(val: number): number {
    return ((val - bounds.min) / Math.max(1, bounds.max - bounds.min)) * 100;
  }

  function costTitle(r: RatedRow): string | undefined {
    if (r.est_cost_usd == null || r.est_cost_usd <= 0) return undefined;
    const mirror = formatEstCost(r.est_cost_usd * 7);
    const rates =
      r.input_price_per_m != null && r.output_price_per_m != null
        ? ` · list $${r.input_price_per_m.toFixed(2)}/$${r.output_price_per_m.toFixed(2)} per 1M`
        : '';
    return `Approx. direct API list cost for 1 seat in a Classic 7 game (7-seat mirror: ${mirror}${rates})`;
  }
</script>

<div class="editorial-card overflow-x-auto">
  <table class="w-full text-left text-sm {compact ? 'min-w-[580px]' : 'min-w-[940px]'}">
    <caption class="sr-only">
      Models ranked by Elo, highest first. Each row gives the 95% range of the Elo and approximate direct-API cost per
      game. A row marked as not settled has a range that overlaps the row below it.
    </caption>
    <thead class="border-b border-[var(--rule)] bg-[var(--paper-subtle)] text-xs font-semibold text-[var(--ink-muted)]">
      <tr>
        <th scope="col" class="px-3 py-3">Rank</th>
        <th scope="col" class="px-3 py-3">Model</th>
        <th scope="col" class="px-3 py-3 text-right">Elo (95% range)</th>
        <th scope="col" class="w-[30%] px-3 py-3">
          <span class="sr-only">Bar for the 95% range</span>
          <div class="relative mx-4 h-4" aria-hidden="true">
            {#each ticks as t}
              <span
                class="absolute -translate-x-1/2 font-mono-tabular text-[10px] font-normal"
                style="left: {pct(t)}%">{t}</span
              >
            {/each}
          </div>
        </th>
        {#if hasCost}
          <th
            scope="col"
            class="px-3 py-3 text-right whitespace-nowrap"
            title="Approx. direct API list cost for 1 seat of this model in a Classic 7 game (uncached)"
          >
            Est. / game
          </th>
        {/if}
        {#if !compact}
          <th scope="col" class="px-3 py-3 text-right">Games</th>
          <th scope="col" class="px-3 py-3 text-right">Won as Town</th>
          <th scope="col" class="px-3 py-3 text-right">Won as Mafia</th>
          <th scope="col" class="px-3 py-3 text-right">Reliability</th>
        {/if}
      </tr>
    </thead>
    <tbody class="divide-y divide-[var(--rule)] text-xs">
      {#each rows as r, i}
        {@const logo = labLogoUrl(r.lab)}
        {@const color = LAB_COLOR_MAP[r.lab.toLowerCase()] ?? '#8f1626'}
        {@const unsettled = i < rows.length - 1 && !settledAbove(rows, i)}
        {@const cents = formatEstCents(r.est_cost_usd)}
        <tr class="hover:bg-[var(--paper-subtle)]/60">
          <td class="px-3 py-3 font-mono-tabular font-semibold text-[var(--ink-muted)]">{i + 1}</td>
          <td class="px-3 py-3">
            <a href="/models/{encodeURIComponent(r.entity_id)}" class="flex items-center gap-2 hover:text-[var(--crimson)]">
              {#if logo}<img src={logo} alt="" class="h-4 w-4 shrink-0" />{/if}
              <span>
                <span class="block text-sm font-semibold">{r.display_name}</span>
                <span class="block text-[11px] text-[var(--ink-muted)]">{r.lab}</span>
              </span>
            </a>
          </td>
          <td class="px-3 py-3 text-right font-mono-tabular">
            <span class="text-sm font-bold">{Math.round(r.elo)}</span>
            <span class="block text-[11px] text-[var(--ink-muted)]">{Math.round(r.ci_low)} to {Math.round(r.ci_high)}</span>
            {#if unsettled}
              <span class="block text-[11px] text-[var(--ink-muted)]" title="Range overlaps the row below">
                <span aria-hidden="true">≈ </span><span class="sr-only">Order with the row below is not settled.</span
                ><span aria-hidden="true">not settled</span>
              </span>
            {/if}
          </td>
          <td class="px-3 py-3">
            <div class="relative mx-4 h-6" aria-hidden="true">
              {#each ticks as t}
                <span class="absolute top-0 h-full w-px bg-[var(--rule)]" style="left: {pct(t)}%"></span>
              {/each}
              <span
                class="absolute top-1/2 h-2 -translate-y-1/2 rounded-full"
                style="left: {pct(r.ci_low)}%; width: {Math.max(0.5, pct(r.ci_high) - pct(r.ci_low))}%; background: {color}; opacity: 0.55"
              ></span>
              <span
                class="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--paper-elevated)] bg-[var(--ink)]"
                style="left: {pct(r.elo)}%"
              ></span>
            </div>
          </td>
          {#if hasCost}
            <td class="px-3 py-3 text-right font-mono-tabular whitespace-nowrap" title={costTitle(r)}>
              <span class="text-xs font-semibold">{formatEstCost(r.est_cost_usd)}</span>
              {#if !compact && r.avg_input_tokens && r.avg_output_tokens}
                <span class="block text-[10px] text-[var(--ink-muted)]">
                  {formatTokenCompact(r.avg_input_tokens)} in · {formatTokenCompact(r.avg_output_tokens)} out
                </span>
              {:else if cents}
                <span class="block text-[10px] text-[var(--ink-muted)]">{cents} / seat</span>
              {/if}
            </td>
          {/if}
          {#if !compact}
            <td class="px-3 py-3 text-right font-mono-tabular">{r.games}</td>
            <td class="px-3 py-3 text-right font-mono-tabular">{formatWon(r.town_wins, r.town_games)}</td>
            <td class="px-3 py-3 text-right font-mono-tabular">{formatWon(r.mafia_wins, r.mafia_games)}</td>
            <td class="px-3 py-3 text-right font-mono-tabular">{formatPercent(reliability(r))}</td>
          {/if}
        </tr>
      {/each}
    </tbody>
  </table>
</div>
