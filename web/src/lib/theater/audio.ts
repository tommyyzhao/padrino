// Browser-native Hybrid Noir Audio Engine:
//   1. Procedural WebAudio SFX & subtle noir room bed (zero external files)
//   2. Real R2-cached Gemini TTS audio clip player with playback-speed support
//   3. Built-in browser SpeechSynthesis voice narration ON by default when a line has no R2 clip

export class NoirAudioEngine {
  private ctx: AudioContext | null = null;
  private currentAudio: HTMLAudioElement | null = null;
  private ambientGain: GainNode | null = null;
  private muted = false;
  private speechFallback = true;
  private playbackRate = 1.0;

  private ensureContext(): AudioContext | null {
    if (typeof window === 'undefined') return null;
    if (!this.ctx) {
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (Ctx) this.ctx = new Ctx();
    }
    if (this.ctx && this.ctx.state === 'suspended') {
      void this.ctx.resume();
    }
    return this.ctx;
  }

  setMuted(m: boolean): void {
    this.muted = m;
    if (this.currentAudio) this.currentAudio.muted = m;
    if (this.ambientGain && this.ctx) {
      this.ambientGain.gain.setTargetAtTime(m ? 0 : 0.022, this.ctx.currentTime, 0.15);
    }
    if (m && typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }

  setSpeechFallback(enabled: boolean): void {
    this.speechFallback = enabled;
    if (!enabled && typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }

  setPlaybackRate(rate: number): void {
    this.playbackRate = Math.max(0.5, Math.min(2.5, rate));
    if (this.currentAudio) {
      this.currentAudio.playbackRate = this.playbackRate;
    }
  }

  startAmbientBed(): void {
    const ctx = this.ensureContext();
    if (!ctx || this.ambientGain) return;
    const bufferSize = ctx.sampleRate * 2;
    const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    let b0 = 0,
      b1 = 0,
      b2 = 0;
    for (let i = 0; i < bufferSize; i++) {
      const white = Math.random() * 2 - 1;
      b0 = 0.997 * b0 + white * 0.029;
      b1 = 0.985 * b1 + white * 0.032;
      b2 = 0.95 * b2 + white * 0.048;
      data[i] = (b0 + b1 + b2 + white * 0.01) * 0.25;
    }
    const noise = ctx.createBufferSource();
    noise.buffer = buffer;
    noise.loop = true;

    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.value = 600;

    const gain = ctx.createGain();
    gain.gain.value = this.muted ? 0 : 0.02;

    noise.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);
    noise.start();
    this.ambientGain = gain;
  }

  playSfx(kind: 'gavel' | 'death' | 'whisper' | 'phase' | 'will' | 'vote'): void {
    if (this.muted) return;
    const ctx = this.ensureContext();
    if (!ctx) return;
    const t = ctx.currentTime;

    if (kind === 'gavel') {
      for (const offset of [0, 0.22]) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(160, t + offset);
        osc.frequency.exponentialRampToValueAtTime(52, t + offset + 0.14);
        gain.gain.setValueAtTime(0.24, t + offset);
        gain.gain.exponentialRampToValueAtTime(0.001, t + offset + 0.18);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t + offset);
        osc.stop(t + offset + 0.2);
      }
      return;
    }

    if (kind === 'death') {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(98, t);
      osc.frequency.exponentialRampToValueAtTime(34, t + 0.65);
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.setValueAtTime(320, t);
      gain.gain.setValueAtTime(0.2, t);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.7);
      osc.connect(lp);
      lp.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.72);
      return;
    }

    if (kind === 'whisper') {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(1040, t);
      osc.frequency.exponentialRampToValueAtTime(780, t + 0.16);
      gain.gain.setValueAtTime(0.05, t);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.18);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.2);
      return;
    }

    if (kind === 'vote' || kind === 'will') {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(kind === 'vote' ? 420 : 620, t);
      gain.gain.setValueAtTime(0.06, t);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.08);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.09);
      return;
    }

    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(220, t);
    gain.gain.setValueAtTime(0.09, t);
    gain.gain.exponentialRampToValueAtTime(0.001, t + 0.4);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(t);
    osc.stop(t + 0.42);
  }

  stopVoice(): void {
    if (this.currentAudio) {
      this.currentAudio.pause();
      this.currentAudio.src = '';
      this.currentAudio = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }

  // Plays either an R2 Gemini voice clip or synthesized browser voice.
  // Calls onEnded when playback finishes (or fails) so the player can advance smoothly.
  async playVoiceClip(
    audioUrl: string | undefined,
    fallbackText: string,
    seatIndex: number,
    onEnded?: () => void
  ): Promise<boolean> {
    this.stopVoice();
    if (this.muted) return false;

    if (audioUrl) {
      return new Promise((resolve) => {
        const a = new Audio(audioUrl);
        a.crossOrigin = 'anonymous';
        a.playbackRate = this.playbackRate;
        this.currentAudio = a;
        let finished = false;
        const done = (ok: boolean) => {
          if (finished) return;
          finished = true;
          if (this.currentAudio === a) this.currentAudio = null;
          onEnded?.();
          resolve(ok);
        };
        a.onended = () => done(true);
        a.onerror = () => done(false);
        void a.play().catch(() => done(false));
      });
    }

    if (
      this.speechFallback &&
      fallbackText.trim().length > 0 &&
      typeof window !== 'undefined' &&
      'speechSynthesis' in window
    ) {
      return new Promise((resolve) => {
        const utt = new SpeechSynthesisUtterance(fallbackText);
        utt.rate = Math.min(2.2, 1.05 * this.playbackRate);
        utt.pitch = 0.86 + (seatIndex % 5) * 0.07;
        let finished = false;
        const done = (ok: boolean) => {
          if (finished) return;
          finished = true;
          onEnded?.();
          resolve(ok);
        };
        utt.onend = () => done(true);
        utt.onerror = () => done(false);
        window.speechSynthesis.speak(utt);
      });
    }
    return false;
  }

  destroy(): void {
    this.stopVoice();
    if (this.ctx) {
      void this.ctx.close();
      this.ctx = null;
      this.ambientGain = null;
    }
  }
}
