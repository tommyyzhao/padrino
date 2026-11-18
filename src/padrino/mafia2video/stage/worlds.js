// worlds.js: full-frame tableaux (table, city, rooftops, backroom, evidence board, desk).
// Each draws a complete background from t only. Cached silhouettes are baked once.
(function () {
  const { W, H, clamp, lerp, n1, h1, h2, smooth } = S;
  const Wd = (S.World = {});
  const cache = {};

  // ---- table geometry ---------------------------------------------------
  const TCX = 960, TCY = 560, TRX = 575, TRY = 222;
  S.seatPos = (i, n = 7) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / n + Math.PI / n;
    const sn = Math.sin(a);
    return { x: TCX + Math.cos(a) * 690, y: 548 + sn * 292, s: 0.98 + 0.2 * (sn + 1) / 2, a, top: 112 * (0.98 + 0.2 * (sn + 1) / 2) };
  };

  const radial = (ctx, x, y, r0, r1, stops) => {
    const g = ctx.createRadialGradient(x, y, r0, x, y, r1);
    stops.forEach(([o, c]) => g.addColorStop(o, c));
    return g;
  };

  // ---- wall + ambient ---------------------------------------------------
  Wd.wall = (ctx, t, o = {}) => {
    const g = ctx.createLinearGradient(0, 0, 0, H);
    const blue = o.blue || 0;
    g.addColorStop(0, blue ? '#05080e' : '#0b0b0b'); g.addColorStop(0.55, blue ? '#0a1018' : '#161616'); g.addColorStop(1, '#030303');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  };

  // ---- the card table, from above at a slight 3/4 angle ----------------
  Wd.table = (ctx, t, o = {}) => {
    const blue = o.blue || 0;
    Wd.wall(ctx, t, o);
    // floor sheen
    ctx.fillStyle = radial(ctx, TCX, TCY + 60, 100, 1100, [[0, blue ? 'rgba(70,90,120,0.28)' : 'rgba(150,150,150,0.2)'], [1, 'rgba(0,0,0,0)']]);
    ctx.fillRect(0, 0, W, H);
    // table shadow + rim
    ctx.save();
    ctx.translate(TCX, TCY);
    ctx.fillStyle = 'rgba(0,0,0,0.6)'; ctx.beginPath(); ctx.ellipse(0, 46, TRX + 40, TRY + 30, 0, 0, 6.3); ctx.fill();
    // wood side
    ctx.fillStyle = '#1b1a18'; ctx.beginPath(); ctx.ellipse(0, 26, TRX + 18, TRY + 18, 0, 0, 6.3); ctx.fill();
    const rim = ctx.createLinearGradient(0, -TRY, 0, TRY);
    rim.addColorStop(0, '#46443f'); rim.addColorStop(0.5, '#2b2a27'); rim.addColorStop(1, '#141413');
    ctx.fillStyle = rim; ctx.beginPath(); ctx.ellipse(0, 0, TRX + 18, TRY + 18, 0, 0, 6.3); ctx.fill();
    // felt
    const felt = radial(ctx, 0, -20, 20, TRX, [[0, blue ? '#566170' : '#6a6a68'], [0.55, blue ? '#323b47' : '#3e3e3c'], [1, blue ? '#161b22' : '#1d1d1c']]);
    ctx.fillStyle = felt; ctx.beginPath(); ctx.ellipse(0, 0, TRX, TRY, 0, 0, 6.3); ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.13)'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.ellipse(0, 0, TRX - 22, TRY - 10, 0, 0, 6.3); ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,0.07)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.ellipse(0, 0, TRX * 0.55, TRY * 0.55, 0, 0, 6.3); ctx.stroke();
    // centre emblem
    ctx.fillStyle = 'rgba(255,255,255,0.1)'; ctx.font = S.font(70, S.F.limelight); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.save(); ctx.scale(1, TRY / TRX * 1.2); ctx.fillText('P', 0, 0); ctx.restore();
    ctx.textBaseline = 'alphabetic';
    // chips
    const r = S.rng(44);
    for (let k = 0; k < 3; k++) {
      const bx = [-150, 120, 250][k], by = [30, 70, -30][k];
      for (let j = 0; j < 4 + k; j++) {
        ctx.fillStyle = j % 2 ? '#d8d6cf' : '#2a2a28'; ctx.beginPath(); ctx.ellipse(bx, by - j * 5, 22, 9, 0, 0, 6.3); ctx.fill();
        ctx.strokeStyle = 'rgba(0,0,0,0.5)'; ctx.lineWidth = 1; ctx.stroke();
      }
    }
    // scattered playing cards
    for (let k = 0; k < 5; k++) {
      ctx.save(); ctx.translate(-260 + r() * 520, -70 + r() * 150); ctx.rotate(r() * 6.28); ctx.scale(1, 0.45);
      ctx.fillStyle = '#c9c5b8'; ctx.fillRect(-15, -22, 30, 44); ctx.strokeStyle = 'rgba(0,0,0,0.6)'; ctx.strokeRect(-15, -22, 30, 44);
      ctx.restore();
    }
    // ashtray: glass dish with a bright rim, ash and a burning cigarette
    ctx.fillStyle = 'rgba(0,0,0,0.55)'; ctx.beginPath(); ctx.ellipse(-306, 22, 46, 14, 0, 0, 6.3); ctx.fill();
    const ag = ctx.createLinearGradient(0, -6, 0, 24); ag.addColorStop(0, '#c9c7bd'); ag.addColorStop(1, '#6f6d66');
    ctx.fillStyle = ag; ctx.beginPath(); ctx.ellipse(-310, 12, 42, 16, 0, 0, 6.3); ctx.fill();
    ctx.fillStyle = '#d9d7cd'; ctx.beginPath(); ctx.ellipse(-310, 9, 36, 12, 0, 0, 6.3); ctx.fill();
    ctx.fillStyle = '#8a887f'; ctx.beginPath(); ctx.ellipse(-310, 10, 28, 8.5, 0, 0, 6.3); ctx.fill();
    ctx.fillStyle = '#b4b2a8'; ctx.beginPath(); ctx.ellipse(-318, 11, 9, 3, 0, 0, 6.3); ctx.fill();
    ctx.strokeStyle = '#f2f0e6'; ctx.lineWidth = 5; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(-334, 4); ctx.lineTo(-300, -3); ctx.stroke();
    ctx.strokeStyle = '#ff8a50'; ctx.lineWidth = 4; ctx.beginPath(); ctx.moveTo(-302, -2.5); ctx.lineTo(-299, -3.1); ctx.stroke();
    ctx.restore();
    if (!o.noWisp) Wd.wisp(ctx, TCX - 295, TCY + 1, t, 0.5, 260);
  };

  // cigarette wisp: a sine-driven ribbon that widens and fades as it rises
  Wd.wisp = (ctx, x, y, t, a = 0.5, h = 240) => {
    ctx.save();
    for (let k = 0; k < 3; k++) {
      ctx.beginPath();
      const N = 28;
      for (let i = 0; i <= N; i++) {
        const u = i / N, yy = y - u * h;
        const xx = x + Math.sin(u * 6 + t * 0.9 + k * 2) * (8 + u * 46) + Math.sin(u * 13 - t * 1.7 + k) * 6 * u;
        i ? ctx.lineTo(xx, yy) : ctx.moveTo(xx, yy);
      }
      ctx.strokeStyle = `rgba(210,210,210,${a * 0.22 * (1 - k * 0.2)})`;
      ctx.lineWidth = 5 + k * 4; ctx.lineCap = 'round'; ctx.filter = 'blur(6px)'; ctx.stroke();
    }
    ctx.filter = 'none';
    ctx.restore();
  };

  // ---- city skyline -----------------------------------------------------
  const bakeCity = () => {
    const c = S.mk(W, 700), x = c.getContext('2d'), r = S.rng(77);
    const layers = [{ n: 26, base: 700, hMin: 150, hMax: 380, col: '#0c0e12', win: 0.05 }, { n: 20, base: 700, hMin: 220, hMax: 520, col: '#06070a', win: 0.1 }];
    const wins = [];
    layers.forEach((L, li) => {
      let px = -40;
      while (px < W + 40) {
        const bw = 60 + r() * 110, bh = L.hMin + r() * (L.hMax - L.hMin);
        x.fillStyle = L.col; x.fillRect(px, 700 - bh, bw, bh);
        // roofs: antenna / water tank / stepped
        const kind = r();
        if (kind < 0.25) { x.fillRect(px + bw * 0.5, 700 - bh - 50, 3, 50); }
        else if (kind < 0.5) { x.fillRect(px + bw * 0.2, 700 - bh - 18, bw * 0.6, 18); x.fillRect(px + bw * 0.35, 700 - bh - 30, bw * 0.3, 12); }
        else if (kind < 0.62) { x.fillRect(px + 12, 700 - bh - 36, 30, 36); x.beginPath(); x.moveTo(px + 8, 700 - bh - 36); x.lineTo(px + 27, 700 - bh - 52); x.lineTo(px + 46, 700 - bh - 36); x.fill(); }
        for (let wy = 700 - bh + 14; wy < 690; wy += 18) for (let wx = px + 8; wx < px + bw - 10; wx += 14) if (r() < L.win + li * 0.02) wins.push({ x: wx, y: wy, id: wins.length });
        px += bw + r() * 6;
      }
    });
    cache.city = c; cache.wins = wins;
  };

  Wd.city = (ctx, t, o = {}) => {
    if (!cache.city) bakeCity();
    const sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, '#04060a'); sky.addColorStop(0.55, '#141b26'); sky.addColorStop(1, '#2b3544');
    ctx.fillStyle = sky; ctx.fillRect(0, 0, W, H);
    // moon glow
    ctx.fillStyle = radial(ctx, 1450, 190, 10, 520, [[0, 'rgba(190,210,240,0.35)'], [1, 'rgba(0,0,0,0)']]); ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = 'rgba(230,238,250,0.9)'; ctx.beginPath(); ctx.arc(1450, 190, 42, 0, 6.3); ctx.fill();
    // clouds
    ctx.save(); ctx.globalAlpha = 0.5; ctx.globalCompositeOperation = 'screen';
    ctx.drawImage(S.FX.cloudTex(), -((t * 6) % 1920), 40, 1920, 500); ctx.drawImage(S.FX.cloudTex(), 1920 - ((t * 6) % 1920), 40, 1920, 500);
    ctx.restore();
    const py = o.parallax || 0;
    ctx.drawImage(cache.city, -py * 20, 380 - py * 6);
    // lit windows (flicker slowly)
    const lit = cache.wins;
    for (let i = 0; i < lit.length; i++) {
      const w = lit[i], ph = h1(i * 3 + 1), on = n1(t * 0.12 + ph * 50, i) > -0.5 ? 1 : 0.25;
      ctx.fillStyle = `rgba(255,236,170,${0.55 * on})`; ctx.fillRect(w.x - py * 20, w.y + 380 - py * 6, 6, 9);
    }
    // neon sign
    const nf = (h1(Math.floor(t * 14) * 3 + 9) > 0.12 ? 1 : 0.15) * (n1(t * 2, 5) > -0.9 ? 1 : 0.3);
    ctx.save(); ctx.translate(300, 520); ctx.rotate(-0.03);
    ctx.font = S.font(64, S.F.limelight); ctx.textAlign = 'center';
    ctx.shadowColor = `rgba(240,240,255,${0.9 * nf})`; ctx.shadowBlur = 30;
    ctx.fillStyle = `rgba(255,255,255,${0.9 * nf})`; ctx.fillText('HOTEL', 0, 0);
    ctx.font = S.font(26, S.F.bebas); S.spaced(ctx, 'ROOMS · VACANCY', 0, 34, 6, 'center');
    ctx.restore();
    // street fog + wet street glow
    ctx.fillStyle = ctx.createLinearGradient(0, 780, 0, H); ctx.fillStyle.addColorStop(0, 'rgba(120,140,170,0)'); ctx.fillStyle.addColorStop(1, 'rgba(120,140,170,0.35)'); ctx.fillRect(0, 780, W, 300);
    S.FX.smoke(ctx, t, 0.22, '#ffffff', 2);
    S.FX.rain(ctx, t, 260, 0.28, 0.25, 1400);
    S.FX.rain(ctx, t + 3, 90, 0.5, 0.3, 2000, 4);
  };

  // ---- moonlit rooftops -------------------------------------------------
  const bakeRoofs = () => {
    const c = S.mk(W, 520), x = c.getContext('2d'), r = S.rng(31);
    x.fillStyle = '#05070b';
    // far roofs
    let px = -20;
    x.fillStyle = '#0a0f17';
    while (px < W + 20) { const bw = 120 + r() * 160, bh = 100 + r() * 70; x.beginPath(); x.moveTo(px, 520); x.lineTo(px, 520 - bh); x.lineTo(px + bw / 2, 520 - bh - 40 - r() * 30); x.lineTo(px + bw, 520 - bh); x.lineTo(px + bw, 520); x.fill(); px += bw; }
    // near roofs with chimneys + water tower
    x.fillStyle = '#020305'; px = -30;
    while (px < W + 30) {
      const bw = 200 + r() * 200, bh = 70 + r() * 80;
      x.beginPath(); x.moveTo(px, 520); x.lineTo(px, 520 - bh); x.lineTo(px + bw * 0.5, 520 - bh - 30 - r() * 20); x.lineTo(px + bw, 520 - bh); x.lineTo(px + bw, 520); x.fill();
      if (r() < 0.6) x.fillRect(px + bw * (0.2 + r() * 0.5), 520 - bh - 60, 26, 60);
      px += bw - 10;
    }
    // water tower
    x.fillRect(1380, 250, 90, 80); x.beginPath(); x.moveTo(1372, 250); x.lineTo(1425, 214); x.lineTo(1478, 250); x.fill();
    for (const lx of [1388, 1420, 1456]) x.fillRect(lx, 330, 6, 130);
    cache.roofs = c;
  };
  Wd.roofs = (ctx, t, o = {}) => {
    if (!cache.roofs) bakeRoofs();
    const sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, '#02040a'); sky.addColorStop(0.7, '#0d1727'); sky.addColorStop(1, '#16243a');
    ctx.fillStyle = sky; ctx.fillRect(0, 0, W, H);
    const mx = o.moonX ?? 1280, my = o.moonY ?? 250;
    ctx.fillStyle = radial(ctx, mx, my, 20, 700, [[0, 'rgba(150,185,235,0.4)'], [0.4, 'rgba(70,100,160,0.12)'], [1, 'rgba(0,0,0,0)']]); ctx.fillRect(0, 0, W, H);
    // moon disc with craters
    ctx.save(); ctx.beginPath(); ctx.arc(mx, my, 76, 0, 6.3); ctx.clip();
    ctx.fillStyle = '#dfe9f8'; ctx.fillRect(mx - 80, my - 80, 160, 160);
    ctx.fillStyle = 'rgba(120,140,175,0.35)';
    [[-20, -12, 22], [26, 18, 16], [-34, 30, 12], [18, -34, 10]].forEach(([dx, dy, rr]) => { ctx.beginPath(); ctx.arc(mx + dx, my + dy, rr, 0, 6.3); ctx.fill(); });
    ctx.restore();
    ctx.save(); ctx.globalAlpha = 0.55; ctx.globalCompositeOperation = 'screen';
    const off = (t * 9) % 1920;
    ctx.drawImage(S.FX.cloudTex(), -off, 60, 1920, 520); ctx.drawImage(S.FX.cloudTex(), 1920 - off, 60, 1920, 520);
    ctx.restore();
    const py = o.parallax || 0;
    ctx.drawImage(cache.roofs, -py * 30, 560 - py * 8);
    ctx.fillStyle = '#010203'; ctx.fillRect(0, 1070 - py * 8, W, 60);
    S.FX.smoke(ctx, t, 0.16, '#ffffff', 5);
    S.FX.rain(ctx, t, 220, 0.3, 0.2, 1500, 8);
  };

  // ---- backroom (mafia channel) -----------------------------------------
  Wd.backroom = (ctx, t, o = {}) => {
    ctx.fillStyle = '#0a0304'; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = radial(ctx, 980, 80, 20, 1100, [[0, 'rgba(190,40,40,0.55)'], [0.35, 'rgba(110,14,24,0.38)'], [1, 'rgba(0,0,0,0)']]);
    ctx.fillRect(0, 0, W, H);
    // swinging bare bulb + cord
    const sw = Math.sin(t * 0.9) * 14, bx = 980 + sw;
    ctx.strokeStyle = '#222'; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(980, 0); ctx.lineTo(bx, 120); ctx.stroke();
    ctx.fillStyle = 'rgba(255,170,140,0.95)'; ctx.shadowColor = 'rgba(255,60,60,0.9)'; ctx.shadowBlur = 80;
    ctx.beginPath(); ctx.arc(bx, 136, 17 + n1(t * 8, 2) * 0.8, 0, 6.3); ctx.fill(); ctx.shadowBlur = 0;
    // venetian blind light from a side window
    ctx.save(); ctx.globalCompositeOperation = 'screen'; ctx.globalAlpha = 0.5;
    const g = ctx.createLinearGradient(1500, 0, 800, H); g.addColorStop(0, 'rgba(160,30,40,0.35)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.restore();
    S.FX.blinds(ctx, t, 0.7, -0.5);
    // the backroom is ~20% of a full-length film, so its atmosphere is the one place worth optimising:
    // one blit instead of four (red tint comes from the multiply fill below)
    S.FX.smokeLite(ctx, t, 0.45, 3);
    ctx.save(); ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 0.55; ctx.fillStyle = '#a05058'; ctx.fillRect(0, 0, W, H); ctx.restore();
  };

  // reel-to-reel recorder (bottom right of the backroom): spinning reels + tape
  Wd.reels = (ctx, cx, cy, t, alpha = 1) => {
    ctx.save(); ctx.translate(cx, cy); ctx.globalAlpha = alpha;
    ctx.fillStyle = '#0c0707'; ctx.strokeStyle = 'rgba(200,60,60,0.4)'; ctx.lineWidth = 2; S.rr(ctx, -190, -92, 380, 190, 10); ctx.fill(); ctx.stroke();
    [-92, 92].forEach((dx, k) => {
      ctx.save(); ctx.translate(dx, -10); ctx.rotate(t * (k ? 3.2 : 2.6) * (k ? -1 : 1) * -1);
      ctx.fillStyle = '#1a1113'; ctx.beginPath(); ctx.arc(0, 0, 66, 0, 6.3); ctx.fill();
      ctx.strokeStyle = '#5a2428'; ctx.lineWidth = 3; ctx.stroke();
      ctx.fillStyle = '#000';
      for (let i = 0; i < 3; i++) { ctx.rotate(2.094); ctx.beginPath(); ctx.arc(0, 38, 17, 0, 6.3); ctx.fill(); }
      ctx.fillStyle = '#7a2a30'; ctx.beginPath(); ctx.arc(0, 0, 9, 0, 6.3); ctx.fill();
      ctx.restore();
    });
    ctx.strokeStyle = '#3a2a2a'; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(-92, 56); ctx.lineTo(-40, 82); ctx.lineTo(40, 82); ctx.lineTo(92, 56); ctx.stroke();
    // VU needle
    ctx.fillStyle = '#1a1010'; ctx.fillRect(-40, 60, 80, 26);
    ctx.strokeStyle = '#d33'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(0, 86); ctx.lineTo(Math.sin(t * 9) * 26 * Math.sin(t * 2.3), 66); ctx.stroke();
    ctx.restore();
  };

  // ---- desk (inner notes) ----------------------------------------------
  Wd.desk = (ctx, t, o = {}) => {
    ctx.fillStyle = '#080808'; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = radial(ctx, 1100, 520, 30, 1000, [[0, 'rgba(180,170,140,0.32)'], [0.5, 'rgba(90,85,70,0.14)'], [1, 'rgba(0,0,0,0)']]);
    ctx.fillRect(0, 0, W, H);
    // wood grain bands
    const r = S.rng(9);
    for (let i = 0; i < 70; i++) { ctx.fillStyle = `rgba(255,255,255,${r() * 0.025})`; ctx.fillRect(0, r() * H, W, 1 + r() * 2); }
    S.FX.blinds(ctx, t, 0.6, -0.12);
    S.FX.smoke(ctx, t, 0.28, '#ffffff', 4);
  };

  // ---- evidence board ----------------------------------------------------
  Wd.boardBg = (ctx, t) => {
    ctx.fillStyle = '#0b0b0a'; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = radial(ctx, 960, 480, 50, 1100, [[0, 'rgba(120,115,100,0.55)'], [0.6, 'rgba(50,48,42,0.5)'], [1, 'rgba(10,10,9,1)']]);
    ctx.fillRect(0, 0, W, H);
    const r = S.rng(5);
    for (let i = 0; i < 900; i++) { ctx.fillStyle = `rgba(${r() < 0.5 ? '255,255,255' : '0,0,0'},${r() * 0.09})`; ctx.fillRect(r() * W, r() * H, 1 + r() * 2, 1 + r() * 2); }
    ctx.strokeStyle = '#1a1814'; ctx.lineWidth = 36; ctx.strokeRect(18, 18, W - 36, H - 36);
    ctx.strokeStyle = '#3a3730'; ctx.lineWidth = 3; ctx.strokeRect(36, 36, W - 72, H - 72);
  };

  // Pin + red string between two points with a sag. k = draw-in progress 0..1
  Wd.string = (ctx, a, b, k, color = S.BLOOD, sag = 40, wob = 0) => {
    if (k <= 0) return;
    ctx.save();
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 + sag + Math.sin(wob) * 3;
    ctx.strokeStyle = 'rgba(0,0,0,0.45)'; ctx.lineWidth = 5; ctx.lineCap = 'round';
    const pt = (u) => ({ x: (1 - u) * (1 - u) * a.x + 2 * (1 - u) * u * mx + u * u * b.x, y: (1 - u) * (1 - u) * a.y + 2 * (1 - u) * u * my + u * u * b.y });
    const path = (dy) => { ctx.beginPath(); const N = 40; for (let i = 0; i <= N * k; i++) { const p = pt(i / N); i ? ctx.lineTo(p.x, p.y + dy) : ctx.moveTo(p.x, p.y + dy); } };
    path(6); ctx.stroke();
    ctx.strokeStyle = color; ctx.lineWidth = 3.4; path(0); ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,0.22)'; ctx.lineWidth = 1; path(-1); ctx.stroke();
    ctx.restore();
    return pt(k);
  };
  // Directed ballot: tapered twine voter -> target, arrowhead at the target, a pulse running along it.
  // k: draw-in 0..1; o: { sag, wob, tl (seconds since landed), phase, alpha, hot, color }
  Wd.vote = (ctx, a, b, k, o = {}) => {
    if (k <= 0) return null;
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 + (o.sag ?? 40) + Math.sin(o.wob || 0) * 3;
    const pt = (u) => ({ x: (1 - u) * (1 - u) * a.x + 2 * (1 - u) * u * mx + u * u * b.x, y: (1 - u) * (1 - u) * a.y + 2 * (1 - u) * u * my + u * u * b.y });
    const al = o.alpha ?? 1, hot = !!o.hot, col = o.color || S.C.TWINE;
    const W0 = hot ? 2.2 : 1.6, W1 = hot ? 6.4 : 4.6, N = 28, n = Math.max(2, Math.ceil(N * k));
    ctx.save(); ctx.lineCap = 'round'; ctx.globalAlpha = al;
    // shadow pass then twine pass, width growing toward the target (the taper is the arrow of time)
    for (const pass of [0, 1]) {
      for (let i = 0; i < n; i++) {
        const u0 = (i / N), u1 = Math.min(k, (i + 1) / N), p0 = pt(u0), p1 = pt(u1), wd = W0 + (W1 - W0) * u1;
        ctx.beginPath(); ctx.moveTo(p0.x, p0.y + (pass ? 0 : 6)); ctx.lineTo(p1.x, p1.y + (pass ? 0 : 6));
        if (pass) { ctx.strokeStyle = col; ctx.lineWidth = wd; } else { ctx.strokeStyle = 'rgba(0,0,0,0.5)'; ctx.lineWidth = wd + 2; }
        ctx.stroke();
      }
    }
    if (hot) { ctx.globalCompositeOperation = 'lighter'; ctx.globalAlpha = al * 0.35; ctx.strokeStyle = col; ctx.lineWidth = 14; ctx.beginPath(); for (let i = 0; i <= n; i++) { const p = pt(Math.min(k, i / N)); i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y); } ctx.stroke(); ctx.lineWidth = 8; ctx.stroke(); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = al; }
    if (k >= 1) {
      const g = S.easeOutBack(S.clamp((o.tl ?? 1) / 0.25)), tx = b.x - mx, ty = b.y - my, L = Math.hypot(tx, ty) || 1, dx = tx / L, dy = ty / L, hl = 30 * g, hw = 13 * g;
      const bx = b.x - dx * hl, by = b.y - dy * hl;
      ctx.beginPath(); ctx.moveTo(b.x, b.y); ctx.lineTo(bx - dy * hw, by + dx * hw); ctx.lineTo(bx + dx * hl * 0.22, by + dy * hl * 0.22); ctx.lineTo(bx + dy * hw, by - dx * hw); ctx.closePath();
      ctx.fillStyle = col; ctx.strokeStyle = 'rgba(20,14,4,0.9)'; ctx.lineWidth = 2.5; ctx.lineJoin = 'round'; ctx.stroke(); ctx.fill();
      // pulse: a bead of light travelling voter -> target on a loop
      const per = hot ? 0.9 : 1.3, ph = (((o.tl ?? 0) / per) + (o.phase || 0)) % 1;
      for (let j = 0; j < 4; j++) { const u = ph - j * 0.035; if (u < 0) continue; const p = pt(u); ctx.fillStyle = `rgba(255,252,235,${(1 - j * 0.25) * (hot ? 0.95 : 0.7)})`; ctx.beginPath(); ctx.arc(p.x, p.y, (hot ? 6 : 4.5) * (1 - j * 0.14), 0, 6.3); ctx.fill(); }
    }
    ctx.restore();
    return pt(k);
  };
  Wd.pin = (ctx, p, color = '#b8b8b8') => {
    ctx.save(); ctx.fillStyle = 'rgba(0,0,0,0.5)'; ctx.beginPath(); ctx.ellipse(p.x + 3, p.y + 5, 8, 5, 0, 0, 6.3); ctx.fill();
    const g = radial(ctx, p.x - 2, p.y - 2, 1, 9, [[0, '#fff'], [0.4, color], [1, '#222']]); ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(p.x, p.y, 8, 0, 6.3); ctx.fill(); ctx.restore();
  };
})();
