<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import type { TimelinePayload } from '$lib/types';
  import {
    fetchBundle,
    labLogoUrl,
    requestTtsSynthesis,
    verifyBundleHashChain
  } from '$lib/api';
  import { NoirAudioEngine } from '$lib/theater/audio';
  import {
    computeSeatLayout,
    renderNoirFrame,
    STAGE_H,
    STAGE_W
  } from '$lib/theater/stage';

  interface Props {
    data: TimelinePayload;
    compact?: boolean;
  }

  let { data, compact = false }: Props = $props();

  let canvas: HTMLCanvasElement | undefined = $state();
  let beatIndex = $state(0);
  let playing = $state(false);
  let godMode = $state(true);
  let muted = $state(false);
  let browserVoices = $state(false);
  let speed = $state(1.0);
  let sideTab = $state<'transcript' | 'xray' | 'wills' | 'verify'>('transcript');
  let viewerSuspects = $state<Set<string>>(new Set());
  let audioLevel = $state(0);

  let verifying = $state(false);
  let verifyResult = $state<{
    valid: boolean;
    verifiedCount: number;
    failedSequence: number | null;
    reason: string | null;
  } | null>(null);
  let ttsQueuedMsg = $state<string | null>(null);

  const audio = new NoirAudioEngine();
  let logoImages: Record<string, HTMLImageElement> = {};
  let timer: ReturnType<typeof setTimeout> | null = null;
  let animFrame: number | null = null;

  const timeline = $derived(data.timeline);
  const playableIndices = $derived(
    timeline.beats
      .map((b, i) => ({ b, i }))
      .filter(({ b }) => !(b.kind === 'diary' || b.kind === 'last_will' || b.kind === 'intel'))
      .map(({ i }) => i)
  );
  const currentBeat = $derived(timeline.beats[beatIndex] ?? timeline.beats[0]);
  const audioCount = $derived(Object.keys(data.audio_urls ?? {}).length);
  const currentAudioUrl = $derived(currentBeat ? data.audio_urls?.[currentBeat.id] : undefined);

  const visibleTranscript = $derived(
    timeline.beats.slice(0, beatIndex + 1).filter((b) => {
      if (b.kind === 'diary' || b.kind === 'last_will' || b.kind === 'intel') return false;
      if (!godMode && (b.visibility === 'Mafia' || b.visibility === 'Whisper' || b.visibility === 'Jail')) {
        return false;
      }
      return true;
    })
  );

  const xrayBeats = $derived(
    timeline.beats
      .slice(0, beatIndex + 1)
      .filter((b) => b.kind === 'diary' || b.kind === 'intel' || b.kind === 'mafia_chat' || b.kind === 'whisper_secret' || b.kind === 'jail_chat')
  );

  const latestWills = $derived.by(() => {
    const map = new Map<string, string>();
    for (let i = 0; i <= beatIndex && i < timeline.beats.length; i++) {
      const b = timeline.beats[i];
      if (b.kind === 'last_will' && b.actor_seat && (godMode || b.visibility === 'Public')) {
        map.set(b.actor_seat, b.text);
      } else if (b.kind === 'death' && b.target_seat && b.meta?.last_will) {
        map.set(b.target_seat, b.meta.last_will);
      }
    }
    return [...map.entries()];
  });

  const fogScore = $derived.by(() => {
    if (godMode || viewerSuspects.size === 0) return null;
    const evilSeats = new Set(
      timeline.cast.filter((c) => c.faction !== 'Town').map((c) => c.seat_id)
    );
    let hits = 0;
    for (const s of viewerSuspects) {
      if (evilSeats.has(s)) hits += 1;
    }
    return { hits, picked: viewerSuspects.size, totalEvil: evilSeats.size };
  });

  function draw(): void {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    renderNoirFrame(ctx, timeline, beatIndex, {
      godMode,
      viewerSuspects,
      logoImages,
      audioLevel
    });
  }

  function triggerBeatAudio(idx: number): void {
    const b = timeline.beats[idx];
    if (!b) return;
    if (b.kind === 'death') audio.playSfx('death');
    else if (b.kind === 'verdict' || b.kind === 'trial_result') audio.playSfx('gavel');
    else if (b.kind === 'whisper_announce') audio.playSfx('whisper');
    else if (b.kind === 'vote' || b.kind === 'nomination') audio.playSfx('vote');
    else if (b.kind === 'phase') audio.playSfx('phase');

    const url = data.audio_urls?.[b.id];
    const spoken = b.kind === 'speech' || b.kind === 'defense' || (godMode && (b.kind === 'mafia_chat' || b.kind === 'jail_chat'));
    if (spoken && (url || browserVoices)) {
      const seatIdx = timeline.cast.findIndex((c) => c.seat_id === b.actor_seat);
      audioLevel = 0.8;
      void audio.playVoiceClip(url, b.text, Math.max(0, seatIdx), () => {
        audioLevel = 0;
      });
    } else {
      audioLevel = 0;
    }
  }

  function scheduleNext(): void {
    if (timer) clearTimeout(timer);
    if (!playing) return;
    const curPos = playableIndices.indexOf(beatIndex);
    const nextIdx =
      curPos >= 0 && curPos + 1 < playableIndices.length
        ? playableIndices[curPos + 1]
        : playableIndices.find((i) => i > beatIndex);

    if (nextIdx === undefined) {
      playing = false;
      audioLevel = 0;
      return;
    }

    const dur = Math.max(850, Math.round((timeline.beats[beatIndex]?.duration_ms || 2200) / speed));
    timer = setTimeout(() => {
      beatIndex = nextIdx;
      triggerBeatAudio(nextIdx);
      scheduleNext();
    }, dur);
  }

  function togglePlay(): void {
    playing = !playing;
    if (playing) {
      audio.startAmbientBed();
      if (beatIndex >= (playableIndices[playableIndices.length - 1] ?? 0)) {
        beatIndex = playableIndices[0] ?? 0;
      }
      triggerBeatAudio(beatIndex);
      scheduleNext();
    } else {
      if (timer) clearTimeout(timer);
      audio.stopVoice();
      audioLevel = 0;
    }
  }

  function stepBy(delta: number): void {
    playing = false;
    if (timer) clearTimeout(timer);
    audio.stopVoice();
    const curPos = playableIndices.findIndex((i) => i >= beatIndex);
    const nextPos = Math.max(0, Math.min(playableIndices.length - 1, (curPos < 0 ? 0 : curPos) + delta));
    beatIndex = playableIndices[nextPos] ?? 0;
    triggerBeatAudio(beatIndex);
  }

  function jumpToBeat(idx: number): void {
    beatIndex = idx;
    triggerBeatAudio(idx);
    if (playing) scheduleNext();
  }

  function toggleMute(): void {
    muted = !muted;
    audio.setMuted(muted);
  }

  function toggleBrowserVoices(): void {
    browserVoices = !browserVoices;
    audio.setSpeechFallback(browserVoices);
  }

  function handleCanvasClick(evt: MouseEvent): void {
    if (!canvas || godMode) return;
    const rect = canvas.getBoundingClientRect();
    const sx = ((evt.clientX - rect.left) / rect.width) * STAGE_W;
    const sy = ((evt.clientY - rect.top) / rect.height) * STAGE_H;
    const boxes = computeSeatLayout(timeline.cast);
    const hit = boxes.find((b) => sx >= b.x && sx <= b.x + b.w && sy >= b.y && sy <= b.y + b.h);
    if (hit) {
      const next = new Set(viewerSuspects);
      if (next.has(hit.seat_id)) next.delete(hit.seat_id);
      else next.add(hit.seat_id);
      viewerSuspects = next;
    }
  }

  async function runCryptoVerify(): Promise<void> {
    verifying = true;
    try {
      const bundle = await fetchBundle(timeline.game_id);
      verifyResult = await verifyBundleHashChain(bundle);
    } catch {
      verifyResult = { valid: false, verifiedCount: 0, failedSequence: null, reason: 'bundle_fetch_failed' };
    } finally {
      verifying = false;
    }
  }

  async function triggerTtsQueue(): Promise<void> {
    ttsQueuedMsg = 'Queueing voice synthesis on personal compute mesh…';
    try {
      const res = await requestTtsSynthesis(timeline.game_id);
      ttsQueuedMsg = res.ok
        ? `Queued Gemini TTS synthesis (${res.lease_id}). Mesh worker will populate R2 voices shortly.`
        : 'Unable to queue synthesis right now.';
    } catch {
      ttsQueuedMsg = 'Edge queue unreachable.';
    }
  }

  $effect(() => {
    void beatIndex;
    void godMode;
    void viewerSuspects;
    void audioLevel;
    void timeline;
    draw();
  });

  onMount(() => {
    const labs = [...new Set(timeline.cast.map((c) => c.lab.toLowerCase()))];
    for (const lab of labs) {
      const url = labLogoUrl(lab);
      if (!url) continue;
      const img = new Image();
      img.src = url;
      img.onload = () => draw();
      logoImages[lab] = img;
    }
    const tick = () => {
      if (playing && audioLevel > 0.05) {
        audioLevel = 0.45 + Math.abs(Math.sin(performance.now() * 0.012)) * 0.5;
      }
      animFrame = requestAnimationFrame(tick);
    };
    animFrame = requestAnimationFrame(tick);
    draw();
  });

  onDestroy(() => {
    if (timer) clearTimeout(timer);
    if (animFrame) cancelAnimationFrame(animFrame);
    audio.destroy();
  });
</script>

<div class="noir-stage-shell overflow-hidden shadow-2xl">
  <!-- Top Cinema Header Strip -->
  <div class="flex flex-wrap items-center justify-between gap-3 border-b border-[#2c2823] px-4 py-3 text-xs">
    <div class="flex flex-wrap items-center gap-2.5">
      <span class="rounded bg-[#8f1626] px-2 py-0.5 font-mono-tabular font-semibold uppercase tracking-wider text-white">
        {timeline.ruleset_id === 'salem15_v1' ? 'FULL SALEM 15' : 'CLASSIC 7'}
      </span>
      <span class="font-mono-tabular text-[#d7cfc2]">{timeline.game_id}</span>
      <span class="text-[#8e8577]">·</span>
      <span class="font-mono-tabular text-[#e6b24c]">Drama {data.wpa.drama_score.toFixed(2)}</span>
      {#if audioCount > 0}
        <span class="rounded border border-[#3e5e4a] bg-[#16291e] px-2 py-0.5 font-mono-tabular text-[#6ee7a8]">
          ● {audioCount} R2 Voice Clips
        </span>
      {:else}
        <span class="rounded border border-[#443d33] bg-[#1c1916] px-2 py-0.5 font-mono-tabular text-[#bdb3a3]">
          WebAudio SFX + Live Stage
        </span>
      {/if}
    </div>

    <div class="flex items-center gap-2">
      <button
        type="button"
        onclick={() => {
          godMode = !godMode;
        }}
        class="cursor-pointer rounded-md border px-2.5 py-1 font-mono-tabular text-[11px] font-semibold transition {godMode
          ? 'border-[#b3122e] bg-[#361117] text-[#ff8596]'
          : 'border-[#3f607b] bg-[#132230] text-[#9cc0dc]'}"
      >
        {godMode ? '👁 God Mode X-Ray' : '🕵 Fog-of-War Play-Along'}
      </button>
      <button
        type="button"
        onclick={toggleBrowserVoices}
        class="cursor-pointer rounded-md border border-[#3a342c] bg-[#1a1714] px-2.5 py-1 font-mono-tabular text-[11px] text-[#d7cfc2] hover:border-[#e6b24c]"
        title="Speak lines using browser voice synthesis when R2 TTS clips are absent"
      >
        {browserVoices ? '🎙 Synth Voice: ON' : '🎙 Synth Voice: OFF'}
      </button>
      <button
        type="button"
        onclick={toggleMute}
        class="cursor-pointer rounded-md border border-[#3a342c] bg-[#1a1714] px-2.5 py-1 font-mono-tabular text-[11px] text-[#d7cfc2] hover:border-[#e6b24c]"
      >
        {muted ? '🔇 Muted' : '🔊 Audio On'}
      </button>
    </div>
  </div>

  <!-- Main Grid: 16:9 Canvas Stage + Optional Dossier Drawer -->
  <div class="grid grid-cols-1 {compact ? 'lg:grid-cols-12' : 'xl:grid-cols-12'}">
    <div class="{compact ? 'lg:col-span-8' : 'xl:col-span-8'} flex flex-col bg-[#0c0b0a]">
      <div class="relative aspect-video w-full overflow-hidden">
        <canvas
          bind:this={canvas}
          width={STAGE_W}
          height={STAGE_H}
          onclick={handleCanvasClick}
          class="h-full w-full {godMode ? 'cursor-default' : 'cursor-crosshair'}"
        ></canvas>
        {#if !godMode}
          <div class="pointer-events-none absolute bottom-3 right-3 rounded bg-black/80 px-2.5 py-1 font-mono-tabular text-[11px] text-[#ecd58a]">
            Click seats to mark suspects ({viewerSuspects.size} marked)
            {#if fogScore && currentBeat?.kind === 'verdict'}
              · Score: {fogScore.hits}/{fogScore.totalEvil} Evils caught
            {/if}
          </div>
        {/if}
      </div>

      <!-- Win-Probability Eval Bar (Town / Mafia / Neutral) -->
      {#if currentBeat}
        <div class="border-t border-[#26221d] px-4 py-2.5">
          <div class="mb-1 flex items-center justify-between font-mono-tabular text-[11px]">
            <span class="text-[#8cb9de]">TOWN {(currentBeat.town_win_prob * 100).toFixed(0)}%</span>
            <span class="text-[#8e8577]">LIVE WIN-PROBABILITY EVAL BAR</span>
            <div class="flex items-center gap-3">
              {#if currentBeat.neutral_win_prob > 0.01}
                <span class="text-[#e6b24c]">NEUTRAL {(currentBeat.neutral_win_prob * 100).toFixed(0)}%</span>
              {/if}
              <span class="text-[#ff6b7f]">MAFIA {(currentBeat.mafia_win_prob * 100).toFixed(0)}%</span>
            </div>
          </div>
          <div class="flex h-2.5 w-full overflow-hidden rounded-full bg-[#1f1c18]">
            <div
              class="bg-[#3f607b] transition-all duration-300"
              style="width: {(currentBeat.town_win_prob * 100).toFixed(1)}%"
            ></div>
            <div
              class="bg-[#b58428] transition-all duration-300"
              style="width: {(currentBeat.neutral_win_prob * 100).toFixed(1)}%"
            ></div>
            <div
              class="bg-[#b3122e] transition-all duration-300"
              style="width: {(currentBeat.mafia_win_prob * 100).toFixed(1)}%"
            ></div>
          </div>

          <!-- Drama Scrubber with Clickable Turning-Point Pins -->
          <div class="mt-3 flex items-center gap-2">
            <button
              type="button"
              onclick={togglePlay}
              class="cursor-pointer rounded-md bg-[#f3ece0] px-3 py-1.5 font-mono-tabular text-xs font-bold text-[#141210] hover:bg-[#ecd58a]"
            >
              {playing ? '❚❚ Pause' : '▶ Play'}
            </button>
            <button
              type="button"
              onclick={() => stepBy(-1)}
              class="cursor-pointer rounded border border-[#3a342c] px-2 py-1 font-mono-tabular text-xs text-[#d7cfc2] hover:border-[#ecd58a]"
            >
              ◀
            </button>
            <button
              type="button"
              onclick={() => stepBy(1)}
              class="cursor-pointer rounded border border-[#3a342c] px-2 py-1 font-mono-tabular text-xs text-[#d7cfc2] hover:border-[#ecd58a]"
            >
              ▶
            </button>
            <input
              type="range"
              min={0}
              max={Math.max(0, timeline.beats.length - 1)}
              value={beatIndex}
              oninput={(e) => jumpToBeat(Number((e.currentTarget as HTMLInputElement).value))}
              class="h-1.5 flex-1 accent-[#ecd58a]"
            />
            <select
              bind:value={speed}
              class="rounded border border-[#3a342c] bg-[#161412] px-2 py-1 font-mono-tabular text-xs text-[#d7cfc2]"
            >
              <option value={0.75}>0.75x</option>
              <option value={1.0}>1.0x</option>
              <option value={1.5}>1.5x</option>
              <option value={2.25}>2.25x</option>
            </select>
            <span class="font-mono-tabular text-[11px] text-[#9b9284]">
              {beatIndex + 1}/{timeline.beats.length}
            </span>
          </div>

          <!-- Key Drama Event Jump Chips -->
          <div class="mt-2.5 flex flex-wrap gap-1.5">
            {#each timeline.beats as b, idx}
              {#if b.kind === 'death' || b.kind === 'jester' || b.kind === 'mayor_reveal' || b.kind === 'verdict'}
                <button
                  type="button"
                  onclick={() => jumpToBeat(idx)}
                  class="cursor-pointer rounded border px-2 py-0.5 font-mono-tabular text-[10px] transition {idx === beatIndex
                    ? 'border-[#ecd58a] bg-[#2f2718] text-[#ecd58a]'
                    : 'border-[#332d26] bg-[#161412] text-[#b4aa9c] hover:border-[#8f1626] hover:text-white'}"
                >
                  D{b.day} · {b.kind === 'death' ? `💀 ${b.target_seat}` : b.kind === 'verdict' ? `⚖ ${timeline.winner_faction}` : b.kind.toUpperCase()}
                </button>
              {/if}
            {/each}
          </div>
        </div>
      {/if}
    </div>

    <!-- Right Dossier Inspector Drawer -->
    <div class="{compact ? 'lg:col-span-4' : 'xl:col-span-4'} flex max-h-[600px] flex-col border-t border-[#2c2823] bg-[#12100e] lg:border-l lg:border-t-0">
      <div class="flex border-b border-[#2c2823] text-xs font-mono-tabular">
        {#each [
          ['transcript', 'Transcript'],
          ['xray', 'Diary X-Ray'],
          ['wills', 'Last Wills'],
          ['verify', 'SHA-256']
        ] as const as [id, label]}
          <button
            type="button"
            onclick={() => {
              sideTab = id;
            }}
            class="flex-1 cursor-pointer border-b-2 px-2 py-2.5 font-semibold transition {sideTab === id
              ? 'border-[#ecd58a] text-[#ecd58a]'
              : 'border-transparent text-[#8c8376] hover:text-[#f3ece0]'}"
          >
            {label}
          </button>
        {/each}
      </div>

      <div class="flex-1 space-y-2.5 overflow-y-auto p-3.5 text-xs">
        {#if sideTab === 'transcript'}
          {#each visibleTranscript.slice(-40).reverse() as b}
            <button
              type="button"
              onclick={() => jumpToBeat(timeline.beats.indexOf(b))}
              class="block w-full cursor-pointer rounded-lg border p-2.5 text-left transition {b.id === currentBeat?.id
                ? 'border-[#ecd58a] bg-[#211d16]'
                : 'border-[#25211c] bg-[#171512] hover:border-[#494238]'}"
            >
              <div class="mb-1 flex items-center justify-between font-mono-tabular text-[10px] text-[#9c9385]">
                <span>D{b.day} · {b.actor_seat ?? 'TABLE'} · {b.kind.toUpperCase()}</span>
                {#if data.audio_urls?.[b.id]}
                  <span class="text-[#6ee7a8]">🔊</span>
                {/if}
              </div>
              <p class="leading-relaxed text-[#ece5d9]">{b.text || `${b.kind} (${b.target_seat ?? ''})`}</p>
            </button>
          {/each}
        {:else if sideTab === 'xray'}
          {#if !godMode}
            <div class="rounded-lg border border-[#3f607b] bg-[#132230] p-3 text-[#9cc0dc]">
              Diary monologues, Mafia chat, and private intel are hidden in Fog-of-War mode. Switch to <strong>God Mode X-Ray</strong> above to inspect inner reasoning.
            </div>
          {:else if xrayBeats.length === 0}
            <p class="text-[#8c8376]">Advance the replay to inspect inner rationales and hidden channels.</p>
          {:else}
            {#each xrayBeats.slice(-30).reverse() as b}
              <div class="rounded-lg border border-[#2f2523] bg-[#1a1414] p-2.5">
                <div class="mb-1 font-mono-tabular text-[10px] uppercase text-[#e6b24c]">
                  D{b.day} · {b.actor_seat ?? 'SYSTEM'} · {b.kind.replace('_', ' ')}
                </div>
                <p class="italic leading-relaxed text-[#e6dfd2]">{b.text}</p>
              </div>
            {/each}
          {/if}
        {:else if sideTab === 'wills'}
          {#if latestWills.length === 0}
            <p class="text-[#8c8376]">No Last Wills recorded yet (Last Wills are active in Full Salem 15).</p>
          {:else}
            {#each latestWills as [seatId, willText]}
              <div class="rounded border border-[#6e5e3d] bg-[#efe7d4] p-3 font-mono-tabular text-[#1b1814]">
                <div class="mb-1 text-[10px] font-bold uppercase text-[#8f1626]">Last Will · {seatId}</div>
                <p class="whitespace-pre-wrap text-[11px] leading-relaxed">{willText}</p>
              </div>
            {/each}
          {/if}
        {:else}
          <div class="space-y-3">
            <div class="rounded-lg border border-[#2d2822] bg-[#181613] p-3">
              <div class="mb-1 font-mono-tabular text-[10px] uppercase text-[#9c9385]">Hash Chain Tip</div>
              <div class="break-all font-mono-tabular text-[11px] text-[#ecd58a]">{timeline.tip_hash}</div>
            </div>
            <button
              type="button"
              onclick={runCryptoVerify}
              disabled={verifying}
              class="w-full cursor-pointer rounded-md bg-[#f3ece0] px-3 py-2 font-mono-tabular text-xs font-bold text-[#141210] hover:bg-[#ecd58a] disabled:opacity-50"
            >
              {verifying ? 'Recomputing SHA-256 Chain…' : '✓ Verify Hash Chain In-Browser'}
            </button>
            {#if verifyResult}
              <div class="rounded-lg border p-3 font-mono-tabular text-[11px] {verifyResult.valid
                ? 'border-[#2c6e49] bg-[#11241a] text-[#7ee3ad]'
                : 'border-[#b3122e] bg-[#2e1015] text-[#ff8596]'}">
                {#if verifyResult.valid}
                  ✓ VERIFIED: {verifyResult.verifiedCount}/{verifyResult.verifiedCount} events match canonical SHA-256 genesis-to-tip chain.
                {:else}
                  ✕ FAILED ({verifyResult.reason}) at sequence {verifyResult.failedSequence ?? 'tip'}.
                {/if}
              </div>
            {/if}
            <div class="flex gap-2">
              <a
                href="/api/v1/games/{encodeURIComponent(timeline.game_id)}/bundle"
                target="_blank"
                class="flex-1 rounded border border-[#3a342c] px-3 py-2 text-center font-mono-tabular text-[11px] text-[#d7cfc2] hover:border-[#ecd58a]"
              >
                Download JSON Log
              </a>
              <button
                type="button"
                onclick={triggerTtsQueue}
                class="flex-1 cursor-pointer rounded border border-[#3a342c] px-3 py-2 font-mono-tabular text-[11px] text-[#d7cfc2] hover:border-[#ecd58a]"
              >
                Queue Gemini TTS
              </button>
            </div>
            {#if ttsQueuedMsg}
              <p class="font-mono-tabular text-[11px] text-[#e6b24c]">{ttsQueuedMsg}</p>
            {/if}
          </div>
        {/if}
      </div>
    </div>
  </div>
</div>
