<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { fetchGameDetail, fetchTimeline, labLogoUrl } from '$lib/api';
  import { formatFaction, formatMatchTitle, formatReason, formatRole, formatRuleset } from '$lib/format';
  import type { GameSummary, TimelinePayload } from '$lib/types';
  import NoirTheater from '$lib/components/NoirTheater.svelte';

  let summary = $state<GameSummary | null>(null);
  let timeline = $state<TimelinePayload | null>(null);
  let castOpen = $state(false);
  let loading = $state(true);
  let err = $state<string | null>(null);

  const gameId = $derived(decodeURIComponent($page.params.id ?? ''));

  onMount(async () => {
    try {
      const [s, t] = await Promise.all([fetchGameDetail(gameId), fetchTimeline(gameId)]);
      summary = s;
      timeline = t;
    } catch (e) {
      err = String(e);
    } finally {
      loading = false;
    }
  });
</script>

<div class="space-y-6">
  <div class="flex flex-wrap items-center justify-between gap-2">
    <a href="/" class="text-xs font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]">
      ← All Matches
    </a>
    {#if summary}
      <div class="flex items-center gap-2 text-xs text-[var(--ink-muted)]">
        <span class="rounded-full bg-[var(--paper-subtle)] px-2.5 py-0.5 font-medium text-[var(--ink)]">
          {formatRuleset(summary.ruleset_id)}
        </span>
        <span>{formatReason(summary.reason)}</span>
      </div>
    {/if}
  </div>

  {#if loading}
    <div class="noir-stage-shell flex aspect-video items-center justify-center text-sm text-[#9c9385]">
      Loading replay…
    </div>
  {:else if err || !timeline}
    <div class="editorial-card p-10 text-center">
      <h1 class="font-serif-display text-3xl">Match Unavailable</h1>
      <p class="mt-2 text-xs text-[var(--ink-muted)]">{err ?? gameId}</p>
    </div>
  {:else}
    {#if summary}
      <div>
        <h1 class="font-serif-display text-3xl tracking-tight sm:text-4xl">{formatMatchTitle(summary)}</h1>
        <p class="mt-1 text-xs text-[var(--ink-muted)]">
          {summary.player_count} AI models · {summary.event_count} recorded moments
        </p>
      </div>
    {/if}

    <NoirTheater data={timeline} />

    <!-- Expandable Player Cast & Impact Breakdown (collapsed by default for clean focus) -->
    <section class="editorial-card p-4 sm:p-5">
      <button
        type="button"
        onclick={() => (castOpen = !castOpen)}
        class="flex w-full cursor-pointer items-center justify-between text-left"
      >
        <div>
          <h2 class="font-serif-display text-2xl">Cast & Player Impact</h2>
          <p class="text-xs text-[var(--ink-muted)]">See every model’s secret role, side, and win-probability impact</p>
        </div>
        <span class="rounded-full border border-[var(--rule)] px-3 py-1 text-xs font-medium text-[var(--ink-muted)]">
          {castOpen ? 'Hide ▲' : 'Show ▼'}
        </span>
      </button>

      {#if castOpen}
        <div class="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {#each timeline.timeline.cast as seat}
            {@const logo = labLogoUrl(seat.lab)}
            {@const seatWpa = timeline.wpa.seat_wpa[seat.seat_id] ?? 0}
            <a
              href="/models/{encodeURIComponent(seat.model_slug)}"
              class="flex items-center justify-between rounded-xl border border-[var(--rule)] p-3 transition hover:border-[var(--crimson)]"
            >
              <div class="flex min-w-0 items-center gap-2.5">
                {#if logo}<img src={logo} alt={seat.lab} class="h-5 w-5 shrink-0" />{/if}
                <div class="min-w-0">
                  <div class="truncate text-sm font-semibold">{seat.display_name}</div>
                  <div class="truncate text-xs text-[var(--ink-muted)]">
                    {seat.model_label} · {formatRole(seat.role)}
                  </div>
                </div>
              </div>
              <div class="ml-2 shrink-0 text-right font-mono-tabular text-xs">
                <div
                  class="font-semibold {seat.faction === 'Mafia'
                    ? 'text-[var(--crimson)]'
                    : seat.faction === 'Town'
                      ? 'text-[var(--steel)]'
                      : 'text-[var(--amber)]'}"
                >
                  {formatFaction(seat.faction)}
                </div>
                <div class="text-[11px] text-[var(--ink-muted)]">
                  {seatWpa >= 0 ? '+' : ''}{(seatWpa * 100).toFixed(1)}% odds
                </div>
              </div>
            </a>
          {/each}
        </div>
      {/if}
    </section>
  {/if}
</div>
