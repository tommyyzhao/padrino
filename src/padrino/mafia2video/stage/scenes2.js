// scenes2.js: line (public / mafia / thought), vote, narrator captions.
(function () {
  const { W, H, clamp, lerp, smooth, easeOut, easeOut4, easeInOut, prog } = S;
  const SC = S.scenes;
  const seatIdx = (seat) => S.TL.cast.findIndex((m) => m.seat === seat);

  // ---- narrator caption (documentary subtitle) -----------------------------------
  S.narrCaption = (c, E) => {
    const clip = E.voice.clip;
    const k = E.t - clip.t0, fin = smooth(prog(k, 0, 0.3)), fout = smooth(prog(clip.t1 - E.t, 0, 0.3));
    const a = Math.min(fin, fout) * (1 - (E.panelIn || 0));
    if (a <= 0) return;
    c.save();
    c.font = S.font(36, S.F.play, 'italic');
    const lines = S.wrap(c, clip.text, 1300).slice(0, 3);
    const lh = 48, h = lines.length * lh;
    const y0 = (E.banner ? 885 : 985) - h;
    const g = c.createLinearGradient(0, y0 - 110, 0, H); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.45, `rgba(0,0,0,${0.7 * a})`); g.addColorStop(1, `rgba(0,0,0,${0.9 * a})`);
    c.fillStyle = g; c.fillRect(0, y0 - 110, W, H - y0 + 110);
    c.globalAlpha = a; c.fillStyle = '#e6e3d8'; c.shadowColor = 'rgba(0,0,0,0.9)'; c.shadowBlur = 8; c.textAlign = 'center';
    lines.forEach((ln, i) => c.fillText(ln, W / 2, y0 + 36 + i * lh + (1 - a) * 6));
    c.restore();
  };

  // ---- line beats -----------------------------------------------------------------
  const clipFor = (E) => E.clips.find((q) => q.speaker !== 'narrator') || E.clips[0];

  // Paginated typewriter text drawn into a box. Returns {page,pageCount}.
  const typeText = (c, text, fam, style, color, x, y, w, maxLines, maxPx, minPx, lh, nFrac, opts = {}) => {
    const f = S.fit(c, text, fam, style, w, maxLines * maxPx * lh, maxPx, minPx, lh, maxLines);
    c.font = S.font(f.px, fam, style);
    const pag = S.paginate(f.lines, maxLines);
    const n = Math.floor(nFrac * (pag.total - 1) + 0.0001);
    const tw = S.typewriter(pag, n);
    c.fillStyle = color; c.textAlign = 'left';
    const rnd = opts.jitter;
    tw.visible.forEach((ln, i) => {
      if (rnd) { c.save(); c.translate(x + (S.h2(i, 3) - 0.5) * 3, y + i * f.px * lh + (S.h2(i, 4) - 0.5) * 3); c.fillText(ln, 0, 0); c.restore(); }
      else c.fillText(ln, x, y + i * f.px * lh);
    });
    // caret on the last visible line
    const last = Math.max(0, tw.visible.findIndex((l, i) => i === tw.visible.length - 1 || tw.visible[i + 1] === ''));
    const done = nFrac >= 1;
    if (!done && opts.caret) {
      const lnTxt = tw.visible[last] || '';
      const cx = x + S.measure(c.font, lnTxt) + 3;
      if (Math.floor(S.FX.fi(opts.t) / 8) % 2 === 0) { c.fillStyle = opts.caret; c.fillRect(cx, y + last * f.px * lh - f.px * 0.8, f.px * 0.5, f.px * 0.95); }
    }
    return { px: f.px, ...tw };
  };

  const nameTag = (c, m, x, y, dark, big) => {
    const lg = S.logo[m.seat];
    const sz = big ? 54 : 40;
    c.drawImage(dark ? lg.white : lg.color, x, y - sz * 0.8, sz, sz);
    c.font = S.font(big ? 40 : 30, S.F.bebas); c.fillStyle = dark ? '#e8e6df' : '#15140f'; c.textAlign = 'left';
    S.spaced(c, m.model_name.toUpperCase(), x + sz + 16, y - sz * 0.05 - (big ? 0 : 2), 3);
    const w = S.measure(c.font, m.model_name.toUpperCase(), 3);
    c.font = S.font(big ? 22 : 18, S.F.courier, 'bold'); c.fillStyle = dark ? '#a9a79d' : '#5a5850';
    S.spaced(c, `${m.seat}  ·  ${m.lab.toUpperCase()}`, x + sz + 16, y + sz * 0.38, 3);
    return x + sz + 16 + w;
  };

  SC.line = (c, E) => {
    const b = E.B.beat, m = S.castBy[b.seat], clip = clipFor(E);
    const chan = b.channel;
    const level = E.voice && E.voice.speaker === b.seat ? E.voice.level : 0;
    const nFrac = clip ? prog(E.t, clip.t0, clip.t1) : prog(E.lt, 0.3, E.dur - 0.5);
    // the panel arrives ~0.3s before the quote clip, so narrator lead-ins play over the bare scene
    const qs = clip && clip.speaker !== 'narrator' ? clip.t0 - 0.3 : E.B.t0;
    const lq = E.t - qs, tin = easeOut4(prog(lq, 0, 0.5));
    E.panelIn = tin;
    const idx = seatIdx(b.seat), p = S.seatPos(idx);
    const text = b.text;

    if (chan === 'public') {
      const dead = !!E.state.dead[b.seat];
      S.tableScene(c, E, { glowSeat: b.seat, glow: level, place: { cx: lerp(960, 1240, tin), cy: lerp(480, 340, tin), k: lerp(0.9, 0.72, tin) }, dim: (s) => (s === b.seat ? 0 : 0.35 * tin), dark: 0.88 });
      // speaker card in the left column (clear of the table)
      const cx = 250, cy = 345 + (1 - tin) * 40;
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x: cx, y: cy, s: 1.0 + level * 0.025, rot: -0.025, dead, role: false, glow: level });
      c.restore();
      // lower third: height reserved for the whole text so it never jumps while typing
      const px = 60, pw = 1800, nl = Math.min(4, S.fit(c, text, S.F.courier, '', pw - 130, 4 * 38 * 1.36, 38, 24, 1.36, 4).lines.length), ph = 150 + nl * 38 * 1.36 + 26, py = 1010 - ph;
      c.save(); c.globalAlpha = tin; c.translate(0, (1 - tin) * 30);
      c.fillStyle = 'rgba(6,6,6,0.86)'; c.fillRect(px, py, pw, ph);
      c.fillStyle = m.color; c.fillRect(px, py, 6, ph);
      c.fillStyle = 'rgba(255,255,255,0.08)'; c.fillRect(px, py, pw, 2);
      nameTag(c, m, px + 40, py + 62, true, false);
      c.fillStyle = S.hex(m.color, 0.9); c.fillRect(px + 40, py + 88, 80 + level * 120, 2);
      const r = typeText(c, text, S.F.courier, '', '#f0eee6', px + 40, py + 150, pw - 130, 4, 38, 24, 1.36, nFrac, { caret: '#f0eee6', t: E.t });
      if (r.pageCount > 1) { c.font = S.font(16, S.F.courier, 'bold'); c.fillStyle = '#8f8d84'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, px + pw - 28, py + ph - 18, 2, 'right'); }
      c.restore();
    } else if (chan === 'mafia') {
      S.World.backroom(c, E.t);
      const cx = 290, cy = 420 + (1 - tin) * 40;
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x: cx, y: cy, s: 1.0 + level * 0.02, rot: 0.03, role: false, glow: level * 0.6 });
      c.fillStyle = 'rgba(179,18,46,0.35)'; c.globalCompositeOperation = 'multiply'; S.rr(c, cx - 130, cy - 170, 260, 340, 8); c.fill();
      c.restore();
      // transcript sheet
      const pw = 1280, nl = Math.min(6, S.fit(c, text, S.F.elite, '', pw - 100, 6 * 40 * 1.45, 40, 26, 1.45, 6).lines.length), ph = 320 + nl * 40 * 1.45 + 40, px = 520, py = 250;
      c.save(); c.globalAlpha = tin; c.translate(px + pw / 2, py + ph / 2); c.rotate(0.004); c.translate(-pw / 2, -ph / 2);
      c.shadowColor = 'rgba(0,0,0,0.8)'; c.shadowBlur = 40; c.shadowOffsetY = 16;
      c.fillStyle = '#17090b'; c.fillRect(0, 0, pw, ph); c.shadowBlur = 0; c.shadowOffsetY = 0;
      c.strokeStyle = 'rgba(179,18,46,0.7)'; c.lineWidth = 2; c.strokeRect(14, 14, pw - 28, ph - 28);
      c.font = S.font(30, S.F.elite); c.fillStyle = '#e0a0a6'; S.spaced(c, 'INTERCEPT TRANSCRIPT · LINE 07 · REEL 3', 44, 200, 3);
      c.fillStyle = 'rgba(179,18,46,0.6)'; c.fillRect(44, 218, pw - 88, 2);
      nameTag(c, m, 44, 286, true, true);
      c.font = S.font(22, S.F.elite); c.fillStyle = '#b97278'; S.spaced(c, `SPEAKER ${m.seat}`, pw - 44, 254, 3, 'right');
      const r = typeText(c, text, S.F.elite, '', '#f3dcdc', 44, 400, pw - 100, 6, 40, 26, 1.45, nFrac, { caret: '#f3dcdc', t: E.t });
      if (r.pageCount > 1) { c.font = S.font(18, S.F.elite); c.fillStyle = '#b97278'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, pw - 44, ph - 36, 2, 'right'); }
      c.restore();
      // stamp
      const sk = prog(lq, 0.1, 0.5);
      S.drawStamp(c, 'PRIVATE · MAFIA CHANNEL', px + pw / 2, py + 110, 56, S.BLOOD, -0.03, sk > 0 ? Math.min(1, sk * 3) * 0.95 : 0);
      S.World.reels(c, 290, 880, E.t, 0.85 * tin);
      c.fillStyle = 'rgba(0,0,0,0.0)';
    } else { // thought
      // narrator lead-in: hold the table (speaker's tag lit) and cross-dissolve to the desk at the pre-roll
      const lead = clip && clip.speaker !== 'narrator' && clip.t0 - E.B.t0 > 1.0;
      if (lead && tin < 1) {
        S.tableScene(c, E, { glowSeat: b.seat, glow: 0.35, place: { cx: 960, cy: 480, k: 0.9 + 0.05 * prog(E.lt, 0, Math.max(1, clip.t0 - E.B.t0)) }, dim: (s) => (s === b.seat ? 0 : 0.4), dark: 0.88 });
        c.save(); c.globalAlpha = tin; S.World.desk(c, E.t); c.restore();
      } else S.World.desk(c, E.t);
      const cx = 270, cy = 360 + (1 - tin) * 40;
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x: cx, y: cy, s: 0.78 + level * 0.015, rot: -0.04, role: false, glow: level * 0.5 });
      c.restore();
      // notepad page
      const pw = 1250, nl = Math.min(8, S.fit(c, text, S.F.hand, '', pw - 190, 8 * 56 * 1.1, 56, 40, 1.1, 8).lines.length), ph = Math.max(300, 200 + nl * 62 + 50), px = 520, py = 150;
      c.save(); c.globalAlpha = tin; c.translate(px + pw / 2, py + ph / 2 + (1 - tin) * 40); c.rotate(-0.028); c.translate(-pw / 2, -ph / 2);
      c.shadowColor = 'rgba(0,0,0,0.85)'; c.shadowBlur = 40; c.shadowOffsetY = 18;
      c.fillStyle = '#d6d2c2'; c.beginPath();
      c.moveTo(0, 36); for (let i = 0; i <= 50; i++) c.lineTo((i / 50) * pw, 36 + (S.h2(i, 7) - 0.5) * 12 - 0);
      c.lineTo(pw, ph); for (let i = 50; i >= 0; i--) c.lineTo((i / 50) * pw, ph + (S.h2(i, 9) - 0.5) * 8);
      c.closePath(); c.fill(); c.shadowBlur = 0; c.shadowOffsetY = 0;
      // torn top edge (dark gap above spiral remnants)
      c.fillStyle = '#b9b5a5'; for (let i = 0; i < 24; i++) { c.beginPath(); c.arc(30 + i * 52, 20 + (S.h2(i, 2) - 0.5) * 4, 7, 0, 6.3); c.fill(); }
      c.fillStyle = '#3a382f'; for (let i = 0; i < 24; i++) { c.beginPath(); c.arc(30 + i * 52, 40, 4.5, 0, 6.3); c.fill(); }
      // ruled lines
      c.strokeStyle = 'rgba(70,90,120,0.28)'; c.lineWidth = 1.5;
      for (let y = 190; y < ph - 20; y += 62) { c.beginPath(); c.moveTo(0, y); c.lineTo(pw, y); c.stroke(); }
      c.strokeStyle = 'rgba(160,50,50,0.4)'; c.beginPath(); c.moveTo(96, 36); c.lineTo(96, ph); c.stroke();
      c.font = S.font(26, S.F.courier, 'bold'); c.fillStyle = '#5a564a'; S.spaced(c, `INNER NOTES (${m.model_name}'s own summary)`.toUpperCase(), 124, 100, 2);
      c.fillStyle = m.color; c.fillRect(124, 114, 140, 4);
      const r = typeText(c, text, S.F.hand, '', '#1c2a44', 124, 214, pw - 190, 8, 56, 40, 1.1, nFrac, { jitter: true });
      if (r.pageCount > 1) { c.font = S.font(30, S.F.hand); c.fillStyle = '#5a564a'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, pw - 40, ph - 26, 2, 'right'); }
      c.restore();
    }
    // scene finish: slight dark corners handled globally
  };

  // ---- vote --------------------------------------------------------------------------
  SC.vote = (c, E) => {
    const b = E.B.beat, marks = E.B.marks;
    const vm = marks.filter((m) => m.kind === 'vote'), tm = marks.find((m) => m.kind === 'tally');
    const landed = vm.filter((m) => E.t >= m.t);
    const counts = {};
    landed.forEach((m) => { if (m.target) counts[m.target] = (counts[m.target] || 0) + 1; });
    const resolved = tm && E.t >= tm.t, rk = tm ? prog(E.t - tm.t, 0, 0.5) : 0;
    const elim = b.eliminated;
    const last = landed[landed.length - 1];
    const PL = { cx: 960, cy: 480, k: 0.86 };
    S.tableScene(c, E, {
      place: PL, dark: 0.82,
      glowSeat: last && E.t - last.t < 0.5 ? last.seat : null, glow: last ? Math.max(0, 1 - (E.t - last.t) / 0.5) * 0.8 : 0,
      dim: (s) => (resolved && elim && s !== elim ? 0.45 : 0),
    });
    const ptf = S.placeTf(E, PL), zoom = ptf({ x: 960, y: 560 }).z;
    const tr = (pt) => ptf(pt);
    c.save();
    for (const m of vm) {
      const ti = E.t - m.t; if (ti < -0.1) continue;
      const a = tr(S.seatPos(seatIdx(m.seat))), sa = S.seatPos(seatIdx(m.seat)), pa = { x: a.x, y: a.y - sa.top * zoom + 12 };
      if (!m.target) {
        const ab = smooth(prog(ti, 0, 0.25));
        c.globalAlpha = ab; c.font = S.font(64, S.F.bebas); c.fillStyle = '#e8e6df'; c.shadowColor = '#000'; c.shadowBlur = 12;
        S.spaced(c, '—', pa.x, pa.y - 40 - (1 - ab) * 20, 0, 'center'); c.shadowBlur = 0; c.globalAlpha = 1;
        continue;
      }
      const t2 = tr(S.seatPos(seatIdx(m.target))), sb = S.seatPos(seatIdx(m.target)), pb = { x: t2.x, y: t2.y - sb.top * zoom + 12 };
      const kk = easeOut(prog(ti, 0, 0.45));
      const hit = resolved && elim === m.target;
      const end = S.World.string(c, pa, pb, kk, hit ? S.BLOOD : '#a8223a', 34 + (S.h2(seatIdx(m.seat), 2) * 26), E.t * 2 + seatIdx(m.seat));
      S.World.pin(c, pa);
      if (kk >= 1) S.World.pin(c, pb);
    }
    c.restore();
    // tally board
    const bx = 50, by = 60, bw = 300;
    const aT = smooth(prog(E.lt, 0.2, 0.8));
    c.save(); c.globalAlpha = aT; c.translate(-(1 - aT) * 40, 0);
    c.fillStyle = 'rgba(8,8,8,0.8)'; c.fillRect(bx, by, bw, 100 + Object.keys(b.tally).length * 62);
    c.fillStyle = 'rgba(255,255,255,0.1)'; c.fillRect(bx, by, bw, 2);
    c.font = S.font(34, S.F.bebas); c.fillStyle = '#d8d6cc'; S.spaced(c, `THE VOTE · DAY ${b.day}`, bx + 24, by + 50, 5);
    c.fillStyle = 'rgba(220,220,214,0.4)'; c.fillRect(bx + 24, by + 64, bw - 48, 1);
    const seats = Object.keys(b.tally).sort((x, y) => b.tally[y] - b.tally[x] || (x < y ? -1 : 1));
    seats.forEach((s, i) => {
      const y = by + 120 + i * 62, m = S.castBy[s], n = counts[s] || 0, win = resolved && s === elim;
      c.fillStyle = win ? S.BLOOD : m.color; c.fillRect(bx + 24, y - 30, 5, 40);
      c.font = S.font(34, S.F.bebas); c.fillStyle = win ? '#fff' : '#cfcdc4'; S.spaced(c, s, bx + 42, y, 3);
      // tally marks
      c.strokeStyle = win ? '#ff5a72' : '#e8e6df'; c.lineWidth = 3.5; c.lineCap = 'round';
      for (let j = 0; j < n; j++) { const gx = bx + 130 + (j / 5 | 0) * 74 + (j % 5) * 11; if (j % 5 === 4) { c.beginPath(); c.moveTo(gx - 46, y - 2); c.lineTo(gx + 2, y - 24); c.stroke(); } else { c.beginPath(); c.moveTo(gx, y - 25); c.lineTo(gx, y); c.stroke(); } }
      c.font = S.font(40, S.F.bebas); c.fillStyle = win ? '#ff5a72' : '#e8e6df'; S.spaced(c, String(n), bx + bw - 28, y + 2, 0, 'right');
    });
    c.restore();
    // resolution banner
    E.banner = resolved;
    if (resolved) {
      const a = easeOut4(rk), a2 = smooth(prog(E.t - tm.t, 0.1, 0.6));
      c.save(); c.globalAlpha = a2;
      c.fillStyle = 'rgba(0,0,0,0.78)'; c.fillRect(0, 905, W, 120);
      c.fillStyle = elim ? S.BLOOD : '#cfcdc4'; c.fillRect(0, 905, W, 3);
      c.font = S.font(74, S.F.bebas);
      const txt = elim ? `${elim}  ELIMINATED  ·  ${b.tally[elim]}–${Object.entries(b.tally).filter(([s]) => s !== elim).reduce((a, [, v]) => Math.max(a, v), 0)}` : (b.reason === 'tie' ? 'TIE · NO ELIMINATION' : 'NO ELIMINATION');
      c.fillStyle = '#f1efe6'; c.shadowColor = elim ? 'rgba(179,18,46,0.7)' : 'rgba(255,255,255,0.2)'; c.shadowBlur = 30;
      S.spaced(c, txt, W / 2 + (1 - a) * 60, 988, 10, 'center');
      c.restore();
    }
  };
})();
