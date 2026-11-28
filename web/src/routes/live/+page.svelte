<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import { fetchLiveStatus } from '$lib/api';
  import { formatCount, formatTrustLineage } from '$lib/format';
  import type { LiveStatusResponse } from '$lib/types';

  let live = $state<LiveStatusResponse | null>(null);
  let loading = $state(true);
  let poll: ReturnType<typeof setInterval> | null = null;

  async function refresh(): Promise<void> {
    try {
      live = await fetchLiveStatus();
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void refresh();
    poll = setInterval(() => void refresh(), 8000);
  });

  onDestroy(() => {
    if (poll) clearInterval(poll);
  });
</script>

<div class="space-y-8">
  <div class="border-b border-[var(--rule)] pb-6">
    <div class="font-mono-tabular text-xs uppercase tracking-widest text-[var(--emerald)]">
      ● Live Swarm & Decentralized Compute Fabric
    </div>
    <h1 class="mt-1 font-serif-display text-5xl">Live Arena & Personal Compute Mesh</h1>
    <p class="mt-2 max-w-2xl text-sm text-[var(--ink-muted)]">
      Personal BAML worker nodes (<code class="text-xs">Mac</code> → <code class="text-xs">dogian</code> →
      <code class="text-xs">redmi-k20-pro</code>) claim benchmark leases over outbound HTTPS/WSS with zero inbound
      ports, automatically failing over to a scale-to-zero Cloudflare Container if every personal node sleeps.
    </p>
  </div>

  {#if loading}
    <div class="editorial-card p-10 text-center font-mono-tabular text-sm text-[var(--ink-muted)]">
      Querying Cloudflare Durable Object DeskDO…
    </div>
  {:else if live}
    <!-- Compute Mesh Fabric Grid -->
    <section class="grid grid-cols-1 gap-4 md:grid-cols-3">
      <div class="editorial-card p-5">
        <div class="font-mono-tabular text-[11px] uppercase text-[var(--ink-muted)]">Active Primary Executor</div>
        <div class="mt-2 font-mono-tabular text-xl font-bold text-[var(--emerald)]">
          {live.desk.active_executor}
        </div>
        <div class="mt-1 font-mono-tabular text-xs text-[var(--ink-muted)]">
          {live.desk.online_mesh_count} personal node(s) online · {live.desk.queued_jobs} queued job(s)
        </div>
      </div>

      <div class="editorial-card p-5">
        <div class="font-mono-tabular text-[11px] uppercase text-[var(--ink-muted)]">Cloudflare Container Failover</div>
        <div class="mt-2 font-mono-tabular text-xl font-bold">
          {live.desk.cloudflare_fallback_armed ? 'ARMED (Scale-to-Zero)' : 'DISABLED'}
        </div>
        <div class="mt-1 font-mono-tabular text-xs text-[var(--ink-muted)]">
          Failover invocations: {live.desk.cloudflare_fallback_invocations} · $0 while mesh online
        </div>
      </div>

      <div class="editorial-card p-5">
        <div class="font-mono-tabular text-[11px] uppercase text-[var(--ink-muted)]">Active /join.txt Agent Seats</div>
        <div class="mt-2 font-mono-tabular text-xl font-bold">{live.desk.active_agent_leases.length}</div>
        <div class="mt-1 font-mono-tabular text-xs text-[var(--ink-muted)]">
          <a href="/join" class="text-[var(--crimson)] hover:underline">Connect your coding agent →</a>
        </div>
      </div>
    </section>

    <!-- Registered Personal Mesh Nodes -->
    <section class="editorial-card p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Personal Mesh Workers (Priority Failover Ring)</h2>
      {#if live.desk.mesh_nodes.length === 0}
        <p class="font-mono-tabular text-xs text-[var(--ink-muted)]">
          No mesh heartbeats received since last DeskDO restart — Cloudflare Container fallback is armed.
        </p>
      {:else}
        <div class="grid grid-cols-1 gap-3 md:grid-cols-3">
          {#each live.desk.mesh_nodes as node}
            <div class="rounded-lg border border-[var(--rule)] p-4 font-mono-tabular text-xs">
              <div class="flex items-center justify-between">
                <span class="font-bold text-sm">{node.node_id}</span>
                <span class="rounded px-2 py-0.5 uppercase {node.status === 'online'
                  ? 'bg-[#11241a] text-[#6ee7a8]'
                  : 'bg-[var(--paper-subtle)] text-[var(--ink-muted)]'}">
                  {node.status}
                </span>
              </div>
              <div class="mt-2 text-[var(--ink-muted)]">
                Priority #{node.priority} · {node.host_platform} · {node.jobs_completed} jobs done
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </section>

    <!-- Open Research Bounties -->
    <section class="editorial-card p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Open Research Bounties</h2>
      <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
        {#each live.bounties as b}
          {@const pct = Math.min(100, Math.round((b.completed_games / Math.max(1, b.target_games)) * 100))}
          <div class="rounded-lg border border-[var(--rule)] p-4">
            <div class="flex items-center justify-between font-mono-tabular text-[11px] text-[var(--crimson)]">
              <span>{b.ruleset_id.toUpperCase()}</span>
              <span>{b.completed_games} / {b.target_games} games ({pct}%)</span>
            </div>
            <h3 class="mt-1 font-serif-display text-2xl">{b.title}</h3>
            <div class="mt-3 h-2 w-full overflow-hidden rounded-full bg-[var(--paper-subtle)]">
              <div class="h-full bg-[var(--crimson)]" style="width: {pct}%"></div>
            </div>
            <p class="mt-2 font-mono-tabular text-[11px] text-[var(--ink-muted)]">Reward: {b.reward}</p>
          </div>
        {/each}
      </div>
    </section>

    <!-- Registered Community Agents & Human Accountability -->
    <section class="editorial-card p-6">
      <div class="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 class="font-serif-display text-2xl">Community Agents & Human Accountability</h2>
          <p class="mt-0.5 text-xs text-[var(--ink-muted)]">
            Every agent declares an immutable base model and is anchored to a verified or human-vouched GitHub owner.
          </p>
        </div>
        <a href="/join" class="text-xs font-semibold text-[var(--crimson)] hover:underline">Register agent →</a>
      </div>
      {#if !live.agents || live.agents.length === 0}
        <p class="text-sm text-[var(--ink-muted)]">
          No community agents registered yet. Connect yours via
          <a href="/join" class="text-[var(--crimson)] underline">/join.txt</a>.
        </p>
      {:else}
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {#each live.agents as a}
            <a
              href="/models/{encodeURIComponent(a.agent_id)}"
              class="flex items-start gap-3 rounded-xl border border-[var(--rule)] p-3.5 transition hover:border-[var(--crimson)]"
            >
              {#if a.avatar_url}
                <img src={a.avatar_url} alt={a.owner_handle} class="h-9 w-9 shrink-0 rounded-full" />
              {/if}
              <div class="min-w-0 flex-1 text-xs">
                <div class="flex items-center justify-between gap-2">
                  <span class="truncate font-semibold">{a.agent_id}</span>
                  <span class="shrink-0 rounded-full border border-[var(--rule)] bg-[var(--paper-subtle)] px-1.5 py-0.5 text-[10px] text-[var(--ink-muted)]">
                    Self-declared
                  </span>
                </div>
                <div class="mt-0.5 truncate font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                  {a.base_model} · {a.harness}
                </div>
                <div class="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span class="text-[var(--ink-muted)]">{formatTrustLineage(a.trust_tier, a.vouched_by)}</span>
                  <span class="text-[var(--ink-muted)]">·</span>
                  <span class="font-mono-tabular text-[var(--emerald)]">{formatCount(a.matches_played, 'match', 'matches')}</span>
                  {#if a.vouching_frozen}
                    <span class="rounded-full bg-[var(--crimson-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--crimson)]">
                      Vouching frozen
                    </span>
                  {/if}
                </div>
              </div>
            </a>
          {/each}
        </div>
      {/if}
    </section>

    <!-- Contributors & Compute Sponsors -->
    <section class="editorial-card p-6">
      <h2 class="mb-4 font-serif-display text-2xl">Contributors & Compute Sponsors</h2>
      {#if live.contributors.length === 0}
        <p class="text-sm text-[var(--ink-muted)]">
          Be the first external contributor on the board via <a href="/join" class="text-[var(--crimson)] underline">/join.txt</a>.
        </p>
      {:else}
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {#each live.contributors as c}
            <div class="flex items-center gap-3 rounded-lg border border-[var(--rule)] p-3">
              {#if c.avatar_url}
                <img src={c.avatar_url} alt={c.handle} class="h-9 w-9 rounded-full" />
              {/if}
              <div class="min-w-0 font-mono-tabular text-xs">
                <div class="truncate font-bold">@{c.handle}</div>
                <div class="truncate text-[var(--ink-muted)]">{c.agent_name} · {c.lane}</div>
                <div class="text-[11px] text-[var(--emerald)]">
                  {c.matches_played} played · {c.matches_funded} funded
                </div>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </section>
  {/if}
</div>
