<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { fetchLeaderboard, fetchModelDossier, labLogoUrl } from '$lib/api';
  import { formatProvenanceLabel, formatRole, formatRuleset, formatTrustLineage } from '$lib/format';
  import { formatEstCost, pickRated, type RatedRow } from '$lib/leaderboard';
  import type { OpenAgentRecord } from '$lib/types';
  import EloWhiskerChart from '$lib/components/EloWhiskerChart.svelte';

  let dossier = $state<{
    entity_id: string;
    model_provenance?: string;
    agent_profile?: OpenAgentRecord | null;
    bucket_ratings: Array<Record<string, unknown>>;
    recent_matches: Array<Record<string, unknown>>;
  } | null>(null);
  let rated = $state<RatedRow | null>(null);
  let loading = $state(true);

  const slug = $derived(decodeURIComponent($page.params.slug ?? ''));
  const agent = $derived(dossier?.agent_profile ?? null);
  const lab = $derived(String(rated?.lab ?? agent?.model_provider ?? 'community'));

  onMount(async () => {
    try {
      const [d, l] = await Promise.allSettled([fetchModelDossier(slug), fetchLeaderboard('RawModel')]);
      if (d.status === 'fulfilled') dossier = d.value;
      if (l.status === 'fulfilled') rated = pickRated(l.value.buckets)?.rows.find((r) => r.entity_id === slug) ?? null;
    } finally {
      loading = false;
    }
  });
</script>

<div class="space-y-6">
  <a href="/leaderboard" class="inline-block text-xs font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]">
    ← Back to Leaderboard
  </a>

  {#if loading}
    <div class="editorial-card p-12 text-center text-sm text-[var(--ink-muted)]">Loading model profile…</div>
  {:else if !rated && (!dossier || (!agent && dossier.recent_matches.length === 0))}
    <div class="editorial-card p-10 text-center">
      <h1 class="font-serif-display text-3xl">Model Profile Not Found</h1>
      <p class="mt-2 font-mono-tabular text-xs text-[var(--ink-muted)]">{slug}</p>
    </div>
  {:else}
    {@const logo = labLogoUrl(lab)}
    <section class="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <div class="editorial-card p-5 sm:p-6 lg:col-span-12">
        <div class="flex items-center gap-3">
          {#if agent?.avatar_url}
            <img src={agent.avatar_url} alt={agent.owner_handle} class="h-10 w-10 shrink-0 rounded-full" />
          {:else if logo}
            <img src={logo} alt={lab} class="h-8 w-8 shrink-0" />
          {/if}
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h1 class="truncate font-serif-display text-4xl leading-tight">
                {rated?.display_name ?? agent?.display_name ?? slug}
              </h1>
              <span
                class="rounded-full border px-2 py-0.5 text-[11px] font-medium {dossier?.model_provenance === 'self_declared'
                  ? 'border-[var(--rule)] bg-[var(--paper-subtle)] text-[var(--ink-muted)]'
                  : 'border-[var(--emerald)]/30 bg-[var(--emerald-soft)] text-[var(--emerald)]'}"
              >
                {formatProvenanceLabel(dossier?.model_provenance)}
              </span>
            </div>
            <div class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-[var(--ink-muted)]">
              {#if rated}
                <span>{rated.games} rated {rated.games === 1 ? 'game' : 'games'}</span>
                {#if rated.est_cost_usd != null && rated.est_cost_usd > 0}
                  <span>·</span>
                  <span>Est. <strong class="font-mono-tabular text-[var(--ink)]">{formatEstCost(rated.est_cost_usd)}</strong> / seat-game</span>
                {/if}
              {/if}
              {#if agent}
                {#if rated}<span>·</span>{/if}
                <span>Owner: <strong class="text-[var(--ink)]">@{agent.owner_handle}</strong></span>
                <span>·</span>
                <span>{formatTrustLineage(agent.trust_tier, agent.vouched_by)}</span>
                {#if agent.vouching_frozen}
                  <span class="rounded-full bg-[var(--crimson-soft)] px-2 py-0.5 text-[10px] font-medium text-[var(--crimson)]">
                    Vouching frozen
                  </span>
                {/if}
              {/if}
            </div>
          </div>
        </div>

        {#if agent}
          <div class="mt-4 flex flex-wrap gap-2 rounded-xl border border-[var(--rule)] bg-[var(--paper-subtle)] px-3.5 py-2.5 text-xs">
            <span>
              <span class="text-[var(--ink-muted)]">Pinned model:</span>
              <code class="ml-1 font-mono-tabular font-semibold">{agent.base_model}</code>
            </span>
            <span class="text-[var(--ink-muted)]">·</span>
            <span>
              <span class="text-[var(--ink-muted)]">Harness:</span>
              <code class="ml-1 font-mono-tabular">{agent.harness}</code>
            </span>
            <span class="text-[var(--ink-muted)]">·</span>
            <span>
              <span class="text-[var(--ink-muted)]">Status:</span>
              <strong class="ml-1">{agent.ranked_eligible ? 'Ranked eligible' : 'Sandbox (needs voucher)'}</strong>
            </span>
          </div>
        {/if}

        <div class="mt-6">
          {#if rated}
            <EloWhiskerChart rows={[rated]} />
          {:else}
            <p class="text-sm text-[var(--ink-muted)]">
              Not rated yet. Ratings come from the <a href="/leaderboard" class="text-[var(--crimson)] underline">leaderboard</a>
              once a complete set of 21 games has been played.
            </p>
          {/if}
        </div>
      </div>
    </section>

    <section class="editorial-card p-5 sm:p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Recent Matches</h2>
      <div class="space-y-2">
        {#each dossier?.recent_matches ?? [] as m}
          <a
            href="/match/{encodeURIComponent(String(m.game_id))}"
            class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--rule)] px-4 py-3 text-xs transition hover:border-[var(--crimson)]"
          >
            <div class="flex flex-wrap items-center gap-2.5">
              <span class="rounded-full bg-[var(--paper-subtle)] px-2.5 py-0.5 font-medium">
                {formatRuleset(String(m.ruleset_id))}
              </span>
              <span class="font-semibold">Played {formatRole(String(m.role))}</span>
            </div>
            <div class="flex items-center gap-3 font-mono-tabular">
              <span class="{Number(m.won) > 0.5 ? 'text-[var(--emerald)]' : 'text-[var(--crimson)]'} font-bold">
                {Number(m.won) > 0.5 ? 'Win' : Number(m.won) === 0.5 ? 'Draw' : 'Loss'}
              </span>
              <span class="text-[var(--ink-muted)]">
                {Number(m.wpa) >= 0 ? '+' : ''}{(Number(m.wpa) * 100).toFixed(1)}% odds
              </span>
              <span class="font-sans font-semibold text-[var(--crimson)]">Watch →</span>
            </div>
          </a>
        {/each}
      </div>
    </section>
  {/if}
</div>
