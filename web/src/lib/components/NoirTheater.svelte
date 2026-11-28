<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import type { TimelinePayload } from '$lib/types';
  import {
    fetchBundle,
    labLogoUrl,
    verifyBundleHashChain
  } from '$lib/api';
  import { formatFaction, formatRole, formatTimelineTitle } from '$lib/format';
  import { NoirAudioEngine } from '$lib/theater/audio';
  import {
    computeSeatLayout,
    formatBeatCaption,
    renderNoirFrame,
    STAGE_H,
    STAGE_W
  } from '$lib/theater/stage';

  interface Props {
    data: TimelinePayload;
  }

  let { data }: Props = $props();

  let canvas: HTMLCanvasElement | undefined = $state();
  let beatIndex = $state(0);
  let playing = $state(false);
  let hasStarted = $state(false);

  // Sensible cinematic defaults: Roles visible (God Mode), Voices ON, Audio ON
  let godMode = $state(true);
  let muted = $state(false);
  let synthVoices = $state(true);
  let speed = $state(1.0);

  // Minimalist by default: Settings popover & Details drawer closed until opened
  let settingsOpen = $state(false);
  let drawerOpen = $state(false);
  let sideTab = $state<'transcript' | 'thoughts' | 'details'>('transcript');

  let viewerSuspects = $state<Set<string>>(new Set());
  let audioLevel = $state(0);
  let verifying = $state(false);
  let verifyResult = $state<{
    valid: boolean;
    verifiedCount: number;
    failedSequence: number | null;
    reason: string | null;
  } | null>(null);

  const audio = new NoirAudioEngine();
  let logoImages: Record<string, HTMLImageElement> = {};
  let timer: ReturnType<typeof setTimeout> | null = null;
  let animFrame: number | null = null;
  let playToken = 0;

  const timeline = $derived(data.timeline);
  const castBy = $derived(Object.fromEntries(timeline.cast.map((c) => [c.seat_id, c])));

  const playableIndices = $derived(
    timeline.beats
      .map((b, i) => ({ b, i }))
      .filter(({ b }) => !(b.kind === 'diary' || b.kind === 'last_will' || b.kind === 'intel'))
      .map(({ i }) => i)
  );

  // Start on the first actual dialogue/action beat rather than raw Night0 phase change
  const firstMeaningfulIndex = $derived.by(() => {
    const spoken = timeline.beats.findIndex(
      (b) => b.kind === 'speech' || b.kind === 'mafia_chat' || b.kind === 'defense'
    );
    return spoken >= 0 ? spoken : (playableIndices[0] ?? 0);
  });

  // Reset cleanly whenever the user switches to a different match
  let lastGameId = '';
  $effect(() => {
    const gid = timeline.game_id;
    if (gid !== lastGameId) {
      lastGameId = gid;
      stopPlayback();
      hasStarted = false;
      beatIndex = firstMeaningfulIndex;
      viewerSuspects = new Set();
      verifyResult = null;
      loadLogos();
    }
  });

  const currentBeat = $derived(timeline.beats[beatIndex] ?? timeline.beats[0]);
  const audioCount = $derived(Object.keys(data.audio_urls ?? {}).length);
  const currentPos = $derived(Math.max(0, playableIndices.findIndex((i) => i >= beatIndex)));

  const keyMoments = $derived.by(() => {
    const out: Array<{ idx: number; pct: number; label: string; kind: string }> = [];
    const total = Math.max(1, timeline.beats.length - 1);
    for (let idx = 0; idx < timeline.beats.length; idx++) {
      const b = timeline.beats[idx];
      if (b.kind === 'death') {
        const name = b.target_seat ? (castBy[b.target_seat]?.display_name ?? b.target_seat) : 'Player';
        out.push({ idx, pct: (idx / total) * 100, label: `Day ${b.day} · ${name} eliminated`, kind: 'death' });
      } else if (b.kind === 'mayor_reveal') {
        const name = b.actor_seat ? (castBy[b.actor_seat]?.display_name ?? 'Mayor') : 'Mayor';
        out.push({ idx, pct: (idx / total) * 100, label: `Day ${b.day} · ${name} reveals as Mayor`, kind: 'reveal' });
      } else if (b.kind === 'verdict') {
        out.push({
          idx,
          pct: (idx / total) * 100,
          label: `Final Verdict · ${formatFaction(timeline.winner_faction)} wins`,
          kind: 'verdict'
        });
      }
    }
    return out;
  });

  const visibleTranscript = $derived(
    timeline.beats.slice(0, beatIndex + 1).filter((b) => {
      if (b.kind === 'diary' || b.kind === 'last_will' || b.kind === 'intel' || b.kind === 'phase') return false;
      if (!godMode && (b.visibility === 'Mafia' || b.visibility === 'Whisper' || b.visibility === 'Jail')) {
        return false;
      }
      return true;
    })
  );

  const hiddenThoughts = $derived(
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

  function loadLogos(): void {
    const labs = [...new Set(timeline.cast.map((c) => c.lab.toLowerCase()))];
    for (const lab of labs) {
      if (logoImages[lab]) continue;
      const url = labLogoUrl(lab);
      if (!url) continue;
      const img = new Image();
      img.src = url;
      img.onload = () => draw();
      logoImages[lab] = img;
    }
  }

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

  function stopPlayback(): void {
    playToken += 1;
    playing = false;
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    audio.stopVoice();
    audioLevel = 0;
  }

  function nextPlayableAfter(idx: number): number | undefined {
    const pos = playableIndices.indexOf(idx);
    if (pos >= 0 && pos + 1 < playableIndices.length) return playableIndices[pos + 1];
    return playableIndices.find((i) => i > idx);
  }

  async function playBeatAndAdvance(idx: number, token: number): Promise<void> {
    if (token !== playToken || !playing) return;
    const b = timeline.beats[idx];
    if (!b) {
      stopPlayback();
      return;
    }

    if (b.kind === 'death') audio.playSfx('death');
    else if (b.kind === 'verdict' || b.kind === 'trial_result') audio.playSfx('gavel');
    else if (b.kind === 'whisper_announce') audio.playSfx('whisper');
    else if (b.kind === 'vote' || b.kind === 'nomination') audio.playSfx('vote');
    else if (b.kind === 'phase') audio.playSfx('phase');

    const url = data.audio_urls?.[b.id];
    const spoken =
      b.kind === 'speech' ||
      b.kind === 'defense' ||
      (godMode && (b.kind === 'mafia_chat' || b.kind === 'jail_chat'));

    let waitedForVoice = false;
    if (spoken && !muted && (url || synthVoices)) {
      const seatIdx = timeline.cast.findIndex((c) => c.seat_id === b.actor_seat);
      audioLevel = 0.78;
      // Wait for real audio or synth voice with a generous safety cap so playback never stalls
      const capMs = Math.max(4500, Math.min(22000, Math.round((b.text.length * 75) / speed)));
      waitedForVoice = await Promise.race([
        audio.playVoiceClip(url, b.text, Math.max(0, seatIdx), () => {
          audioLevel = 0;
        }),
        new Promise<boolean>((resolve) => {
          timer = setTimeout(() => resolve(false), capMs);
        })
      ]);
      audioLevel = 0;
    }

    if (token !== playToken || !playing) return;

    const nextIdx = nextPlayableAfter(idx);
    if (nextIdx === undefined) {
      stopPlayback();
      return;
    }

    const pauseMs = waitedForVoice
      ? Math.max(300, Math.round(450 / speed))
      : Math.max(850, Math.round((b.duration_ms || 2400) / speed));

    timer = setTimeout(() => {
      if (token !== playToken || !playing) return;
      beatIndex = nextIdx;
      void playBeatAndAdvance(nextIdx, token);
    }, pauseMs);
  }

  function togglePlay(): void {
    settingsOpen = false;
    if (playing) {
      stopPlayback();
      return;
    }
    hasStarted = true;
    playing = true;
    playToken += 1;
    const token = playToken;
    audio.setMuted(muted);
    audio.setSpeechFallback(synthVoices);
    audio.setPlaybackRate(speed);
    audio.startAmbientBed();
    if (beatIndex >= (playableIndices[playableIndices.length - 1] ?? 0)) {
      beatIndex = firstMeaningfulIndex;
    }
    void playBeatAndAdvance(beatIndex, token);
  }

  function stepBy(delta: number): void {
    stopPlayback();
    hasStarted = true;
    const curPos = playableIndices.findIndex((i) => i >= beatIndex);
    const nextPos = Math.max(0, Math.min(playableIndices.length - 1, (curPos < 0 ? 0 : curPos) + delta));
    beatIndex = playableIndices[nextPos] ?? 0;
  }

  function jumpToBeat(idx: number): void {
    const wasPlaying = playing;
    stopPlayback();
    hasStarted = true;
    beatIndex = Math.max(0, Math.min(timeline.beats.length - 1, idx));
    if (wasPlaying) {
      togglePlay();
    }
  }

  function toggleMute(): void {
    muted = !muted;
    audio.setMuted(muted);
  }

  function setSpeed(next: number): void {
    speed = next;
    audio.setPlaybackRate(next);
  }

  function handleStageClick(evt: MouseEvent): void {
    if (settingsOpen) {
      settingsOpen = false;
      return;
    }
    // In Spoiler-Free mode, clicking directly on a seat toggles suspect mark
    if (!godMode && hasStarted && canvas) {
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
        return;
      }
    }
    togglePlay();
  }

  async function runCryptoVerify(): Promise<void> {
    verifying = true;
    try {
      const bundle = await fetchBundle(timeline.game_id);
      verifyResult = await verifyBundleHashChain(bundle);
    } catch {
      verifyResult = { valid: false, verifiedCount: 0, failedSequence: null, reason: 'fetch_failed' };
    } finally {
      verifying = false;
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
    audio.setSpeechFallback(synthVoices);
    audio.setPlaybackRate(speed);
    loadLogos();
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
    stopPlayback();
    if (animFrame) cancelAnimationFrame(animFrame);
    audio.destroy();
  });
</script>

<div class="noir-stage-shell relative overflow-hidden shadow-xl">
  <!-- Full-Width Cinema Viewport (expands to 8/4 split only when user opens Details drawer on desktop) -->
  <div class="grid grid-cols-1 {drawerOpen ? 'lg:grid-cols-12' : ''}">
    <div class="{drawerOpen ? 'lg:col-span-8' : ''} flex flex-col bg-[#0c0b0a]">
      <!-- 16:9 Stage Canvas with YouTube-style Center Play Overlay -->
      <div class="group relative aspect-video w-full overflow-hidden bg-[#0c0b0a]">
        <canvas
          bind:this={canvas}
          width={STAGE_W}
          height={STAGE_H}
          onclick={handleStageClick}
          class="h-full w-full cursor-pointer select-none"
        ></canvas>

        <!-- Clean Centered Play Overlay before first play (or subtle play button when paused) -->
        {#if !playing}
          <button
            type="button"
            onclick={togglePlay}
            aria-label="Play match replay"
            class="absolute inset-0 flex cursor-pointer flex-col items-center justify-center bg-black/{hasStarted
              ? '25'
              : '45'} transition hover:bg-black/35"
          >
            <span
              class="flex h-16 w-16 items-center justify-center rounded-full bg-[#f3ece0] text-[#141210] shadow-2xl transition group-hover:scale-105 sm:h-20 sm:w-20"
            >
              <svg class="ml-1 h-7 w-7 sm:h-8 sm:w-8" viewBox="0 0 24 24" fill="currentColor">
                <polygon points="6 4 20 12 6 20 6 4" />
              </svg>
            </span>
            {#if !hasStarted}
              <div class="mt-4 rounded-full bg-black/70 px-4 py-1.5 text-center backdrop-blur-sm">
                <span class="text-sm font-semibold text-[#f3ece0]">{formatTimelineTitle(timeline)}</span>
                <span class="mx-2 text-[#8e8577]">·</span>
                <span class="text-xs text-[#ecd58a]">
                  {audioCount > 0 ? 'Voiced Replay' : 'Synth Voices Ready'}
                </span>
              </div>
            {/if}
          </button>
        {/if}

        <!-- Spoiler-Free Hint Pill (only when God Mode is off) -->
        {#if !godMode && hasStarted}
          <div class="pointer-events-none absolute right-3 top-3 rounded-full bg-black/75 px-3 py-1 text-[11px] text-[#ecd58a] backdrop-blur-sm">
            Tap any player to mark suspect ({viewerSuspects.size})
          </div>
        {/if}
      </div>

      <!-- Slim Win-Probability Ribbon -->
      {#if currentBeat}
        <div class="border-t border-[#24201b] bg-[#12100e] px-3 pt-2.5 sm:px-4">
          <div class="mb-1 flex items-center justify-between text-[11px] font-medium text-[#a3998b]">
            <span class="text-[#8cb9de]">Town {Math.round(currentBeat.town_win_prob * 100)}%</span>
            <span class="hidden text-[10px] uppercase tracking-wider text-[#7d7468] sm:inline">Win Odds</span>
            <div class="flex items-center gap-2.5">
              {#if currentBeat.neutral_win_prob > 0.01}
                <span class="text-[#e6b24c]">Neutral {Math.round(currentBeat.neutral_win_prob * 100)}%</span>
              {/if}
              <span class="text-[#ff7588]">Mafia {Math.round(currentBeat.mafia_win_prob * 100)}%</span>
            </div>
          </div>
          <div class="flex h-1.5 w-full overflow-hidden rounded-full bg-[#24201b]">
            <div
              class="bg-[#4b7da5] transition-all duration-300"
              style="width: {(currentBeat.town_win_prob * 100).toFixed(1)}%"
            ></div>
            <div
              class="bg-[#c9922c] transition-all duration-300"
              style="width: {(currentBeat.neutral_win_prob * 100).toFixed(1)}%"
            ></div>
            <div
              class="bg-[#c4233d] transition-all duration-300"
              style="width: {(currentBeat.mafia_win_prob * 100).toFixed(1)}%"
            ></div>
          </div>
        </div>
      {/if}

      <!-- Minimal Video Player Controls -->
      <div class="relative bg-[#12100e] px-3 pb-3 pt-2.5 sm:px-4">
        <!-- Scrubber with Subtle Chapter Ticks -->
        <div class="relative mb-2.5 flex items-center">
          <input
            type="range"
            aria-label="Replay timeline"
            min={0}
            max={Math.max(0, timeline.beats.length - 1)}
            value={beatIndex}
            oninput={(e) => jumpToBeat(Number((e.currentTarget as HTMLInputElement).value))}
            class="h-1.5 w-full cursor-pointer accent-[#ecd58a]"
          />
          <div class="pointer-events-none absolute inset-x-1 top-1/2 -translate-y-1/2">
            {#each keyMoments as m}
              <span
                title={m.label}
                class="absolute top-1/2 h-2.5 w-1 -translate-y-1/2 rounded-full {m.kind === 'death'
                  ? 'bg-[#e04258]/80'
                  : m.kind === 'verdict'
                    ? 'bg-[#ecd58a]'
                    : 'bg-[#7cb0db]/80'}"
                style="left: {m.pct.toFixed(1)}%"
              ></span>
            {/each}
          </div>
        </div>

        <!-- Single Clean Control Row -->
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 sm:gap-2">
            <button
              type="button"
              onclick={togglePlay}
              class="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg bg-[#f3ece0] px-3.5 text-xs font-bold text-[#141210] transition hover:bg-[#ecd58a]"
            >
              {#if playing}
                <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="currentColor">
                  <rect x="6" y="4" width="4" height="16" />
                  <rect x="14" y="4" width="4" height="16" />
                </svg>
                <span>Pause</span>
              {:else}
                <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="currentColor">
                  <polygon points="6 4 20 12 6 20 6 4" />
                </svg>
                <span>Play</span>
              {/if}
            </button>

            <button
              type="button"
              onclick={() => stepBy(-1)}
              aria-label="Previous moment"
              class="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border border-[#2f2a24] text-[#d7cfc2] transition hover:border-[#ecd58a] hover:text-white"
            >
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <polyline points="15 18 9 12 15 6" />
              </svg>
            </button>
            <button
              type="button"
              onclick={() => stepBy(1)}
              aria-label="Next moment"
              class="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border border-[#2f2a24] text-[#d7cfc2] transition hover:border-[#ecd58a] hover:text-white"
            >
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <polyline points="9 18 15 12 9 6" />
              </svg>
            </button>

            <button
              type="button"
              onclick={toggleMute}
              aria-label={muted ? 'Unmute audio' : 'Mute audio'}
              class="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border border-[#2f2a24] text-[#d7cfc2] transition hover:border-[#ecd58a] hover:text-white"
            >
              {#if muted}
                <svg class="h-4 w-4 text-[#ff7588]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <line x1="23" y1="9" x2="17" y2="15" />
                  <line x1="17" y1="9" x2="23" y2="15" />
                </svg>
              {:else}
                <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                </svg>
              {/if}
            </button>

            <span class="ml-1 hidden font-mono-tabular text-xs text-[#9c9385] sm:inline">
              {currentPos + 1} / {playableIndices.length}
            </span>
          </div>

          <div class="flex items-center gap-1.5 sm:gap-2">
            <!-- Transcript & Details Drawer Toggle -->
            <button
              type="button"
              onclick={() => {
                drawerOpen = !drawerOpen;
                settingsOpen = false;
              }}
              class="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition {drawerOpen
                ? 'border-[#ecd58a] bg-[#241f16] text-[#ecd58a]'
                : 'border-[#2f2a24] text-[#d7cfc2] hover:border-[#ecd58a] hover:text-white'}"
            >
              <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <line x1="4" y1="6" x2="20" y2="6" />
                <line x1="4" y1="12" x2="20" y2="12" />
                <line x1="4" y1="18" x2="14" y2="18" />
              </svg>
              <span>Transcript</span>
            </button>

            <!-- Settings Gear Popover -->
            <button
              type="button"
              onclick={() => {
                settingsOpen = !settingsOpen;
              }}
              aria-label="Playback settings"
              class="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border transition {settingsOpen
                ? 'border-[#ecd58a] bg-[#241f16] text-[#ecd58a]'
                : 'border-[#2f2a24] text-[#d7cfc2] hover:border-[#ecd58a] hover:text-white'}"
            >
              <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </button>
          </div>
        </div>

        <!-- Floating Settings Menu -->
        {#if settingsOpen}
          <div class="absolute bottom-14 right-3 z-30 w-72 rounded-xl border border-[#352f28] bg-[#181512] p-4 text-xs shadow-2xl sm:right-4">
            <div class="mb-3 flex items-center justify-between">
              <span class="font-semibold text-[#f3ece0]">Playback Settings</span>
              <button
                type="button"
                onclick={() => (settingsOpen = false)}
                class="cursor-pointer text-[#8e8577] hover:text-white"
              >
                ✕
              </button>
            </div>

            <div class="space-y-3">
              <label class="flex cursor-pointer items-center justify-between gap-3">
                <div>
                  <div class="font-medium text-[#f3ece0]">Show All Roles (God Mode)</div>
                  <div class="text-[11px] text-[#9c9385]">Turn off to play along spoiler-free</div>
                </div>
                <input
                  type="checkbox"
                  checked={godMode}
                  onchange={() => (godMode = !godMode)}
                  class="h-4 w-4 accent-[#ecd58a]"
                />
              </label>

              <label class="flex cursor-pointer items-center justify-between gap-3">
                <div>
                  <div class="font-medium text-[#f3ece0]">Spoken Voices</div>
                  <div class="text-[11px] text-[#9c9385]">
                    {audioCount > 0 ? `${audioCount} studio clips + synth voice` : 'Synthesized player voices'}
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={synthVoices}
                  onchange={() => {
                    synthVoices = !synthVoices;
                    audio.setSpeechFallback(synthVoices);
                  }}
                  class="h-4 w-4 accent-[#ecd58a]"
                />
              </label>

              <div class="border-t border-[#2c2721] pt-3">
                <div class="mb-1.5 text-[11px] text-[#9c9385]">Playback Speed</div>
                <div class="grid grid-cols-4 gap-1.5 font-mono-tabular">
                  {#each [0.75, 1.0, 1.5, 2.0] as s}
                    <button
                      type="button"
                      onclick={() => setSpeed(s)}
                      class="cursor-pointer rounded-md border py-1 text-center transition {speed === s
                        ? 'border-[#ecd58a] bg-[#2a2316] font-semibold text-[#ecd58a]'
                        : 'border-[#2f2a24] text-[#bfb6a8] hover:border-[#6e6456]'}"
                    >
                      {s}x
                    </button>
                  {/each}
                </div>
              </div>

              {#if keyMoments.length > 0}
                <div class="border-t border-[#2c2721] pt-3">
                  <div class="mb-1.5 text-[11px] text-[#9c9385]">Jump to Key Moment</div>
                  <div class="max-h-36 space-y-1 overflow-y-auto">
                    {#each keyMoments as m}
                      <button
                        type="button"
                        onclick={() => {
                          jumpToBeat(m.idx);
                          settingsOpen = false;
                        }}
                        class="block w-full cursor-pointer rounded-md px-2 py-1.5 text-left text-[11px] text-[#dfd7c9] hover:bg-[#25211c]"
                      >
                        {m.label}
                      </button>
                    {/each}
                  </div>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- Expandable Transcript & Details Drawer (closed by default for clean video focus) -->
    {#if drawerOpen}
      <aside class="flex max-h-[540px] flex-col border-t border-[#26221d] bg-[#141210] lg:col-span-4 lg:border-l lg:border-t-0">
        <div class="flex items-center border-b border-[#26221d] text-xs">
          {#each [
            ['transcript', 'Transcript'],
            ['thoughts', 'Thoughts'],
            ['details', 'Wills & Proof']
          ] as const as [id, label]}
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
            {#if visibleTranscript.length === 0}
              <p class="py-6 text-center text-[#8c8376]">Hit Play to follow the conversation.</p>
            {:else}
              {#each visibleTranscript.slice(-40).reverse() as b}
                {@const cap = formatBeatCaption(b, timeline, castBy, godMode)}
                <button
                  type="button"
                  onclick={() => jumpToBeat(timeline.beats.indexOf(b))}
                  class="block w-full cursor-pointer rounded-lg border p-2.5 text-left transition {b.id === currentBeat?.id
                    ? 'border-[#ecd58a] bg-[#221e17]'
                    : 'border-[#25211c] bg-[#191613] hover:border-[#494238]'}"
                >
                  <div class="mb-1 flex items-center justify-between text-[11px] text-[#9c9385]">
                    <span class="font-medium text-[#d7cfc2]">Day {b.day} · {cap.headline}</span>
                    {#if data.audio_urls?.[b.id]}
                      <span class="text-[#6ee7a8]" title="Studio voice clip">♪</span>
                    {/if}
                  </div>
                  <p class="leading-relaxed text-[#ece5d9]">{cap.body}</p>
                </button>
              {/each}
            {/if}
          {:else if sideTab === 'thoughts'}
            {#if !godMode}
              <div class="rounded-lg border border-[#3a556e] bg-[#132230] p-3 text-[#a9c8e3]">
                Private thoughts and backroom chats are hidden in Spoiler-Free mode. Enable <strong>Show All Roles</strong> in Settings to read them.
              </div>
            {:else if hiddenThoughts.length === 0}
              <p class="py-6 text-center text-[#8c8376]">Advance the replay to see players’ private reasoning.</p>
            {:else}
              {#each hiddenThoughts.slice(-30).reverse() as b}
                {@const actor = b.actor_seat ? castBy[b.actor_seat] : null}
                <div class="rounded-lg border border-[#2d2522] bg-[#1b1514] p-2.5">
                  <div class="mb-1 text-[11px] font-medium text-[#e6b24c]">
                    Day {b.day} · {actor ? `${actor.display_name} (${formatRole(actor.role)})` : 'Private'}
                  </div>
                  <p class="italic leading-relaxed text-[#e6dfd2]">{b.text}</p>
                </div>
              {/each}
            {/if}
          {:else}
            <div class="space-y-3">
              {#if latestWills.length > 0}
                <div class="space-y-2">
                  <div class="text-[11px] font-semibold uppercase tracking-wider text-[#9c9385]">Last Wills</div>
                  {#each latestWills as [seatId, willText]}
                    {@const cm = castBy[seatId]}
                    <div class="rounded-lg border border-[#6e5e3d] bg-[#efe7d4] p-3 text-[#1b1814]">
                      <div class="mb-1 text-[11px] font-bold text-[#8f1626]">
                        {cm ? `${cm.display_name} (${formatRole(cm.role)})` : seatId}
                      </div>
                      <p class="whitespace-pre-wrap font-mono-tabular text-[11px] leading-relaxed">{willText}</p>
                    </div>
                  {/each}
                </div>
              {/if}

              <div class="space-y-2 rounded-lg border border-[#2c2721] bg-[#191613] p-3">
                <div class="text-[11px] font-semibold uppercase tracking-wider text-[#9c9385]">
                  Cryptographic Match Proof
                </div>
                <p class="text-[11px] leading-relaxed text-[#a89f91]">
                  Every turn is SHA-256 hash-chained from start to finish so transcripts cannot be altered after the fact.
                </p>
                <div class="break-all font-mono-tabular text-[10px] text-[#ecd58a]">{timeline.tip_hash}</div>
                <button
                  type="button"
                  onclick={runCryptoVerify}
                  disabled={verifying}
                  class="w-full cursor-pointer rounded-lg bg-[#f3ece0] px-3 py-2 text-xs font-bold text-[#141210] transition hover:bg-[#ecd58a] disabled:opacity-50"
                >
                  {verifying ? 'Verifying…' : 'Verify Match Integrity'}
                </button>
                {#if verifyResult}
                  <div
                    class="rounded-lg border p-2.5 text-[11px] {verifyResult.valid
                      ? 'border-[#2c6e49] bg-[#11241a] text-[#7ee3ad]'
                      : 'border-[#b3122e] bg-[#2e1015] text-[#ff8596]'}"
                  >
                    {#if verifyResult.valid}
                      ✓ Verified all {verifyResult.verifiedCount} events match the cryptographic chain.
                    {:else}
                      ✕ Verification failed ({verifyResult.reason}).
                    {/if}
                  </div>
                {/if}
                <a
                  href="/api/v1/games/{encodeURIComponent(timeline.game_id)}/bundle"
                  target="_blank"
                  class="block w-full rounded-lg border border-[#3a342c] px-3 py-2 text-center text-[11px] text-[#d7cfc2] hover:border-[#ecd58a]"
                >
                  Download Raw JSON Log
                </a>
              </div>
            </div>
          {/if}
        </div>
      </aside>
    {/if}
  </div>
</div>
