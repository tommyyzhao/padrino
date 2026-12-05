<script lang="ts">
  import { onMount } from 'svelte';
  import type { TheaterBeat, TimelinePayload } from '$lib/types';
  import { fetchBundle, verifyBundleHashChain } from '$lib/api';
  import { formatPhase, formatRole, formatRuleset, formatWinner } from '$lib/format';
  import {
    classifyNightActionKind,
    deriveSnapshotAtBeat,
    formatBeatCaption,
    humanizeSeatMentions,
    isNightActionBeat,
    seatRing,
    SECRET_KINDS as SECRET,
    SPOKEN_KINDS as SPOKEN,
    splitIntoTexts
  } from '$lib/theater/stage';
  import { fetchPersonas, personaColor, resolvePersona, type PersonaRow } from '$lib/theater/personas';
  import NoirAvatar from './NoirAvatar.svelte';

  interface Props {
    data: TimelinePayload;
  }

  let { data }: Props = $props();

  // One step (a text message, or a non-spoken beat) per STEP pixels of scroll inside the stage box.
  const STEP = 90;
  const SPEEDS = [1, 2, 4];
  // Phones: height of the strip under the table where the texts dock.
  const DOCK = 136;
  const OFFSTAGE = new Set(['diary', 'last_will']);

  let scroller: HTMLDivElement | undefined = $state();
  let w = $state(1000);
  let h = $state(625);
  // Where the viewer is: beat index + which text of that beat. Steps are derived from it, so the
  // place survives the step list changing (Roles toggle, phone rotation).
  let cur = $state({ i: 0, c: 0 });
  let playing = $state(false);
  let speed = $state(1);
  let godMode = $state(true);
  let armed = $state(false);
  let drawerOpen = $state(false);
  let sideTab = $state<'transcript' | 'thoughts' | 'details'>('transcript');
  let viewerSuspects = $state<Set<string>>(new Set());
  let personaRows = $state<PersonaRow[]>([]);
  let verifying = $state(false);
  let verifyResult = $state<{
    valid: boolean;
    verifiedCount: number;
    failedSequence: number | null;
    reason: string | null;
  } | null>(null);

  const timeline = $derived(data.timeline);
  const castBy = $derived(Object.fromEntries(timeline.cast.map((c) => [c.seat_id, c])));

  const compact = $derived(w < 520);

  // Every spoken line as a run of short texts; narrow stages get shorter ones.
  const texts = $derived(
    new Map(
      timeline.beats
        .filter((b) => SPOKEN.has(b.kind))
        .map((b) => [b.id, splitIntoTexts(humanizeSeatMentions(b.text, castBy), w < 900 ? 90 : 140)])
    )
  );

  // With Roles on, secret backroom chat + night role actions/results play on stage; with Roles off
  // (Fog-of-War play-along), private chat and night role moves stay hidden.
  const steps = $derived(
    timeline.beats.flatMap((b, i) => {
      if (isNightActionBeat(b, timeline.beats, castBy)) {
        return godMode ? [{ i, c: 0, n: 1 }] : [];
      }
      if (OFFSTAGE.has(b.kind) || (godMode ? b.kind === 'whisper_announce' : SECRET.has(b.kind))) return [];
      const n = Math.max(1, texts.get(b.id)?.length ?? 0);
      return Array.from({ length: n }, (_, c) => ({ i, c, n }));
    })
  );
  const lastPos = $derived(Math.max(0, steps.length - 1));
  const pos = $derived.by(() => {
    const first = steps.findIndex((s) => s.i >= cur.i);
    if (first < 0) return lastPos;
    const s = steps[first];
    return s.i === cur.i ? first + Math.min(cur.c, s.n - 1) : first;
  });
  const step = $derived(steps[pos] ?? { i: 0, c: 0, n: 1 });
  const beatIndex = $derived(step.i);
  const beat = $derived<TheaterBeat | undefined>(timeline.beats[beatIndex]);
  const snap = $derived(deriveSnapshotAtBeat(timeline, beatIndex));
  const caption = $derived(beat ? formatBeatCaption(beat, timeline, castBy, godMode) : null);
  const chunks = $derived(beat ? (texts.get(beat.id) ?? []) : []);
  const speaker = $derived(chunks.length && beat?.actor_seat ? castBy[beat.actor_seat] : null);

  const many = $derived(timeline.cast.length > 8);
  const avatarSize = $derived(
    many ? Math.round(Math.max(32, Math.min(54, w * 0.05))) : Math.round(Math.max(42, Math.min(68, w * 0.065)))
  );
  // Ring points are avatar centres; names hang below, so the ring sits a little above the middle.
  // Phones have no room for texts inside the ring: the table takes the stage above the dock, as
  // large as the labels allow, with squared-off corners when 15 have to fit.
  const table = $derived.by(() => {
    if (!compact) return { rx: 44, ry: 37, cy: 46, square: 2 };
    const top = 28 + avatarSize * 0.6;
    const bottom = h - DOCK - avatarSize * 0.6 - 32;
    return {
      rx: 50 - 3800 / w,
      ry: ((bottom - top) / 2 / h) * 100,
      cy: ((top + bottom) / 2 / h) * 100,
      square: many ? 3 : 2
    };
  });
  const ring = $derived(
    seatRing(timeline.cast.length, w / Math.max(1, h), table.rx, table.ry, table.square).map((p) => ({
      x: p.x,
      y: p.y - 50 + table.cy
    }))
  );
  const ringBy = $derived(Object.fromEntries(timeline.cast.map((c, i) => [c.seat_id, ring[i]])));
  // Short phones: when neighbours would touch, role chips give way to a faction-coloured name.
  const cramped = $derived(
    compact &&
      ring.some((a, i) => {
        const b = ring[(i + 1) % ring.length];
        return Math.hypot(((a.x - b.x) * w) / 100, ((a.y - b.y) * h) / 100) < avatarSize * 1.2 + 29;
      })
  );

  const seats = $derived.by(() => {
    const seen = new Map<string, number>();
    return timeline.cast.map((c, i) => {
      const dup = seen.get(c.model_slug) ?? 0;
      seen.set(c.model_slug, dup + 1);
      const persona = resolvePersona(c.model_slug, personaRows);
      return { c, at: ring[i], persona, color: personaColor(persona, c.lab), mirror: dup % 2 === 1 };
    });
  });
  const speakerSeat = $derived(speaker ? seats.find((s) => s.c.seat_id === speaker.seat_id) : undefined);

  // The thread shows the latest few texts of the current line; older ones dim, then leave.
  const shown = $derived.by(() => {
    const from = Math.max(0, step.c + 1 - (w < 900 ? 3 : 4));
    return chunks.slice(from, step.c + 1).map((text, j) => ({ k: from + j, text, age: step.c - from - j }));
  });
  const announce = $derived(
    speaker ? `${speaker.display_name}: ${chunks[step.c] ?? ''}` : caption ? `${caption.headline}. ${caption.body}` : ''
  );

  const mood = $derived(
    beat?.phase.includes('Night') ? 'night' : beat?.phase.includes('Trial') || beat?.phase.includes('Defense') ? 'trial' : 'day'
  );
  const phaseLabel = $derived(
    !beat ? '' : beat.day === 0 ? formatPhase(beat.phase) : `Day ${beat.day} · ${formatPhase(beat.phase)}`
  );

  // Tail to the edge of the speaker's seat (avatar + labels), in percent of the stage. It starts at
  // the newest text, or at the name line when the speaker sits above the thread; both are measured
  // because texts wrap. On phones the texts are docked, so it points from the middle of the table.
  let threadEl: HTMLDivElement | undefined = $state();
  let origin = $state<{ x: number; y: number } | null>(null);
  $effect(() => {
    void [w, h, step];
    const at = speaker ? ringBy[speaker.seat_id] : null;
    const st = threadEl?.closest('.stage')?.getBoundingClientRect();
    const newest = threadEl?.querySelector<HTMLElement>('.txt:last-of-type');
    const head = threadEl?.querySelector<HTMLElement>('.thread-head');
    if (!at || !st || !threadEl || !newest || !head) origin = null;
    else if (compact) origin = { x: w / 2, y: (table.cy / 100) * h };
    else {
      const tr = threadEl.getBoundingClientRect();
      const r = ((at.y / 100) * h < tr.top - st.top + tr.height / 2 ? head : newest).getBoundingClientRect();
      origin = { x: r.left - st.left + r.width / 2, y: r.top - st.top + r.height / 2 };
    }
  });
  const tail = $derived.by(() => {
    const at = speaker ? ringBy[speaker.seat_id] : null;
    if (!at || !origin) return null;
    const labels = compact ? 34 : 50;
    const hw = avatarSize * 0.75;
    const top = (at.y / 100) * h - avatarSize * 0.6;
    const hh = (avatarSize * 1.2 + labels) / 2;
    const dx = (at.x / 100) * w - origin.x;
    const dy = top + hh - origin.y;
    const len = Math.hypot(dx, dy);
    // stop where the line meets the seat's box, a few pixels short
    const reach = len * (1 - Math.min(hw / Math.abs(dx || 1e-6), hh / Math.abs(dy || 1e-6))) - 5;
    if (reach < 12) return null;
    const half = compact ? 5 : 11;
    const px = (-dy / len) * half;
    const py = (dx / len) * half;
    const o = origin;
    const pt = (x: number, y: number) => `${((o.x + x) / w) * 100},${((o.y + y) / h) * 100}`;
    return `${pt(px, py)} ${pt(-px, -py)} ${pt((dx / len) * reach, (dy / len) * reach)}`;
  });

  const lines = $derived(
    Object.entries(snap.votes)
      .map(([from, to]) => ({ a: ringBy[from], b: ringBy[to], hot: from === beat?.actor_seat }))
      .filter((l) => l.a && l.b)
  );
  const challengeLine = $derived(
    snap.activeChallenge && ringBy[snap.activeChallenge.from] && ringBy[snap.activeChallenge.to]
      ? { a: ringBy[snap.activeChallenge.from], b: ringBy[snap.activeChallenge.to] }
      : null
  );
  const whisperLine = $derived.by(() => {
    const wh = snap.activeWhisper;
    if (!wh || !ringBy[wh.from] || !ringBy[wh.to]) return null;
    return { a: ringBy[wh.from], b: ringBy[wh.to] };
  });
  const nightActionLine = $derived.by(() => {
    const na = godMode ? snap.activeNightAction : null;
    if (!na || na.from === na.to || !ringBy[na.from] || !ringBy[na.to]) return null;
    return { a: ringBy[na.from], b: ringBy[na.to], kind: na.kind };
  });
  const isCurrentNightAction = $derived(beat ? isNightActionBeat(beat, timeline.beats, castBy) : false);

  const keyMoments = $derived.by(() => {
    const out: Array<{ p: number; pct: number; label: string; kind: string }> = [];
    steps.forEach((s, p) => {
      if (s.c) return;
      const b = timeline.beats[s.i];
      const pct = (p / Math.max(1, lastPos)) * 100;
      if (b.kind === 'death') {
        const name = b.target_seat ? (castBy[b.target_seat]?.display_name ?? b.target_seat) : 'Player';
        out.push({ p, pct, label: `Day ${b.day} · ${name} eliminated`, kind: 'death' });
      } else if (b.kind === 'verdict') {
        out.push({ p, pct, label: formatWinner(timeline.winner_faction, 'wins'), kind: 'verdict' });
      }
    });
    return out;
  });

  const visibleTranscript = $derived(
    timeline.beats.slice(0, beatIndex + 1).filter((b) => {
      if (b.kind === 'phase') return false;
      if (isNightActionBeat(b, timeline.beats, castBy)) return godMode;
      if (OFFSTAGE.has(b.kind)) return false;
      return godMode || !(b.visibility === 'Mafia' || b.visibility === 'Whisper' || b.visibility === 'Jail');
    })
  );
  const hiddenThoughts = $derived(
    timeline.beats.slice(0, beatIndex + 1).filter((b) => b.kind === 'diary' || b.kind === 'intel' || SECRET.has(b.kind))
  );
  const latestWills = $derived.by(() => {
    const map = new Map<string, string>();
    for (let i = 0; i <= beatIndex && i < timeline.beats.length; i++) {
      const b = timeline.beats[i];
      if (b.kind === 'last_will' && b.actor_seat && (godMode || b.visibility === 'Public')) {
        map.set(b.actor_seat, humanizeSeatMentions(b.text, castBy));
      } else if (b.kind === 'death' && b.target_seat && b.meta?.last_will) {
        map.set(b.target_seat, humanizeSeatMentions(b.meta.last_will, castBy));
      }
    }
    return [...map.entries()];
  });

  function goToPos(p: number): void {
    const s = steps[Math.max(0, Math.min(lastPos, p))];
    if (s) cur = { i: s.i, c: s.c };
  }

  function goToBeat(idx: number): void {
    cur = { i: idx, c: 0 };
  }

  function onScroll(): void {
    if (!scroller) return;
    const s = steps[Math.max(0, Math.min(lastPos, Math.round(scroller.scrollTop / STEP)))];
    if (s && (s.i !== step.i || s.c !== step.c)) cur = { i: s.i, c: s.c };
  }

  // Controls, keys and a changed step list all move the scroll position to match.
  $effect(() => {
    const top = pos * STEP;
    void steps;
    if (scroller && Math.round(scroller.scrollTop / STEP) !== pos) scroller.scrollTop = top;
  });

  function togglePlay(): void {
    if (!playing && pos >= lastPos) goToPos(0);
    playing = !playing;
  }

  function onKey(e: KeyboardEvent): void {
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') goToPos(pos + 1);
    else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') goToPos(pos - 1);
    else if (e.key === ' ') togglePlay();
    else if (e.key === 'Escape') {
      armed = false;
      scroller?.blur();
      return;
    } else return;
    e.preventDefault();
  }

  function toggleSuspect(seatId: string): void {
    if (godMode) return;
    const next = new Set(viewerSuspects);
    if (!next.delete(seatId)) next.add(seatId);
    viewerSuspects = next;
  }

  async function runCryptoVerify(): Promise<void> {
    verifying = true;
    try {
      verifyResult = await verifyBundleHashChain(await fetchBundle(timeline.game_id));
    } catch {
      verifyResult = { valid: false, verifiedCount: 0, failedSequence: null, reason: 'fetch_failed' };
    } finally {
      verifying = false;
    }
  }

  // Fresh match: stop, clear marks, open on the first spoken line.
  let lastGameId = '';
  $effect(() => {
    if (timeline.game_id === lastGameId) return;
    lastGameId = timeline.game_id;
    playing = false;
    viewerSuspects = new Set();
    verifyResult = null;
    goToBeat(Math.max(0, timeline.beats.findIndex((b) => SPOKEN.has(b.kind))));
  });

  // Autoplay: reading time per text (about 60ms a character at 1x, never under 900ms).
  $effect(() => {
    if (!playing) return;
    const p = pos;
    if (p >= lastPos) {
      playing = false;
      return;
    }
    const baseMs = speaker
      ? (chunks[step.c]?.length ?? 0) * 60
      : isCurrentNightAction
        ? Math.max(1500, (caption?.body.length ?? 0) * 42)
        : 0;
    const ms = Math.max(900, baseMs) / speed;
    const t = setTimeout(() => goToPos(p + 1), ms);
    return () => clearTimeout(t);
  });

  onMount(() => {
    void fetchPersonas().then((rows) => (personaRows = rows));
  });

  const factionClass = (f: string): string => (f === 'Mafia' ? 'mafia' : f === 'Town' ? 'town' : 'neutral');
  const ctl =
    'flex h-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-[#bfb6a8] transition hover:text-[#f3ece0]';
</script>

<svelte:window
  onpointerdown={(e) => {
    if (armed && scroller && !scroller.contains(e.target as Node)) armed = false;
  }}
/>

<div class="noir-stage-shell overflow-hidden shadow-xl">
  <div class="grid grid-cols-1 {drawerOpen ? 'lg:grid-cols-12' : ''}">
    <div class="{drawerOpen ? 'lg:col-span-8' : ''} flex min-w-0 flex-col bg-[#0c0b0a]">
      <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
      <div
        bind:this={scroller}
        bind:clientWidth={w}
        bind:clientHeight={h}
        class="scroller no-scrollbar"
        class:armed
        class:many
        role="region"
        aria-label="Match replay. Scroll or use the arrow keys to step through the game."
        tabindex="0"
        onscroll={onScroll}
        onkeydown={onKey}
        onpointerdown={() => (armed = true)}
      >
        <div class="track" style="height: calc(100cqh + {lastPos * STEP}px)">
          <div class="stage {mood}" class:cramped style="--dock: {DOCK}px">
            <div class="mood night-layer"></div>
            <div class="mood trial-layer"></div>
            <div
              class="table-edge"
              style="inset: {table.cy - table.ry * 0.75}% {50 - table.rx * 0.75}% {100 - table.cy - table.ry * 0.75}%;
                border-radius: {compact && many ? 38 : 50}%"
            ></div>

            <svg class="overlay" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {#each lines as l}
                <line x1={l.a.x} y1={l.a.y} x2={l.b.x} y2={l.b.y} class="vote" class:hot={l.hot} />
              {/each}
              {#if challengeLine}
                <line x1={challengeLine.a.x} y1={challengeLine.a.y} x2={challengeLine.b.x} y2={challengeLine.b.y} class="vote hot" />
              {/if}
              {#if whisperLine}
                <line
                  x1={whisperLine.a.x}
                  y1={whisperLine.a.y}
                  x2={whisperLine.b.x}
                  y2={whisperLine.b.y}
                  class="whisper"
                />
              {/if}
              {#if nightActionLine}
                <line
                  x1={nightActionLine.a.x}
                  y1={nightActionLine.a.y}
                  x2={nightActionLine.b.x}
                  y2={nightActionLine.b.y}
                  class="night-action {nightActionLine.kind}"
                />
              {/if}
              {#if tail}<polygon points={tail} class="tail" class:needle={compact} style="--lab: {speakerSeat?.color || '#d9d5c9'}" />{/if}
            </svg>

            <div class="corner left">{phaseLabel}</div>
            <div class="corner right">{formatRuleset(timeline.ruleset_id)} · {pos + 1} / {steps.length}</div>

            {#each seats as { c, at, persona, color, mirror } (c.seat_id)}
              {@const alive = snap.alive[c.seat_id] ?? true}
              {@const known = godMode || snap.revealedByTable.has(c.seat_id)}
              {@const isSpeaker = beat?.actor_seat === c.seat_id}
              {@const suspect = !godMode && viewerSuspects.has(c.seat_id)}
              <button
                type="button"
                class="seat"
                class:speaker={isSpeaker}
                class:target={beat?.target_seat === c.seat_id}
                class:out={!alive}
                style="left: {at.x}%; top: {at.y}%; --half: {avatarSize * 0.6}px; --lab: {color || '#ecd58a'}"
                title="{persona.title} · {c.model_label}. {persona.vibe}"
                aria-label="{c.display_name}, {c.model_label}{known ? `, ${formatRole(c.role)}` : ''}{alive
                  ? ''
                  : ', eliminated'}{suspect ? ', marked suspect' : ''}"
                aria-pressed={godMode ? undefined : suspect}
                onclick={() => toggleSuspect(c.seat_id)}
              >
                <span class="relative">
                  <NoirAvatar {persona} lab={c.lab} size={avatarSize} dead={!alive} speaking={isSpeaker && alive} {mirror} />
                  {#if !alive}<span class="out-stamp">OUT</span>{/if}
                </span>
                <span class="seat-name {cramped && known ? `as-${factionClass(c.faction)}` : ''}">{c.display_name}</span>
                <span class="seat-model">{c.model_label}</span>
                {#if known}
                  <span class="chip {factionClass(c.faction)}">{formatRole(c.role)}</span>
                {:else if suspect}
                  <span class="chip mafia">Suspect</span>
                {/if}
              </button>
            {/each}

            {#if beat && caption}
              {#key beat.id}
                <div class="centre" class:threaded={!!speaker}>
                  {#if speaker && speakerSeat}
                    {@const more = step.c < step.n - 1}
                    <div
                      bind:this={threadEl}
                      class="thread {beat.kind}"
                      style="--lab: {speakerSeat.color || '#d9d5c9'}"
                    >
                      <div class="thread-head">
                        <span class="who">{speaker.display_name}</span>
                        <span class="what">{speakerSeat.persona.title} · {speaker.model_label}</span>
                        {#if beat.kind !== 'speech'}<span class="channel">{caption.channel}</span>{/if}
                        {#if beat.meta?.cut === 'true'}<span class="cut" role="img" title="Cut at the length limit" aria-label="Cut at the length limit">…</span>{/if}
                        {#if more}<span class="typing in-head" aria-hidden="true"><i></i><i></i><i></i></span>{/if}
                      </div>
                      <div class="texts">
                        {#each shown as t (t.k)}
                          <p class="txt age-{t.age}">{t.text}</p>
                        {/each}
                        {#if more}<span class="typing" aria-hidden="true"><i></i><i></i><i></i></span>{/if}
                      </div>
                    </div>
                  {:else if beat.kind === 'phase'}
                    <div class="card title">
                      <div class="eyebrow">{beat.day === 0 ? 'Before dawn' : `Day ${beat.day}`}</div>
                      <div class="big">{formatPhase(beat.phase)}</div>
                      <p>{caption.body}</p>
                    </div>
                  {:else if beat.kind === 'death'}
                    <div class="card death">
                      <div class="stamp">Eliminated</div>
                      <div class="big">{beat.meta?.display_name ?? caption.headline}</div>
                      <p>{caption.body}</p>
                      {#if beat.meta?.last_will}
                        <blockquote>{beat.meta.last_will}</blockquote>
                      {/if}
                    </div>
                  {:else if beat.kind === 'verdict'}
                    <div class="card title verdict">
                      <div class="eyebrow">Final verdict</div>
                      <div class="big">{caption.headline}</div>
                      <p>{caption.body}</p>
                    </div>
                  {:else if isCurrentNightAction}
                    <div class="card note night-action {classifyNightActionKind(beat)}">
                      <div class="eyebrow">{caption.channel}</div>
                      <p>{caption.body || caption.headline}</p>
                    </div>
                  {:else}
                    <div class="card note">
                      <div class="eyebrow">{caption.channel}</div>
                      <p>{caption.body || caption.headline}</p>
                    </div>
                  {/if}
                </div>
              {/key}
            {/if}

            <div class="sr-only" aria-live="polite">{announce}</div>
            <div class="touch-hint">Tap to scroll through the match</div>
          </div>
        </div>
      </div>

      <!-- Win odds -->
      {#if beat}
        <div
          class="flex h-1 w-full overflow-hidden bg-[#24201b]"
          role="img"
          aria-label="Win odds: Town {Math.round(beat.town_win_prob * 100)}%, Mafia {Math.round(
            beat.mafia_win_prob * 100
          )}%, Neutral {Math.round(beat.neutral_win_prob * 100)}%"
        >
          <div class="odds bg-[#4b7da5]" style="width: {beat.town_win_prob * 100}%"></div>
          <div class="odds bg-[#c9922c]" style="width: {beat.neutral_win_prob * 100}%"></div>
          <div class="odds bg-[#b3122e]" style="width: {beat.mafia_win_prob * 100}%"></div>
        </div>
        <div class="flex justify-between px-3 pt-1.5 text-[11px] font-medium sm:px-4">
          <span class="text-[#8cb9de]">Town {Math.round(beat.town_win_prob * 100)}%</span>
          {#if beat.neutral_win_prob > 0.01}
            <span class="text-[#e6b24c]">Neutral {Math.round(beat.neutral_win_prob * 100)}%</span>
          {/if}
          <span class="text-[#ff7588]">Mafia {Math.round(beat.mafia_win_prob * 100)}%</span>
        </div>
      {/if}

      <!-- One control row -->
      <div class="flex flex-wrap items-center gap-x-1 gap-y-1 px-2 pb-2 pt-1 sm:flex-nowrap sm:gap-x-2 sm:px-3">
        <button type="button" onclick={togglePlay} aria-label={playing ? 'Pause' : 'Play'} class="{ctl} w-8">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="currentColor">
            {#if playing}
              <rect x="6" y="4" width="4" height="16" /><rect x="14" y="4" width="4" height="16" />
            {:else}
              <polygon points="7 4 20 12 7 20" />
            {/if}
          </svg>
        </button>
        <button type="button" onclick={() => goToPos(pos - 1)} aria-label="Previous line" class="{ctl} w-8">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <button type="button" onclick={() => goToPos(pos + 1)} aria-label="Next line" class="{ctl} w-8">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <polyline points="9 18 15 12 9 6" />
          </svg>
        </button>

        <div class="relative order-first flex h-6 w-full items-center sm:order-none sm:w-auto sm:flex-1">
          <input
            type="range"
            aria-label="Replay position"
            min={0}
            max={lastPos}
            value={pos}
            oninput={(e) => goToPos(Number(e.currentTarget.value))}
            class="scrub w-full cursor-pointer"
          />
          <div class="pointer-events-none absolute inset-x-1.5 top-1/2">
            {#each keyMoments as m}
              <span
                title={m.label}
                class="absolute h-2 w-0.5 -translate-y-1/2 {m.kind === 'death' ? 'bg-[#e04258]' : 'bg-[#ecd58a]'}"
                style="left: {m.pct}%"
              ></span>
            {/each}
          </div>
        </div>

        <button
          type="button"
          onclick={() => (speed = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length])}
          aria-label="Autoplay speed {speed}x"
          class="{ctl} font-mono-tabular ml-auto w-9 text-xs sm:ml-0"
        >
          {speed}x
        </button>
        <button
          type="button"
          onclick={() => (godMode = !godMode)}
          aria-pressed={godMode}
          title={godMode ? 'Hide roles and play along spoiler-free' : 'Show every role and private chat'}
          class="{ctl} px-2 text-xs font-medium {godMode ? '!text-[#ecd58a]' : ''}"
        >
          Roles
        </button>
        <button
          type="button"
          onclick={() => (drawerOpen = !drawerOpen)}
          aria-pressed={drawerOpen}
          class="{ctl} px-2 text-xs font-medium {drawerOpen ? '!text-[#ecd58a]' : ''}"
        >
          Details
        </button>
      </div>
    </div>

    {#if drawerOpen}
      <aside class="flex max-h-[540px] flex-col border-t border-[#26221d] bg-[#141210] lg:col-span-4 lg:border-l lg:border-t-0">
        <div class="flex items-center border-b border-[#26221d] text-xs">
          {#each [['transcript', 'Transcript'], ['thoughts', 'Thoughts'], ['details', 'Wills & Proof']] as const as [id, label]}
            <button
              type="button"
              onclick={() => (sideTab = id)}
              class="flex-1 cursor-pointer border-b-2 px-2 py-2.5 font-medium transition {sideTab === id
                ? 'border-[#ecd58a] text-[#ecd58a]'
                : 'border-transparent text-[#8c8376] hover:text-[#f3ece0]'}"
            >
              {label}
            </button>
          {/each}
        </div>

        <div class="flex-1 space-y-2 overflow-y-auto p-3 text-xs">
          {#if sideTab === 'transcript'}
            {#each visibleTranscript.slice(-40).reverse() as b (b.id)}
              {@const cap = formatBeatCaption(b, timeline, castBy, godMode)}
              <button
                type="button"
                onclick={() => goToBeat(timeline.beats.indexOf(b))}
                class="block w-full cursor-pointer rounded-lg border p-2.5 text-left transition {b.id === beat?.id
                  ? 'border-[#ecd58a] bg-[#221e17]'
                  : 'border-[#25211c] bg-[#191613] hover:border-[#494238]'}"
              >
                <div class="mb-1 text-[11px] font-medium text-[#d7cfc2]">Day {b.day} · {cap.headline}</div>
                <p class="leading-relaxed text-[#ece5d9]">{cap.body}</p>
              </button>
            {:else}
              <p class="py-6 text-center text-[#8c8376]">Scroll the table to follow the conversation.</p>
            {/each}
          {:else if sideTab === 'thoughts'}
            {#if !godMode}
              <p class="rounded-lg border border-[#3a556e] bg-[#132230] p-3 text-[#a9c8e3]">
                Private thoughts and backroom chats are hidden. Turn on <strong>Roles</strong> to read them.
              </p>
            {:else}
              {#each hiddenThoughts.slice(-30).reverse() as b (b.id)}
                {@const actor = b.actor_seat ? castBy[b.actor_seat] : null}
                <div class="rounded-lg border border-[#2d2522] bg-[#1b1514] p-2.5">
                  <div class="mb-1 text-[11px] font-medium text-[#e6b24c]">
                    Day {b.day} · {actor ? `${actor.display_name} (${formatRole(actor.role)})` : 'Private'}
                  </div>
                  <p class="italic leading-relaxed text-[#e6dfd2]">{humanizeSeatMentions(b.text, castBy)}</p>
                </div>
              {:else}
                <p class="py-6 text-center text-[#8c8376]">Scroll on to see players’ private reasoning.</p>
              {/each}
            {/if}
          {:else}
            {#each latestWills as [seatId, willText] (seatId)}
              {@const cm = castBy[seatId]}
              <div class="rounded-lg border border-[#6e5e3d] bg-[#d9d5c9] p-3 text-[#15140f]">
                <div class="mb-1 text-[11px] font-bold text-[#8f1626]">
                  Last will · {cm ? `${cm.display_name} (${formatRole(cm.role)})` : seatId}
                </div>
                <p class="whitespace-pre-wrap font-mono-tabular text-[11px] leading-relaxed">{willText}</p>
              </div>
            {/each}

            <div class="space-y-2 rounded-lg border border-[#2c2721] bg-[#191613] p-3">
              <div class="text-[11px] font-semibold uppercase tracking-wider text-[#9c9385]">Match proof</div>
              <p class="text-[11px] leading-relaxed text-[#a89f91]">
                Every turn is SHA-256 hash-chained from start to finish, so the transcript cannot be altered afterwards.
              </p>
              <div class="break-all font-mono-tabular text-[10px] text-[#ecd58a]">{timeline.tip_hash}</div>
              <button
                type="button"
                onclick={runCryptoVerify}
                disabled={verifying}
                class="w-full cursor-pointer rounded-lg bg-[#f3ece0] px-3 py-2 text-xs font-bold text-[#141210] transition hover:bg-[#ecd58a] disabled:opacity-50"
              >
                {verifying ? 'Verifying…' : 'Verify match integrity'}
              </button>
              {#if verifyResult}
                <div
                  class="rounded-lg border p-2.5 text-[11px] {verifyResult.valid
                    ? 'border-[#2c6e49] bg-[#11241a] text-[#7ee3ad]'
                    : 'border-[#b3122e] bg-[#2e1015] text-[#ff8596]'}"
                >
                  {verifyResult.valid
                    ? `✓ All ${verifyResult.verifiedCount} events match the chain.`
                    : `✕ Verification failed (${verifyResult.reason}).`}
                </div>
              {/if}
              <a
                href="/api/v1/games/{encodeURIComponent(timeline.game_id)}/bundle"
                target="_blank"
                class="block w-full rounded-lg border border-[#3a342c] px-3 py-2 text-center text-[11px] text-[#d7cfc2] hover:border-[#ecd58a]"
              >
                Download raw JSON log
              </a>
            </div>
          {/if}
        </div>
      </aside>
    {/if}
  </div>
</div>

<style>
  .scroller {
    position: relative;
    width: 100%;
    aspect-ratio: 3 / 4;
    max-height: 82vh;
    overflow-y: auto;
    container-type: size;
    outline: none;
  }
  /* 15 seats need a taller table on a phone */
  @media (max-width: 559px) {
    .scroller.many {
      aspect-ratio: 4 / 7;
    }
  }
  .scroller:focus-visible {
    box-shadow: inset 0 0 0 2px #ecd58a;
  }
  @media (min-width: 640px) {
    .scroller {
      aspect-ratio: 16 / 10;
    }
  }
  /* Touch: the page scrolls straight past until the viewer taps into the table. */
  @media (hover: none) {
    .scroller:not(.armed) {
      overflow: hidden;
    }
    .scroller:not(.armed) .touch-hint {
      display: block;
    }
  }

  .stage {
    position: sticky;
    top: 0;
    height: 100cqh;
    overflow: hidden;
    background: radial-gradient(ellipse at 50% 45%, #26211b 0%, #141210 55%, #0c0b0a 100%);
    color: #f1efe6;
    font-family: var(--font-sans);
  }
  .mood {
    position: absolute;
    inset: 0;
    opacity: 0;
    transition: opacity 0.6s ease;
  }
  .night-layer {
    background: radial-gradient(ellipse at 50% 45%, #18203a 0%, #0a0d18 55%, #06070c 100%);
  }
  .trial-layer {
    background: radial-gradient(ellipse at 50% 45%, #3a1319 0%, #180b0d 55%, #0c0707 100%);
  }
  .stage.night .night-layer,
  .stage.trial .trial-layer {
    opacity: 1;
  }
  .table-edge {
    position: absolute;
    border-radius: 50%;
    border: 1px solid rgba(236, 213, 138, 0.14);
    background: radial-gradient(ellipse, rgba(241, 239, 230, 0.05), transparent 70%);
  }
  .overlay {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }
  .overlay line {
    vector-effect: non-scaling-stroke;
    stroke: #ecd58a;
    stroke-width: 1;
    stroke-opacity: 0.26;
  }
  .overlay line.hot {
    stroke-width: 2;
    stroke-opacity: 0.95;
  }
  .overlay line.whisper {
    stroke-dasharray: 5 5;
    stroke-opacity: 0.8;
  }
  .overlay line.night-action {
    stroke: #6eb5e5;
    stroke-width: 2;
    stroke-dasharray: 6 4;
    stroke-opacity: 0.9;
  }
  .overlay line.night-action.protect {
    stroke: #5cd69a;
  }
  .overlay line.night-action.investigate {
    stroke: #6eb5e5;
  }
  .overlay line.night-action.attack {
    stroke: #e04258;
  }
  .card.night-action {
    border-color: rgba(110, 181, 229, 0.45);
  }
  .card.night-action.protect {
    border-color: rgba(92, 214, 154, 0.5);
  }
  .card.night-action.attack {
    border-color: rgba(224, 66, 88, 0.5);
  }
  .tail {
    fill: #d9d5c9;
  }
  /* Phones: texts are docked, so a needle on the table points at whoever is talking. */
  .tail.needle {
    fill: var(--lab);
    opacity: 0.75;
  }

  .corner {
    position: absolute;
    top: 3cqh;
    font-family: 'Bebas Neue', sans-serif;
    font-size: clamp(11px, 0.7cqw + 9px, 18px);
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #ecd58a;
  }
  .corner.left {
    left: 2.5cqw;
  }
  .corner.right {
    right: 2.5cqw;
    color: rgba(241, 239, 230, 0.4);
  }
  @container (max-width: 519px) {
    .corner {
      top: 1.6cqh;
    }
    .corner.right {
      display: none;
    }
  }

  .seat {
    position: absolute;
    z-index: 2;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 1px;
    transform: translate(-50%, calc(-1 * var(--half)));
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    cursor: default;
    white-space: nowrap;
    line-height: 1.15;
  }
  .seat-name {
    font-family: 'Bebas Neue', sans-serif;
    font-size: clamp(11px, 0.6cqw + 9px, 17px);
    letter-spacing: 0.08em;
    text-transform: uppercase;
    text-shadow: 0 1px 3px #000;
  }
  .seat.speaker .seat-name {
    color: #f1efe6;
    text-shadow:
      0 0 7px var(--lab),
      0 0 2px var(--lab),
      0 1px 3px #000;
  }
  .seat.target .seat-name {
    color: #ff5a70;
  }
  .seat-name.as-mafia {
    color: #ff5a70;
  }
  .seat-name.as-neutral {
    color: #e6b24c;
  }
  .stage.cramped .chip {
    display: none;
  }
  .seat.out .seat-name,
  .seat.out .seat-model {
    opacity: 0.45;
  }
  .seat.out .seat-name {
    text-decoration: line-through;
  }
  .seat-model {
    display: none;
    font-size: 10px;
    color: rgba(241, 239, 230, 0.55);
    text-shadow: 0 1px 3px #000;
  }
  @container (min-width: 880px) {
    .seat-model {
      display: block;
    }
  }
  .chip {
    margin-top: 1px;
    padding: 0 4px;
    border-radius: 2px;
    font-family: 'Courier Prime', monospace;
    font-size: clamp(8px, 0.25cqw + 7px, 10px);
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  .chip.town {
    background: #d9d5c9;
    color: #15140f;
  }
  .chip.mafia {
    background: #b3122e;
    color: #f6e9dc;
  }
  .chip.neutral {
    background: #b58428;
    color: #15140f;
  }
  .seat.out .chip {
    opacity: 0.7;
  }
  .out-stamp {
    position: absolute;
    left: 50%;
    top: 55%;
    transform: translate(-50%, -50%) rotate(-12deg);
    padding: 0 3px;
    border: 1.5px solid #e04258;
    background: rgba(12, 11, 10, 0.85);
    color: #ff6074;
    font-family: 'Special Elite', monospace;
    font-size: 10px;
    line-height: 1.3;
  }

  .centre {
    position: absolute;
    z-index: 3;
    inset: 7cqh 2cqw 11cqh;
    display: flex;
    flex-direction: column;
    align-items: center;
    pointer-events: none;
    animation: rise 0.18s ease-out;
  }
  /* Auto margins centre whatever fits; whatever does not fit overflows from the pinned edge. */
  .centre > .thread,
  .centre > .card {
    margin-block: auto;
  }
  /* A thread keeps to the middle of the table, clear of the seats. */
  .centre.threaded {
    inset: 23cqh 2cqw 25cqh;
  }
  @container (max-width: 519px) {
    /* phones: cards sit on the table, texts dock under it */
    .centre {
      inset: 30px 2cqw calc(var(--dock) + 30px);
    }
    .centre.threaded {
      inset: calc(100cqh - var(--dock) + 5px) 2.5cqw 5px;
    }
  }
  @keyframes rise {
    from {
      opacity: 0;
    }
  }

  .thread {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 5px;
    max-width: 46cqw;
    max-height: 100%;
    font-size: clamp(12.5px, 0.55cqw + 9.5px, 17px);
  }
  @container (max-width: 879px) {
    .thread {
      max-width: 42cqw;
    }
  }
  @container (max-width: 519px) {
    .centre > .thread {
      align-self: stretch;
      max-width: none;
      height: 100%;
      margin-block: 0;
    }
  }
  .thread-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0 0.55em;
    padding: 2px 9px 0;
    border-left: 3px solid var(--lab);
    border-radius: 3px 8px 8px 3px;
    background: #100f0d;
  }
  .who {
    font-family: 'Bebas Neue', sans-serif;
    font-size: 1.25em;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #f1efe6;
  }
  .what {
    font-family: 'Special Elite', monospace;
    font-size: max(10px, 0.7em);
    color: rgba(241, 239, 230, 0.68);
  }
  .cut {
    font-family: 'Courier Prime', monospace;
    font-size: max(10px, 0.7em);
    color: rgba(241, 239, 230, 0.55);
    cursor: help;
  }
  .channel {
    font-family: 'Courier Prime', monospace;
    font-size: max(9px, 0.62em);
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: #ff7588;
  }
  /* Newest text at the bottom; when the run is taller than its space the oldest slides out under
     a fade, as in any chat. The padding keeps shadows inside the clip. */
  .texts {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    justify-content: flex-end;
    gap: 4px;
    min-height: 0;
    margin: -14px -16px -16px;
    padding: 14px 16px 16px;
    overflow: hidden;
    mask-image: linear-gradient(to bottom, transparent 2px, #000 20px);
  }
  @container (max-width: 519px) {
    /* docked: fills the strip and never slides under the name line */
    .texts {
      flex: 1;
      align-self: stretch;
      margin-top: 0;
      padding-top: 0;
      mask-image: linear-gradient(to bottom, transparent, #000 16px);
    }
  }
  .txt {
    margin: 0;
    padding: 0.4em 0.8em 0.42em;
    border: 1.5px solid #15140f;
    border-left: 4px solid var(--lab);
    border-radius: 0.5em 1.1em 1.1em 0.5em;
    background: linear-gradient(135deg, #e3dfd3, #cdc9bb);
    color: #15140f;
    line-height: 1.32;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.5);
    transform-origin: 0 100%;
    animation: pop 0.2s ease-out;
    transition: filter 0.25s ease;
  }
  /* Older texts sink into the dark (brightness, not opacity: the tail runs underneath). */
  .txt.age-1 {
    filter: brightness(0.9);
  }
  .txt.age-2 {
    filter: brightness(0.74);
  }
  .txt.age-3 {
    filter: brightness(0.56);
  }
  @keyframes pop {
    from {
      opacity: 0;
      transform: translateY(8px) scale(0.94);
    }
  }
  .thread.mafia_chat .txt {
    border-color: #b3122e;
    border-left-color: var(--lab);
    box-shadow:
      0 0 0 1px #b3122e,
      0 4px 14px rgba(0, 0, 0, 0.5);
  }
  .thread.jail_chat .txt {
    border-color: #3a5e7a;
    border-left-color: var(--lab);
    box-shadow:
      0 0 0 1px #3a5e7a,
      0 4px 14px rgba(0, 0, 0, 0.5);
  }
  .thread.whisper_secret .txt {
    border-style: dashed;
    border-color: #b58428;
    border-left-style: solid;
    border-left-color: var(--lab);
  }
  .typing {
    display: inline-flex;
    gap: 4px;
    padding: 0.5em 0.75em;
    border: 1.5px solid #15140f;
    border-radius: 1.1em;
    background: #bdb9ab;
  }
  .typing.in-head {
    display: none;
    align-self: center;
    margin-left: auto;
    padding: 4px 7px;
    border: 0;
    background: none;
  }
  .typing.in-head i {
    background: #d9d5c9;
  }
  @container (max-width: 519px) {
    .typing {
      display: none;
    }
    .typing.in-head {
      display: inline-flex;
    }
    /* one line: the persona and model give way before the name does */
    .thread-head {
      align-self: stretch;
      flex-wrap: nowrap;
    }
    .who {
      flex-shrink: 0;
    }
    .what {
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .channel {
      display: none;
    }
  }
  .typing i {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: #15140f;
    animation: blink 1.2s infinite;
  }
  .typing i:nth-child(2) {
    animation-delay: 0.2s;
  }
  .typing i:nth-child(3) {
    animation-delay: 0.4s;
  }
  @keyframes blink {
    0%,
    60%,
    100% {
      opacity: 0.25;
    }
    30% {
      opacity: 1;
    }
  }

  .card {
    max-width: 50cqw;
    padding: 2.2cqh 2.4cqw;
    border-radius: 14px;
    background: rgba(12, 11, 10, 0.82);
    box-shadow: 0 0 34px 22px rgba(12, 11, 10, 0.82);
    text-align: center;
  }
  @container (max-width: 519px) {
    .card {
      max-width: 52cqw;
      padding: 1.2cqh 2cqw;
    }
  }
  .card p {
    margin: 0.4em 0 0;
    font-size: clamp(12px, 0.6cqw + 9px, 17px);
    line-height: 1.4;
    color: rgba(241, 239, 230, 0.78);
  }
  .eyebrow {
    font-family: 'Courier Prime', monospace;
    font-size: clamp(10px, 0.4cqw + 8px, 14px);
    font-weight: 700;
    letter-spacing: 0.22em;
    text-transform: uppercase;
    color: #ecd58a;
  }
  .big {
    font-family: 'Bebas Neue', sans-serif;
    font-size: clamp(30px, 5cqw + 8px, 84px);
    line-height: 0.95;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }
  .card.verdict .big {
    color: #ecd58a;
  }
  .card.note p {
    font-size: clamp(14px, 1cqw + 9px, 24px);
    color: #f1efe6;
  }
  .stamp {
    display: inline-block;
    margin-bottom: 0.5em;
    padding: 0.1em 0.5em 0;
    transform: rotate(-4deg);
    border: 2px solid #b3122e;
    outline: 1px solid #b3122e;
    outline-offset: 2px;
    color: #e0364f;
    font-family: 'Bebas Neue', sans-serif;
    font-size: clamp(14px, 1cqw + 9px, 24px);
    letter-spacing: 0.2em;
    text-transform: uppercase;
  }
  .card.death .big {
    font-size: clamp(26px, 3.4cqw + 8px, 60px);
  }
  blockquote {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 6;
    line-clamp: 6;
    overflow: hidden;
    margin: 0.8em 0 0;
    padding: 0.6em 0.8em;
    border-radius: 3px;
    background: #d9d5c9;
    color: #15140f;
    font-family: 'Courier Prime', monospace;
    font-size: clamp(10.5px, 0.4cqw + 9px, 14px);
    line-height: 1.35;
    text-align: left;
  }

  .touch-hint {
    display: none;
    position: absolute;
    z-index: 5;
    left: 50%;
    top: 2.4cqh;
    transform: translateX(-50%);
    padding: 3px 10px;
    border-radius: 999px;
    background: rgba(12, 11, 10, 0.8);
    color: #ecd58a;
    font-size: 11px;
    white-space: nowrap;
    pointer-events: none;
  }

  @container (max-width: 519px) {
    .touch-hint {
      left: auto;
      right: 2cqw;
      top: 1.1cqh;
      transform: none;
    }
  }

  .odds {
    transition: width 0.3s ease;
  }
  .scrub {
    height: 2px;
    appearance: none;
    border-radius: 2px;
    background: #3a342c;
    accent-color: #ecd58a;
  }
  .scrub::-webkit-slider-thumb {
    appearance: none;
    width: 11px;
    height: 11px;
    border-radius: 50%;
    background: #ecd58a;
  }
  .scrub::-moz-range-thumb {
    width: 11px;
    height: 11px;
    border: 0;
    border-radius: 50%;
    background: #ecd58a;
  }

  @media (prefers-reduced-motion: reduce) {
    .mood,
    .odds {
      transition: none;
    }
    .centre,
    .txt,
    .typing i {
      animation: none;
      transition: none;
    }
  }
</style>
