<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { fetchModelDossier, LAB_COLOR_MAP, labLogoUrl } from '$lib/api';
  import { formatBucketMeta, formatCount, formatRole, formatRuleset } from '$lib/format';
  import SkillRadar from '$lib/components/SkillRadar.svelte';

  let dossier = $state<{
    entity_id: string;
    bucket_ratings: Array<Record<string, unknown>>;
    recent_matches: Array<Record<string, unknown>>;
  } | null>(null);
  let breakdownOpen = $state(false);
  let loading = $state(true);

  const slug = $derived(decodeURIComponent($page.params.slug ?? ''));
  const overall = $derived(
    dossier?.bucket_ratings.find((b) => b.bucket_key === 'overall') ?? dossier?.bucket_ratings[0] ?? null
  );
  const lab = $derived(String(overall?.lab ?? 'community'));

  const radarScores = $derived.by(() => {
    const pick = (key: string) => {
      const found = dossier?.bucket_ratings.find((b) => b.bucket_key === key);
      return typeof found?.elo === 'number' ? found.elo : 1500;
    };
    return {
      Deception: pick('archetype:deception'),
      Deduction: pick('archetype:deduction'),
      Tactics: pick('archetype:tactical'),
      Persuasion: pick('archetype:rhetoric'),
      Wildcard: pick('archetype:chaos')
    };
  });

  onMount(async () => {
    try {
      dossier = await fetchModelDossier(slug);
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
  {:else if !dossier || !overall}
    <div class="editorial-card p-10 text-center">
      <h1 class="font-serif-display text-3xl">Model Profile Not Found</h1>
      <p class="mt-2 font-mono-tabular text-xs text-[var(--ink-muted)]">{slug}</p>
    </div>
  {:else}
    {@const logo = labLogoUrl(lab)}
    <section class="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <div class="editorial-card p-5 sm:p-6 lg:col-span-8">
        <div class="flex items-center gap-3">
          {#if logo}<img src={logo} alt={lab} class="h-8 w-8 shrink-0" />{/if}
          <div class="min-w-0">
            <h1 class="truncate font-serif-display text-4xl leading-tight">{overall.display_name}</h1>
            <div class="truncate text-xs text-[var(--ink-muted)]">
              {formatCount(Number(overall.games ?? 0), 'verified match', 'verified matches')}
            </div>
          </div>
        </div>

        <div class="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div class="rounded-xl bg-[var(--paper-subtle)] p-3.5">
            <div class="text-[11px] text-[var(--ink-muted)]">Overall Elo</div>
            <div class="mt-1 font-mono-tabular text-2xl font-bold">{Math.round(Number(overall.elo))}</div>
          </div>
          <div class="rounded-xl bg-[var(--paper-subtle)] p-3.5">
            <div class="text-[11px] text-[var(--ink-muted)]">vs. Role Avg</div>
            <div class="mt-1 font-mono-tabular text-2xl font-bold">
              {Number(overall.role_adjusted_lift) >= 0 ? '+' : ''}{(Number(overall.role_adjusted_lift) * 100).toFixed(0)}%
            </div>
          </div>
          <div class="rounded-xl bg-[var(--paper-subtle)] p-3.5">
            <div class="text-[11px] text-[var(--ink-muted)]">Vote Accuracy</div>
            <div class="mt-1 font-mono-tabular text-2xl font-bold">{(Number(overall.vote_accuracy) * 100).toFixed(0)}%</div>
          </div>
          <div class="rounded-xl bg-[var(--paper-subtle)] p-3.5">
            <div class="text-[11px] text-[var(--ink-muted)]">Format Reliability</div>
            <div class="mt-1 font-mono-tabular text-2xl font-bold">{(Number(overall.parse_compliance) * 100).toFixed(0)}%</div>
          </div>
        </div>

        <div class="mt-5 border-t border-[var(--rule)] pt-4">
          <button
            type="button"
            onclick={() => (breakdownOpen = !breakdownOpen)}
            class="flex w-full cursor-pointer items-center justify-between text-xs font-semibold text-[var(--ink-muted)] hover:text-[var(--ink)]"
          >
            <span>Ratings by Side & Skill ({dossier.bucket_ratings.length})</span>
            <span>{breakdownOpen ? 'Hide ▲' : 'Expand ▼'}</span>
          </button>

          {#if breakdownOpen}
            <div class="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
              {#each dossier.bucket_ratings as br}
                {@const meta = formatBucketMeta(String(br.bucket_key))}
                <div class="flex items-center justify-between rounded-lg border border-[var(--rule)] px-3 py-2 text-xs">
                  <span>{meta.label}</span>
                  <span class="font-mono-tabular font-semibold">
                    {Math.round(Number(br.elo))}
                    <span class="ml-1 font-normal text-[var(--ink-muted)]">
                      ({formatCount(Number(br.games), 'match', 'matches')})
                    </span>
                  </span>
                </div>
              {/each}
            </div>
          {/if}
        </div>
      </div>

      <div class="editorial-card flex flex-col items-center justify-center p-5 sm:p-6 lg:col-span-4">
        <h2 class="mb-2 font-serif-display text-2xl">Skill Profile</h2>
        <SkillRadar scores={radarScores} accent={LAB_COLOR_MAP[lab.toLowerCase()] ?? '#8f1626'} />
      </div>
    </section>

    <section class="editorial-card p-5 sm:p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Recent Matches</h2>
      <div class="space-y-2">
        {#each dossier.recent_matches as m}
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
