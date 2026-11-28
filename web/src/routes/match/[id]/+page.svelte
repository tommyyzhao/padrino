<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { fetchGameDetail, fetchTimeline, labLogoUrl } from '$lib/api';
  import type { GameSummary, TimelinePayload } from '$lib/types';
  import NoirTheater from '$lib/components/NoirTheater.svelte';

  let summary = $state<GameSummary | null>(null);
  let timeline = $state<TimelinePayload | null>(null);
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

<div class="space-y-8">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <a href="/" class="font-mono-tabular text-xs text-[var(--ink-muted)] hover:text-[var(--crimson)]">
      ← Back to Theater
    </a>
    {#if summary}
      <div class="flex flex-wrap items-center gap-3 font-mono-tabular text-xs text-[var(--ink-muted)]">
        <span>Seed: <strong class="text-[var(--ink)]">{summary.seed}</strong></span>
        <span>·</span>
        <span>Mesh Node: <strong class="text-[var(--ink)]">{summary.mesh_node_id ?? 'edge'}</strong></span>
        <span>·</span>
        <span>Arena: <strong class="text-[var(--ink)]">{summary.arena}</strong></span>
      </div>
    {/if}
  </div>

  {#if loading}
    <div class="noir-stage-shell flex h-96 items-center justify-center font-mono-tabular text-sm text-[#9c9385]">
      Loading Noir Replay Cinema for {gameId}…
    </div>
  {:else if err || !timeline}
    <div class="editorial-card p-10 text-center">
      <h1 class="font-serif-display text-3xl">Match Dossier Unavailable</h1>
      <p class="mt-2 font-mono-tabular text-xs text-[var(--ink-muted)]">{err ?? gameId}</p>
    </div>
  {:else}
    <NoirTheater data={timeline} />

    <!-- Full Cast & Per-Seat WPA Breakdown -->
    <section class="editorial-card p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Cast Dossier & Win-Probability Added (WPA)</h2>
      <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {#each timeline.timeline.cast as seat}
          {@const logo = labLogoUrl(seat.lab)}
          {@const seatWpa = timeline.wpa.seat_wpa[seat.seat_id] ?? 0}
          <a
            href="/models/{encodeURIComponent(seat.model_slug)}"
            class="flex items-center justify-between rounded-lg border border-[var(--rule)] p-3 transition hover:border-[var(--crimson)]"
          >
            <div class="flex items-center gap-2.5">
              {#if logo}<img src={logo} alt={seat.lab} class="h-5 w-5" />{/if}
              <div>
                <div class="text-sm font-semibold">
                  {seat.seat_id} · {seat.display_name}
                </div>
                <div class="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                  {seat.model_label} · {seat.role}
                </div>
              </div>
            </div>
            <div class="text-right font-mono-tabular text-xs">
              <div class="font-bold {seat.faction === 'Mafia' ? 'text-[var(--crimson)]' : seat.faction === 'Town' ? 'text-[var(--steel)]' : 'text-[var(--amber)]'}">
                {seat.faction}
              </div>
              <div class="text-[11px] text-[var(--ink-muted)]">
                WPA {seatWpa >= 0 ? '+' : ''}{seatWpa.toFixed(3)}
              </div>
            </div>
          </a>
        {/each}
      </div>
    </section>
  {/if}
</div>
