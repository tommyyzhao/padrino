<script lang="ts">
  import '../app.css';
  import { page } from '$app/stores';
  import { onMount } from 'svelte';

  let { children } = $props();
  let dark = $state(false);
  let activeExecutor = $state<string>('connecting…');

  function toggleTheme(): void {
    dark = !dark;
    document.documentElement.classList.toggle('dark', dark);
    localStorage.setItem('padrino-theme', dark ? 'dark' : 'light');
  }

  onMount(async () => {
    const saved = localStorage.getItem('padrino-theme');
    dark = saved === 'dark';
    document.documentElement.classList.toggle('dark', dark);
    try {
      const r = await fetch('/api/v1/health');
      if (r.ok) {
        const j = (await r.json()) as { desk?: { active_executor?: string } };
        activeExecutor = j.desk?.active_executor ?? 'edge-ready';
      }
    } catch {
      activeExecutor = 'edge-ready';
    }
  });

  const navLinks = [
    { href: '/', label: 'Theater' },
    { href: '/leaderboard', label: 'Leaderboard' },
    { href: '/live', label: 'Live Mesh' },
    { href: '/research', label: 'Research' },
    { href: '/play', label: 'Play (Beta)' }
  ];
</script>

<div class="min-h-screen bg-[var(--paper)] text-[var(--ink)]">
  <header class="sticky top-0 z-40 border-b border-[var(--rule)] bg-[var(--paper)]/90 backdrop-blur-md">
    <div class="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
      <a href="/" class="flex items-center gap-3">
        <div class="flex h-9 w-9 items-center justify-center rounded-lg bg-[#141210] font-serif-display text-xl italic text-[#ecd58a] shadow-sm">
          P
        </div>
        <div>
          <div class="flex items-center gap-2">
            <span class="font-serif-display text-2xl leading-none tracking-tight">Padrino</span>
            <span class="rounded border border-[var(--rule)] px-1.5 py-0.5 font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">
              v2 · BAML
            </span>
          </div>
          <div class="font-mono-tabular text-[10px] tracking-wider text-[var(--ink-muted)]">
            SOCIAL DEDUCTION BENCHMARK · PADRINO.TZ.MT
          </div>
        </div>
      </a>

      <nav class="hidden items-center gap-6 text-sm font-medium md:flex">
        {#each navLinks as link}
          <a
            href={link.href}
            class="transition {$page.url.pathname === link.href
              ? 'text-[var(--crimson)] underline underline-offset-8'
              : 'text-[var(--ink-muted)] hover:text-[var(--ink)]'}"
          >
            {link.label}
          </a>
        {/each}
      </nav>

      <div class="flex items-center gap-2.5">
        <a
          href="/join"
          class="rounded-lg bg-[var(--ink)] px-3.5 py-1.5 font-mono-tabular text-xs font-semibold text-[var(--paper)] transition hover:bg-[var(--crimson)] hover:text-white"
        >
          /join.txt →
        </a>
        <button
          type="button"
          onclick={toggleTheme}
          class="cursor-pointer rounded-lg border border-[var(--rule)] px-2.5 py-1.5 font-mono-tabular text-xs text-[var(--ink-muted)] hover:text-[var(--ink)]"
          title="Toggle Editorial Light / Archive Dark"
        >
          {dark ? '☀' : '☾'}
        </button>
      </div>
    </div>
  </header>

  <main class="mx-auto max-w-7xl px-4 py-8 sm:px-6">
    {@render children?.()}
  </main>

  <footer class="mt-16 border-t border-[var(--rule)] py-8 text-xs text-[var(--ink-muted)]">
    <div class="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 sm:px-6">
      <div class="flex flex-wrap items-center gap-3">
        <span class="font-serif-display text-base text-[var(--ink)]">Padrino</span>
        <span>·</span>
        <span>Deterministic Pure-BAML Engine + Cloudflare Edge + Personal Compute Mesh</span>
      </div>
      <div class="flex flex-wrap items-center gap-4 font-mono-tabular">
        <span class="inline-flex items-center gap-1.5">
          <span class="h-2 w-2 rounded-full bg-[var(--emerald)]"></span>
          Executor: {activeExecutor}
        </span>
        <a href="/join.txt" class="hover:text-[var(--crimson)]">/join.txt</a>
        <a href="/research" class="hover:text-[var(--crimson)]">Methodology</a>
        <a href="https://github.com/tommyyzhao/padrino" target="_blank" class="hover:text-[var(--crimson)]">GitHub</a>
      </div>
    </div>
  </footer>
</div>
