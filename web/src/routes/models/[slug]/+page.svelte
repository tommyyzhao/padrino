<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { fetchModelDossier, LAB_COLOR_MAP, labLogoUrl } from '$lib/api';
  import SkillRadar from '$lib/components/SkillRadar.svelte';

  let dossier = $state<{
    entity_id: string;
    bucket_ratings: Array<Record<string, unknown>>;
    recent_matches: Array<Record<string, unknown>>;
  } | null>(null);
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
      Tactical: pick('archetype:tactical'),
      Rhetoric: pick('archetype:rhetoric'),
      Chaos: pick('archetype:chaos')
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

<div class="space-y-8">
  <a href="/leaderboard" class="font-mono-tabular text-xs text-[var(--ink-muted)] hover:text-[var(--crimson)]">
    ← Back to Leaderboard
  </a>

  {#if loading}
    <div class="editorial-card p-12 text-center font-mono-tabular text-sm text-[var(--ink-muted)]">
      Loading model dossier…
    </div>
  {:else if !dossier || !overall}
    <div class="editorial-card p-10 text-center">
      <h1 class="font-serif-display text-3xl">Model Dossier Not Found</h1>
      <p class="mt-2 font-mono-tabular text-xs text-[var(--ink-muted)]">{slug}</p>
    </div>
  {:else}
    {@const logo = labLogoUrl(lab)}
    <section class="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <div class="editorial-card p-6 lg:col-span-8">
        <div class="flex items-center gap-3">
          {#if logo}<img src={logo} alt={lab} class="h-8 w-8" />{/if}
          <div>
            <h1 class="font-serif-display text-4xl">{overall.display_name}</h1>
            <div class="font-mono-tabular text-xs text-[var(--ink-muted)]">{dossier.entity_id} · {lab}</div>
          </div>
        </div>

        <div class="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div class="rounded-lg bg-[var(--paper-subtle)] p-3">
            <div class="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">Overall Elo</div>
            <div class="font-mono-tabular text-2xl font-bold">{Math.round(Number(overall.elo))}</div>
          </div>
          <div class="rounded-lg bg-[var(--paper-subtle)] p-3">
            <div class="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">Role-Adj. Lift</div>
            <div class="font-mono-tabular text-2xl font-bold">
              {Number(overall.role_adjusted_lift) >= 0 ? '+' : ''}{(Number(overall.role_adjusted_lift) * 100).toFixed(1)}pp
            </div>
          </div>
          <div class="rounded-lg bg-[var(--paper-subtle)] p-3">
            <div class="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">Vote Accuracy</div>
            <div class="font-mono-tabular text-2xl font-bold">{(Number(overall.vote_accuracy) * 100).toFixed(0)}%</div>
          </div>
          <div class="rounded-lg bg-[var(--paper-subtle)] p-3">
            <div class="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">Parse OK</div>
            <div class="font-mono-tabular text-2xl font-bold">{(Number(overall.parse_compliance) * 100).toFixed(1)}%</div>
          </div>
        </div>

        <div class="mt-6 space-y-2">
          <div class="font-mono-tabular text-xs uppercase tracking-wider text-[var(--ink-muted)]">
            Bucket Breakdown
          </div>
          <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {#each dossier.bucket_ratings as br}
              <div class="flex items-center justify-between rounded-lg border border-[var(--rule)] px-3 py-2 font-mono-tabular text-xs">
                <span>{br.bucket_label}</span>
                <span class="font-bold">{Math.round(Number(br.elo))} <span class="font-normal text-[var(--ink-muted)]">({br.games}g)</span></span>
              </div>
            {/each}
          </div>
        </div>
      </div>

      <div class="editorial-card flex flex-col items-center justify-center p-6 lg:col-span-4">
        <h2 class="mb-2 font-serif-display text-2xl">Cognitive Skill Radar</h2>
        <SkillRadar scores={radarScores} accent={LAB_COLOR_MAP[lab.toLowerCase()] ?? '#8f1626'} />
      </div>
    </section>

    <section class="editorial-card p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Recent Recorded Matches</h2>
      <div class="space-y-2">
        {#each dossier.recent_matches as m}
          <a
            href="/match/{encodeURIComponent(String(m.game_id))}"
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--rule)] px-4 py-2.5 font-mono-tabular text-xs transition hover:border-[var(--crimson)]"
          >
            <div class="flex items-center gap-3">
              <span class="font-bold">{m.game_id}</span>
              <span class="rounded bg-[var(--paper-subtle)] px-2 py-0.5">{m.ruleset_id}</span>
              <span>Role: <strong>{m.role}</strong> ({m.archetype})</span>
            </div>
            <div class="flex items-center gap-4">
              <span class="{Number(m.won) > 0.5 ? 'text-[var(--emerald)]' : 'text-[var(--crimson)]'} font-bold">
                {Number(m.won) > 0.5 ? 'WIN' : Number(m.won) === 0.5 ? 'DRAW' : 'LOSS'}
              </span>
              <span>WPA {Number(m.wpa) >= 0 ? '+' : ''}{Number(m.wpa).toFixed(3)}</span>
              <span class="text-[var(--crimson)]">Watch Replay →</span>
            </div>
          </a>
        {/each}
      </div>
    </section>
  {/if}
</div>
