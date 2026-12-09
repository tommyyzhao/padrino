<script lang="ts">
  import { labLogoUrl } from '$lib/api';
  import {
    axisBounds,
    axisTicks,
    formatEstCents,
    formatEstCost,
    formatPercent,
    formatTokenCompact,
    formatWon,
    hasRoleSplit,
    reliability,
    settledAbove,
    type RatedRow
  } from '$lib/leaderboard';

  interface Props {
    rows: RatedRow[];
    /** Home page version: Elo, role bars, and approx. cost per game. */
    compact?: boolean;
  }

  let { rows, compact = false }: Props = $props();

  const TOWN_BAR_COLOR = '#2563eb';
  const MAFIA_BAR_COLOR = '#dc2626';

  const bounds = $derived(axisBounds(rows));
  const ticks = $derived(axisTicks(bounds));
  const showRoleSplit = $derived(hasRoleSplit(rows));
  const hasCost = $derived(rows.some((r) => r.est_cost_usd != null && r.est_cost_usd > 0));

  function pct(val: number): number {
    return ((val - bounds.min) / Math.max(1, bounds.max - bounds.min)) * 100;
  }

  function rowHasSplit(r: RatedRow): boolean {
    return (
      r.town_elo != null &&
      r.town_ci_low != null &&
      r.town_ci_high != null &&
      r.mafia_elo != null &&
      r.mafia_ci_low != null &&
      r.mafia_ci_high != null
    );
  }

  function barTitle(r: RatedRow): string {
    const overall = `Overall Elo ${Math.round(r.elo)} (${Math.round(r.ci_low)}–${Math.round(r.ci_high)})`;
    if (!rowHasSplit(r)) return overall;
    return `${overall} · Town ${Math.round(r.town_elo!)} (${Math.round(r.town_ci_low!)}–${Math.round(r.town_ci_high!)}) · Mafia ${Math.round(r.mafia_elo!)} (${Math.round(r.mafia_ci_low!)}–${Math.round(r.mafia_ci_high!)})`;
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
  <table class="w-full text-left text-sm {compact ? 'min-w-[600px]' : 'min-w-[960px]'}">
    <caption class="sr-only">
      Models ranked by overall Elo, highest first. Each row shows the Town Elo 95% confidence bar in blue above the
      Mafia Elo 95% confidence bar in red, plus approximate direct-API cost per game.
    </caption>
    <thead class="border-b border-[var(--rule)] bg-[var(--paper-subtle)] text-xs font-semibold text-[var(--ink-muted)]">
      <tr>
        <th scope="col" class="px-3 py-3">Rank</th>
        <th scope="col" class="px-3 py-3">Model</th>
        <th scope="col" class="px-3 py-3 text-right">Elo</th>
        <th scope="col" class="w-[32%] px-3 py-2.5">
          <span class="sr-only">Town (blue) and Mafia (red) 95% Elo confidence bars</span>
          {#if showRoleSplit}
            <div class="mx-4 mb-1.5 flex items-center justify-between text-[10px] font-medium" aria-hidden="true">
              <div class="flex items-center gap-3">
                <span class="inline-flex items-center gap-1 text-blue-700 dark:text-blue-400">
                  <span class="inline-block h-2 w-2 rounded-full" style="background: {TOWN_BAR_COLOR}"></span>
                  Town Elo
                </span>
                <span class="inline-flex items-center gap-1 text-red-700 dark:text-red-400">
                  <span class="inline-block h-2 w-2 rounded-full" style="background: {MAFIA_BAR_COLOR}"></span>
                  Mafia Elo
                </span>
              </div>
              <span class="font-mono-tabular font-normal text-[var(--ink-muted)]">95% CI</span>
            </div>
          {/if}
          <div class="relative mx-4 h-3.5" aria-hidden="true">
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
        {@const unsettled = i < rows.length - 1 && !settledAbove(rows, i)}
        {@const cents = formatEstCents(r.est_cost_usd)}
        {@const split = rowHasSplit(r)}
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
          <td class="px-3 py-3 text-right font-mono-tabular whitespace-nowrap">
            <span class="text-sm font-bold">{Math.round(r.elo)}</span>
            {#if split}
              <span class="block text-[11px]">
                <span class="text-blue-700 dark:text-blue-400">T {Math.round(r.town_elo!)}</span>
                <span class="text-[var(--ink-muted)]"> · </span>
                <span class="text-red-700 dark:text-red-400">M {Math.round(r.mafia_elo!)}</span>
              </span>
            {:else}
              <span class="block text-[11px] text-[var(--ink-muted)]">{Math.round(r.ci_low)} to {Math.round(r.ci_high)}</span>
            {/if}
            {#if unsettled}
              <span class="block text-[10px] text-[var(--ink-muted)]" title="Overall Elo 95% range overlaps the row below">
                <span aria-hidden="true">≈ </span><span class="sr-only">Order with the row below is not settled.</span
                ><span aria-hidden="true">not settled</span>
              </span>
            {/if}
          </td>
          <td class="px-3 py-2.5" title={barTitle(r)}>
            {#if split}
              <div class="relative mx-4 h-9" aria-hidden="true">
                {#each ticks as t}
                  <span class="absolute top-0 h-full w-px bg-[var(--rule)]" style="left: {pct(t)}%"></span>
                {/each}
                <!-- Town Elo bar (top, blue) -->
                <span
                  class="absolute top-[28%] h-1.5 -translate-y-1/2 rounded-full"
                  style="left: {pct(r.town_ci_low!)}%; width: {Math.max(0.5, pct(r.town_ci_high!) - pct(r.town_ci_low!))}%; background: {TOWN_BAR_COLOR}; opacity: 0.55"
                ></span>
                <span
                  class="absolute top-[28%] h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-[1.5px] border-[var(--paper-elevated)]"
                  style="left: {pct(r.town_elo!)}%; background: {TOWN_BAR_COLOR}"
                ></span>
                <!-- Mafia Elo bar (bottom, red) -->
                <span
                  class="absolute top-[74%] h-1.5 -translate-y-1/2 rounded-full"
                  style="left: {pct(r.mafia_ci_low!)}%; width: {Math.max(0.5, pct(r.mafia_ci_high!) - pct(r.mafia_ci_low!))}%; background: {MAFIA_BAR_COLOR}; opacity: 0.55"
                ></span>
                <span
                  class="absolute top-[74%] h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-[1.5px] border-[var(--paper-elevated)]"
                  style="left: {pct(r.mafia_elo!)}%; background: {MAFIA_BAR_COLOR}"
                ></span>
              </div>
            {:else}
              <div class="relative mx-4 h-6" aria-hidden="true">
                {#each ticks as t}
                  <span class="absolute top-0 h-full w-px bg-[var(--rule)]" style="left: {pct(t)}%"></span>
                {/each}
                <span
                  class="absolute top-1/2 h-2 -translate-y-1/2 rounded-full bg-[var(--ink)]/45"
                  style="left: {pct(r.ci_low)}%; width: {Math.max(0.5, pct(r.ci_high) - pct(r.ci_low))}%"
                ></span>
                <span
                  class="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--paper-elevated)] bg-[var(--ink)]"
                  style="left: {pct(r.elo)}%"
                ></span>
              </div>
            {/if}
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
