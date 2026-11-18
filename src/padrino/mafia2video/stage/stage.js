// stage.js: compositor. window.renderAt(t) draws the exact frame for time t, purely from t + timeline.
(function () {
  const D = window.__STAGE_DATA__;
  const TL = D.timeline;
  S.FPS = TL.fps;
  S.TL = TL;
  S.castBy = {};
  TL.cast.forEach((c) => { S.castBy[c.seat] = c; });
  S.seats = TL.cast.map((c) => c.seat);

  const cv = document.getElementById('stage');
  const ctx = cv.getContext('2d');
  const scene = S.mk(S.W, S.H), sx = scene.getContext('2d');
  const prev = S.mk(S.W, S.H), px = prev.getContext('2d');
  const { W, H, clamp, smooth, easeInOut, prog } = S;

  S.scenes = S.scenes || {};

  const beatAt = (t) => {
    const bs = TL.beats;
    for (let i = bs.length - 1; i >= 0; i--) if (t >= bs[i].t0) return i;
    return 0;
  };
  S.clipsOf = (B) => TL.clips.filter((c) => c.beat_id === B.beat.id);

  // loudness of the seat clip speaking at t
  const voiceAt = (t, clips) => {
    for (const c of clips) {
      if (t >= c.t0 && t < c.t1) {
        const i = Math.min(c.envelope.length - 1, Math.floor((t - c.t0) * TL.fps));
        const lv = c.envelope.length ? c.envelope[Math.max(0, i)] : 0.5;
        return { clip: c, level: lv, speaker: c.speaker, narr: c.speaker === 'narrator' };
      }
    }
    return null;
  };

  const env = (i, t) => {
    const B = TL.beats[i];
    const clips = S.clipsOf(B);
    return { B, i, t, lt: t - B.t0, dur: B.t1 - B.t0, clips, voice: voiceAt(t, clips), cast: TL.cast, state: B.state };
  };

  // Camera: slow Ken-Burns drift + push-in toward a focus point; applied around the beat scene.
  S.camera = (c, E, o = {}) => {
    const k = E.lt / Math.max(1, E.dur);
    const seed = S.strHash(E.B.beat.id);
    const zoom = (o.zoom0 ?? 1.0) + ((o.zoom1 ?? 1.05) - (o.zoom0 ?? 1.0)) * easeInOut(k) + (o.pulse || 0);
    const fx = o.fx ?? W / 2, fy = o.fy ?? H / 2;
    const dx = S.n1(E.t * 0.07, seed) * 9 + (o.dx || 0), dy = S.n1(E.t * 0.06, seed + 1) * 6 + (o.dy || 0);
    c.translate(W / 2 + dx, H / 2 + dy); c.scale(zoom, zoom); c.translate(-fx, -fy);
  };

  const titleIdx = TL.beats.findIndex((b) => b.beat.kind === 'title');
  const isCold = (i) => titleIdx > 0 && i < titleIdx;
  S.isColdBeat = isCold;
  // flash-forward overlay: scanline flicker, hard grain, and a stamped phase label
  const coldOpen = (c, E) => {
    const fi = Math.round(E.t * TL.fps), a = smooth(prog(E.lt, 0.2, 0.7)) * smooth(prog(E.dur - E.lt, 0, 0.4));
    c.save();
    c.globalCompositeOperation = 'overlay'; c.globalAlpha = 0.5; S.FX.grain(c, fi + 3, 0.9); c.restore();
    c.save(); c.fillStyle = 'rgba(0,0,0,0.12)';
    for (let y = (fi % 4); y < H; y += 4) c.fillRect(0, y, W, 1);
    if (S.h1(fi * 11 + 3) < 0.05) { const y = S.h1(fi * 5) * H; c.fillStyle = 'rgba(255,255,255,0.12)'; c.fillRect(0, y, W, 3 + S.h1(fi) * 8); }
    c.restore();
    const label = (E.state.phase_label || '').toUpperCase();
    // parked bottom-left of the table area, clear of every seat tag (public lines put the table top-right)
    S.drawStamp(c, label, 330, 640, 56, '#d8d6cc', 0.05, a * 0.9, 'FLASH-FORWARD');
  };

  const drawBeat = (c, i, t) => {
    const E = env(i, t);
    c.save();
    c.fillStyle = '#000'; c.fillRect(0, 0, W, H);
    S.sceneDim = 0;
    const fn = S.scenes[E.B.beat.kind];
    if (fn) fn(c, E);
    if (isCold(i)) coldOpen(c, E);
    if (S.chipOn(E)) S.drawPhaseChip(c, E, smooth(prog(E.lt, 0.1, 0.6)));
    if (S.legendOn(E)) S.drawLegend(c, smooth(prog(E.lt, 0.2, 0.8)), S.legendPos(E), S.legendPos(E) == null ? 18 : 22);
    c.restore();
    // narrator subtitles under non-line beats
    if (E.voice && E.voice.narr && S.narrCaption) S.narrCaption(c, E);
  };

  // Transition between beat i-1 -> i inside the first TR seconds of beat i.
  const TR = { dissolve: 0.5, iris: 0.6, whip: 0.3, dip: 0.6 };
  const WHIP_BLUR = 8; // peak px; text stays half-legible through the whole whip
  const transKind = (a, b) => {
    const ka = a.beat.kind, kb = b.beat.kind;
    if (kb === 'phase') return 'iris';
    if (ka === 'phase') return 'dissolve'; // never let an iris disc cover a legible chapter label
    if (kb === 'verdict' || kb === 'outro' || kb === 'title') return 'dip';
    if (ka === 'narration' && kb === 'narration') return 'whip';
    if (kb === 'reveal') return 'dissolve';
    if (ka === 'line' && kb === 'line') return a.beat.seat === b.beat.seat ? 'dissolve' : 'whip';
    return 'dissolve';
  };

  const compose = (t) => {
    const i = beatAt(t);
    const B = TL.beats[i];
    drawBeat(sx, i, t);
    let out = scene;
    let flashAdd = 0;
    if (S.audit) S.audit.trans = null;
    if (i > 0) {
      const kind = transKind(TL.beats[i - 1], B);
      const tr = TR[kind], k = (t - B.t0) / tr;
      if (k < 1) {
        const keep = S.audit; S.audit = null; // the outgoing beat is a fading ghost: audit only the incoming one
        drawBeat(px, i - 1, t);
        S.audit = keep;
        const e = easeInOut(k);
        // "unreadable" = the viewer cannot read text through the effect: whip blur >= 6px, dip >= 60% black,
        // dissolve with both layers >= 30% visible
        if (S.audit) {
          const blur = kind === 'whip' ? Math.sin(Math.PI * k) * WHIP_BLUR : 0, black = kind === 'dip' ? 1 - Math.abs(1 - 2 * k) : 0;
          S.audit.trans = { kind, k, unreadable: blur >= 6 || black >= 0.6 || (kind === 'dissolve' && Math.min(e, 1 - e) >= 0.3) };
        }
        ctx.save();
        if (kind === 'dissolve') {
          ctx.drawImage(prev, 0, 0); ctx.globalAlpha = e; ctx.drawImage(scene, 0, 0);
        } else if (kind === 'dip') {
          if (k < 0.5) { ctx.drawImage(prev, 0, 0); ctx.fillStyle = `rgba(0,0,0,${k * 2})`; ctx.fillRect(0, 0, W, H); }
          else { ctx.drawImage(scene, 0, 0); ctx.fillStyle = `rgba(0,0,0,${1 - (k - 0.5) * 2})`; ctx.fillRect(0, 0, W, H); }
        } else if (kind === 'iris') {
          ctx.drawImage(prev, 0, 0);
          ctx.save(); ctx.beginPath(); ctx.arc(W / 2, H / 2, e * 1250, 0, 6.3832); ctx.clip(); ctx.drawImage(scene, 0, 0); ctx.restore();
          ctx.strokeStyle = `rgba(230,230,225,${0.5 * Math.sin(Math.PI * e)})`; ctx.lineWidth = 5;
          ctx.beginPath(); ctx.arc(W / 2, H / 2, e * 1250, 0, 6.3832); ctx.stroke();
        } else if (kind === 'whip') {
          const off = easeInOut(k) * W * 1.1;
          ctx.filter = `blur(${Math.sin(Math.PI * k) * WHIP_BLUR}px)`;
          ctx.drawImage(prev, -off, 0); ctx.drawImage(scene, W * 1.1 - off, 0);
          ctx.filter = 'none';
        }
        ctx.restore();
        out = null;
      }
    }
    return out;
  };

  S.stageReadyP = (async () => {
    await Promise.all([
      document.fonts.load('40px "Bebas Neue"'), document.fonts.load('40px Limelight'),
      document.fonts.load('40px "Playfair Display"'), document.fonts.load('italic 40px "Playfair Display"'),
      document.fonts.load('bold 40px "Playfair Display"'), document.fonts.load('40px "Special Elite"'),
      document.fonts.load('40px "Courier Prime"'), document.fonts.load('bold 40px "Courier Prime"'),
      document.fonts.load('40px Caveat'),
    ]);
    await document.fonts.ready;
    await S.bakeLogos(TL.cast, D.logos);
    S.initDesign(TL.cast);
    S.FX.init();
    if (S.initScenes) S.initScenes();
  })();
  window.stageReady = S.stageReadyP;

  // Per-frame audit for tests: renderAt(t) with the draw-time collectors switched on.
  window.auditAt = async (t) => {
    S.audit = { tags: [], boxes: [], trans: null, errors: [], plaques: [] };
    await window.renderAt(t);
    const a = S.audit; S.audit = null;
    return a;
  };

  window.renderAt = async (t) => {
    await S.stageReadyP;
    const fi = Math.round(t * TL.fps);
    t = fi / TL.fps;
    const wv = S.FX.weave(fi);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
    const direct = compose(t);
    if (direct) { ctx.save(); ctx.translate(wv.x, wv.y); ctx.drawImage(direct, 0, 0); ctx.restore(); }
    else {
      // transition already composed onto ctx; apply weave by copying through scene canvas
      sx.setTransform(1, 0, 0, 1, 0, 0); sx.clearRect(0, 0, W, H); sx.drawImage(cv, 0, 0);
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H); ctx.drawImage(scene, wv.x, wv.y);
    }
    S.FX.vignette(ctx, 0.85);
    S.FX.grain(ctx, fi, 0.17);
    S.FX.dust(ctx, fi);
    S.FX.flicker(ctx, fi);
    // end fade
    const left = TL.duration - t;
    if (left < 1.2) { ctx.fillStyle = `rgba(0,0,0,${1 - left / 1.2})`; ctx.fillRect(0, 0, W, H); }
    if (t < 0.5) { ctx.fillStyle = `rgba(0,0,0,${1 - t / 0.5})`; ctx.fillRect(0, 0, W, H); }
  };
})();
