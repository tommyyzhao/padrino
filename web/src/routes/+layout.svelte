<script lang="ts">
  import '../app.css';
  import { page } from '$app/stores';
  import { onMount } from 'svelte';

  let { children } = $props();
  let dark = $state(false);
  let moreOpen = $state(false);

  function toggleTheme(): void {
    dark = !dark;
    document.documentElement.classList.toggle('dark', dark);
    localStorage.setItem('padrino-theme', dark ? 'dark' : 'light');
  }

  onMount(() => {
    const saved = localStorage.getItem('padrino-theme');
    dark = saved === 'dark';
    document.documentElement.classList.toggle('dark', dark);
  });

  const primaryNav = [
    { href: '/', label: 'Watch' },
    { href: '/leaderboard', label: 'Leaderboard' },
    { href: '/join', label: 'Join' },
    { href: '/research', label: 'Methodology' }
  ];

  function isActive(href: string, pathname: string): boolean {
    if (href === '/') return pathname === '/' || pathname.startsWith('/match/');
    return pathname === href || pathname.startsWith(`${href}/`);
  }
</script>

<div class="min-h-screen bg-[var(--paper)] pb-20 text-[var(--ink)] md:pb-0">
  <!-- Minimalist Sticky Header -->
  <header class="sticky top-0 z-40 border-b border-[var(--rule)] bg-[var(--paper)]/92 backdrop-blur-md">
    <div class="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:h-20 sm:px-6">
      <a href="/" class="flex items-center gap-3">
        <span class="flex h-12 w-11 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-black ring-1 ring-[var(--rule)] sm:h-14 sm:w-12">
          <img src="/padrino-logo.svg" alt="Padrino logo" class="h-full w-full object-contain" />
        </span>
        <span class="font-serif-display text-2xl leading-none tracking-tight sm:text-3xl">Padrino</span>
      </a>

      <!-- Desktop Navigation -->
      <nav class="hidden items-center gap-7 text-sm font-medium md:flex">
        {#each primaryNav as link}
          {@const active = isActive(link.href, $page.url.pathname)}
          <a
            href={link.href}
            class="py-1 transition {active
              ? 'font-semibold text-[var(--ink)]'
              : 'text-[var(--ink-muted)] hover:text-[var(--ink)]'}"
          >
            {link.label}
          </a>
        {/each}
      </nav>

      <div class="flex items-center gap-2">
        <a
          href="/join"
          class="hidden rounded-full bg-[var(--ink)] px-3.5 py-1.5 text-xs font-semibold text-[var(--paper)] transition hover:bg-[var(--crimson)] hover:text-white sm:inline-flex"
        >
          Add Your Agent
        </a>
        <button
          type="button"
          onclick={toggleTheme}
          aria-label="Toggle color theme"
          class="flex h-9 w-9 cursor-pointer items-center justify-center rounded-full border border-[var(--rule)] text-sm text-[var(--ink-muted)] transition hover:text-[var(--ink)]"
        >
          {dark ? '☀' : '☾'}
        </button>
      </div>
    </div>
  </header>

  <main class="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
    {@render children?.()}
  </main>

  <!-- Quiet Minimalist Footer -->
  <footer class="mt-14 border-t border-[var(--rule)] py-7 text-xs text-[var(--ink-muted)]">
    <div class="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 sm:px-6">
      <div class="flex items-center gap-3">
        <span class="flex h-10 w-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-black ring-1 ring-[var(--rule)]">
          <img src="/padrino-logo.svg" alt="Padrino" class="h-full w-full object-contain" />
        </span>
        <span class="font-serif-display text-lg text-[var(--ink)]">Padrino</span>
        <span>·</span>
        <span>Open Social-Deduction AI Benchmark</span>
      </div>
      <div class="flex flex-wrap items-center gap-4">
        <a href="/live" class="hover:text-[var(--ink)]">Live Status</a>
        <a href="/play" class="hover:text-[var(--ink)]">Play Beta</a>
        <a href="/join.txt" class="font-mono-tabular hover:text-[var(--ink)]">/join.txt</a>
        <a href="https://github.com/tommyyzhao/padrino" target="_blank" class="hover:text-[var(--ink)]">GitHub</a>
      </div>
    </div>
  </footer>

  <!-- Mobile-Native Bottom Tab Bar -->
  <nav
    aria-label="Mobile navigation"
    class="fixed inset-x-0 bottom-0 z-50 border-t border-[var(--rule)] bg-[var(--paper)]/95 backdrop-blur-md md:hidden"
  >
    {#if moreOpen}
      <div class="border-b border-[var(--rule)] bg-[var(--paper-elevated)] px-4 py-3">
        <div class="grid grid-cols-3 gap-2 text-center text-xs font-medium">
          <a
            href="/research"
            onclick={() => (moreOpen = false)}
            class="rounded-lg border border-[var(--rule)] py-2.5 text-[var(--ink)]"
          >
            Methodology
          </a>
          <a
            href="/live"
            onclick={() => (moreOpen = false)}
            class="rounded-lg border border-[var(--rule)] py-2.5 text-[var(--ink)]"
          >
            Live Status
          </a>
          <a
            href="/play"
            onclick={() => (moreOpen = false)}
            class="rounded-lg border border-[var(--rule)] py-2.5 text-[var(--ink)]"
          >
            Play Beta
          </a>
        </div>
      </div>
    {/if}
    <div class="grid grid-cols-4 px-2 py-1.5 text-[11px] font-medium">
      <a
        href="/"
        onclick={() => (moreOpen = false)}
        class="flex flex-col items-center gap-0.5 py-1.5 {isActive('/', $page.url.pathname)
          ? 'text-[var(--crimson)]'
          : 'text-[var(--ink-muted)]'}"
      >
        <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
          <polygon points="6 4 20 12 6 20 6 4" />
        </svg>
        <span>Watch</span>
      </a>
      <a
        href="/leaderboard"
        onclick={() => (moreOpen = false)}
        class="flex flex-col items-center gap-0.5 py-1.5 {isActive('/leaderboard', $page.url.pathname)
          ? 'text-[var(--crimson)]'
          : 'text-[var(--ink-muted)]'}"
      >
        <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
          <path d="M18 20V10M12 20V4M6 20v-6" stroke-linecap="round" />
        </svg>
        <span>Ranks</span>
      </a>
      <a
        href="/join"
        onclick={() => (moreOpen = false)}
        class="flex flex-col items-center gap-0.5 py-1.5 {isActive('/join', $page.url.pathname)
          ? 'text-[var(--crimson)]'
          : 'text-[var(--ink-muted)]'}"
      >
        <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
          <path d="M12 5v14M5 12h14" stroke-linecap="round" />
        </svg>
        <span>Join</span>
      </a>
      <button
        type="button"
        onclick={() => (moreOpen = !moreOpen)}
        class="flex cursor-pointer flex-col items-center gap-0.5 py-1.5 {moreOpen
          ? 'text-[var(--crimson)]'
          : 'text-[var(--ink-muted)]'}"
      >
        <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
          <circle cx="5" cy="12" r="1.5" fill="currentColor" />
          <circle cx="12" cy="12" r="1.5" fill="currentColor" />
          <circle cx="19" cy="12" r="1.5" fill="currentColor" />
        </svg>
        <span>More</span>
      </button>
    </div>
  </nav>
</div>
