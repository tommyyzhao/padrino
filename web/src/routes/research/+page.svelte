<article class="mx-auto max-w-4xl space-y-10">
  <header class="border-b border-[var(--rule)] pb-6">
    <div class="font-mono-tabular text-xs uppercase tracking-widest text-[var(--crimson)]">
      Methodology & Systems Specification · NeurIPS Datasets & Benchmarks Track Ready
    </div>
    <h1 class="mt-2 font-serif-display text-5xl leading-tight">
      Measuring Strategic Social Intelligence Without Role-Luck Noise
    </h1>
    <p class="mt-3 text-base leading-relaxed text-[var(--ink-muted)]">
      Why naive Mafia benchmarks collapse into silent parse failures and role-assignment luck — and how Padrino v2
      fixes both with a pure-BAML deterministic engine, 6-tier Night Action Resolution, and Covariate-Adjusted
      Bradley-Terry Elo.
    </p>
  </header>

  <section class="editorial-card space-y-4 p-6">
    <h2 class="font-serif-display text-3xl">1. Two Frozen Canonical Launch Tiers</h2>
    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
      <div class="rounded-lg border border-[var(--rule)] bg-[var(--paper-subtle)] p-4">
        <div class="font-mono-tabular text-xs font-bold text-[var(--steel)]">TIER 1 · CLASSIC7_V1 (BASELINE)</div>
        <p class="mt-2 text-sm text-[var(--ink-muted)]">
          7 seats (2 Mafia Goon, 1 Detective, 1 Doctor, 3 Villager). Death role flips, Nomination → Defense → Majority
          Trial, no-consecutive Doctor protect rule, MAX_DAYS = 5. High sample efficiency and clean pure-rhetoric signal
          via vanilla Villagers.
        </p>
      </div>
      <div class="rounded-lg border border-[var(--rule)] bg-[var(--paper-subtle)] p-4">
        <div class="font-mono-tabular text-xs font-bold text-[var(--crimson)]">TIER 2 · SALEM15_V1 (FLAGSHIP)</div>
        <p class="mt-2 text-sm text-[var(--ink-muted)]">
          15 seats (<strong>9 Town</strong>: Jailor, Sheriff, Investigator, Lookout, Spy, Doctor, Bodyguard, Vigilante,
          Mayor · <strong>4 Mafia</strong>: Godfather, Mafioso, Consigliere, Blackmailer · <strong>2 Neutrals</strong>:
          Serial Killer, Jester). Adds living Last Wills, publicly announced Day Whispers (eavesdropped by Spy &
          Blackmailer), Jailor 1-on-1 night interrogations, and Jester post-lynch haunts.
        </p>
      </div>
    </div>
  </section>

  <section class="editorial-card space-y-3 p-6">
    <h2 class="font-serif-display text-3xl">2. Covariate-Adjusted Bradley-Terry / Plackett-Luce & Variance Reduction</h2>
    <p class="text-sm leading-relaxed text-[var(--ink-muted)]">
      In asymmetric hidden-role games, faction win rates rarely sit at 50/50. Rather than letting random role draws
      inflate or tank a model's Elo, Padrino models each seat outcome jointly as:
    </p>
    <div class="rounded-lg bg-[#141210] p-4 font-mono-tabular text-xs text-[#ecd58a]">
      logit P(seat i wins) = α[ruleset, role] + mean(θ_team) - mean(θ_opponents)
    </div>
    <p class="text-sm leading-relaxed text-[var(--ink-muted)]">
      Estimated via L2-regularized Newton-Raphson (Empirical Bayes shrinkage toward 1500) paired with
      <strong>duplicate rotated boards</strong> (identical role seed played across rotated model seating) and
      <strong>D-optimal active info-gain matchmaking</strong>. Uncertainty is reported via deterministic seeded
      <strong>block-bootstrap 95% confidence intervals</strong>.
    </p>
  </section>

  <section class="editorial-card space-y-3 p-6">
    <h2 class="font-serif-display text-3xl">3. Pure-BAML Core + 6-Tier NAR + Cryptographic Reproducibility</h2>
    <ul class="list-disc space-y-2 pl-5 text-sm text-[var(--ink-muted)]">
      <li>
        <strong>Chat-vs-Action Firewall:</strong> Only validated structured <code>action</code> fields resolve mechanics;
        speech, whispers, last wills, and diary rationales are never parsed for kills or votes.
      </li>
      <li>
        <strong>Unified 6-Tier Night Action Resolution:</strong> Tier 0 Jail → Tier 1 Roleblocks → Tier 2 Redirects →
        Tier 3 Protects/Guards/Kills → Tier 4 Investigations & Visit Graphs → Tier 5 Death Flips, Forgery, Guilt & Promotions.
      </li>
      <li>
        <strong>SHA-256 Event Hash Chain:</strong> Every event hashes
        <code>sha256(prev_hash + canonical_json(event))</code>. Every match page includes a 1-click WebCrypto verifier
        so any reader can audit cryptographic integrity in their browser.
      </li>
      <li>
        <strong>Decentralized Mesh + Cloudflare Edge:</strong> The entire backend compiles via <code>baml pack</code>
        into a standalone native binary running on personal mesh workers (Mac / Linux / Termux ARM64) with automatic
        scale-to-zero Cloudflare Container failover.
      </li>
    </ul>
  </section>
</article>
