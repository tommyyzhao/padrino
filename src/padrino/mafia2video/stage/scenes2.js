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
    if (opts.after) opts.after(c, tw, f, x, y, lh);
    return { px: f.px, ...tw };
  };
  S.typeText = typeText;

  const nameTag = (c, m, x, y, dark, big, opts = {}) => {
    const lg = S.logo[m.seat];
    const sz = big ? 54 : 40;
    c.drawImage(dark ? lg.white : lg.color, x, y - sz * 0.8, sz, sz);
    c.font = S.font(big ? 40 : 30, S.F.bebas); c.fillStyle = dark ? '#e8e6df' : '#15140f'; c.textAlign = 'left';
    S.spaced(c, S.dname(m).toUpperCase(), x + sz + 16, y - sz * 0.05 - (big ? 0 : 2), 3);
    const w = S.measure(c.font, S.dname(m).toUpperCase(), 3);
    c.font = S.font(big ? 22 : 18, S.F.courier, 'bold'); c.fillStyle = dark ? '#a9a79d' : '#5a5850';
    const subTxt = `${m.seat}  ·  ${m.name ? m.model_name.toUpperCase() : m.lab.toUpperCase()}`;
    S.spaced(c, subTxt, x + sz + 16, y + sz * 0.38, 3);
    const w2 = S.measure(c.font, subTxt, 3);
    // team + role pill, always beside the name: the viewer never has to look away to know who is speaking
    S.rolePill(c, m, x + sz + 16 + Math.max(w, w2) + 44, y - sz * 0.8 + (big ? 4 : 2), big ? 46 : 38, { hatch: opts.hatch });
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

    if (chan === 'public' || chan === 'defense') {
      const dead = !!E.state.dead[b.seat];
      S.tableScene(c, E, { glowSeat: b.seat, glow: level, place: { cx: lerp(960, 1240, tin), cy: lerp(480, 340, tin), k: lerp(0.9, 0.72, tin) }, dim: (s) => (s === b.seat ? 0 : 0.35 * tin), dark: 0.88 });
      // speaker card in the left column (clear of the table)
      const cx = 250, cy = 345 + (1 - tin) * 40;
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x: cx, y: cy, s: 1.0 + level * 0.025, rot: -0.025, dead, known: S.revealedOf(E.state).has(b.seat), glow: level });
      if (chan === 'defense') S.drawPlacard(c, cx, cy + 205, 'THE DEFENSE', smooth(prog(tin, 0.9, 1)), S.C.TWINE);
      c.restore();
      // lower third: height reserved for the whole text so it never jumps while typing
      const px = 60, pw = 1800, nl = Math.min(4, S.fit(c, text, S.F.courier, '', pw - 130, 4 * 38 * 1.36, 38, 24, 1.36, 4).lines.length), ph = 150 + nl * 38 * 1.36 + 26, py = 1010 - ph;
      c.save(); c.globalAlpha = tin; c.translate(0, (1 - tin) * 30);
      c.fillStyle = 'rgba(6,6,6,0.86)'; c.fillRect(px, py, pw, ph);
      c.fillStyle = m.color; c.fillRect(px, py, 6, ph);
      c.fillStyle = 'rgba(255,255,255,0.08)'; c.fillRect(px, py, pw, 2);
      nameTag(c, m, px + 40, py + 62, true, false, { hatch: !S.revealedOf(E.state).has(b.seat) });
      // team stripe on the lower third replaces the brand stripe; brand stays on the name rule below
      c.fillStyle = S.isMafia(m) ? S.C.MAFIA : S.C.TOWN; c.fillRect(px + 6, py, 10, ph);
      c.fillStyle = S.hex(m.color, 0.9); c.fillRect(px + 40, py + 88, 80 + level * 120, 2);
      const r = typeText(c, text, S.F.courier, '', '#f0eee6', px + 40, py + 150, pw - 130, 4, 38, 24, 1.36, nFrac, { caret: '#f0eee6', t: E.t });
      if (r.pageCount > 1) { c.font = S.font(16, S.F.courier, 'bold'); c.fillStyle = '#8f8d84'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, px + pw - 28, py + ph - 18, 2, 'right'); }
      c.restore();
    } else if (chan === 'mafia') {
      S.World.backroom(c, E.t);
      const cx = 290, cy = 420 + (1 - tin) * 40;
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x: cx, y: cy, s: 1.0 + level * 0.02, rot: 0.03, known: S.revealedOf(E.state).has(b.seat), glow: level * 0.6 });
      c.fillStyle = 'rgba(179,18,46,0.35)'; c.globalCompositeOperation = 'multiply'; S.rr(c, cx - 130, cy - 170, 260, 340, 8); c.fill();
      c.restore();
      // transcript sheet
      const pw = 1280, nl = Math.min(6, S.fit(c, text, S.F.elite, '', pw - 100, 6 * 40 * 1.45, 40, 26, 1.45, 6).lines.length), ph = 320 + nl * 40 * 1.45 + 40, px = 520, py = 250;
      c.save(); c.globalAlpha = tin; c.translate(px + pw / 2, py + ph / 2); c.rotate(0.004); c.translate(-pw / 2, -ph / 2);
      c.shadowColor = 'rgba(0,0,0,0.8)'; c.shadowBlur = 40; c.shadowOffsetY = 16;
      c.fillStyle = '#17090b'; c.fillRect(0, 0, pw, ph); c.shadowBlur = 0; c.shadowOffsetY = 0;
      c.strokeStyle = 'rgba(179,18,46,0.7)'; c.lineWidth = 2; c.strokeRect(14, 14, pw - 28, ph - 28);
      c.font = S.font(30, S.F.elite); c.fillStyle = '#e0a0a6'; S.spaced(c, `INTERCEPT TRANSCRIPT · ${S.phaseNice(b.phase)}${b.seq != null ? ' · EVENT ' + b.seq : ''}`, 44, 200, 3);
      c.fillStyle = 'rgba(179,18,46,0.6)'; c.fillRect(44, 218, pw - 88, 2);
      nameTag(c, m, 44, 286, true, true, { hatch: !S.revealedOf(E.state).has(b.seat) });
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
      S.drawCard(c, m, { x: cx, y: cy, s: 0.88 + level * 0.015, rot: -0.04, dead: !!E.state.dead[b.seat], known: S.revealedOf(E.state).has(b.seat), glow: level * 0.5 });
      c.restore();
      // older pages peeking out underneath: this is one of many notes
      [[-0.05, 16, 22, '#bdb9a9'], [-0.015, 8, 10, '#c9c5b5']].forEach(([rr, dx, dy, col]) => { c.save(); c.globalAlpha = tin; c.translate(520 + 625 + dx, 150 + 160 + dy); c.rotate(rr); c.fillStyle = col; c.fillRect(-625, -140, 1250, 300); c.restore(); });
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
      c.font = S.font(26, S.F.courier, 'bold'); c.fillStyle = '#5a564a'; S.spaced(c, `INNER NOTES · ${S.dname(m)} · ${S.phaseNice(b.phase)}`.toUpperCase(), 124, 100, 2);
      c.fillStyle = m.color; c.fillRect(124, 114, 140, 4);
      S.rolePill(c, m, pw - 250, 62, 44, { hatch: !S.revealedOf(E.state).has(b.seat) });
      // masking tape: this was never said aloud
      c.save(); c.translate(pw - 140, 150); c.rotate(0.04); c.fillStyle = 'rgba(205,190,120,0.9)'; c.fillRect(-110, -18, 220, 36);
      c.font = S.font(22, S.F.courier, 'bold'); c.fillStyle = '#4a3f18'; S.spaced(c, 'NEVER SAID ALOUD', 0, 7, 2, 'center'); c.restore();
      // coffee ring + pen: the desk is lived in
      c.save(); c.strokeStyle = 'rgba(110,70,30,0.22)'; c.lineWidth = 7; c.beginPath(); c.arc(pw - 120, ph - 90, 46, 0.4, 5.6); c.stroke(); c.restore();
      const r = typeText(c, text, S.F.hand, '', '#1c2a44', 124, 214, pw - 190, 8, 56, 40, 1.1, nFrac, { jitter: true, after: S.mentionMarks });
      if (r.pageCount > 1) { c.font = S.font(30, S.F.hand); c.fillStyle = '#5a564a'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, pw - 40, ph - 26, 2, 'right'); }
      c.restore();
    }
    // scene finish: slight dark corners handled globally
  };

  // ---- vote --------------------------------------------------------------------------
  // Direction is carried four ways: voter chip at the tail, tapered twine, arrowhead at the target,
  // and a pulse running tail -> head. Votes pile up as voter chips under the target.
  const seatTop = S.seatTop = (tr, zoom, seat) => { const sp = S.seatPos(seatIdx(seat)), p = tr(sp); return { x: p.x, y: p.y - sp.top * zoom - 4, bot: p.y + sp.top * zoom * 1.06, s: sp.s * zoom }; };

  S.ballotBoard = (c, E, o) => { // o: { title, rows:[{seat,n,voters,win}], abst:[seats], resolved, x, y }
    const bx = o.x ?? 40, by = o.y ?? 92, bw = 400, rowH = 66, rows = o.rows, nab = o.abst.length;
    const H0 = 96 + rows.length * rowH + (nab ? rowH : 0) + 14;
    const aT = smooth(prog(E.lt, 0.2, 0.8));
    c.save(); c.globalAlpha = aT; c.translate(-(1 - aT) * 40, 0);
    S.box(c, 'overlay', bx, by, bw, H0);
    c.fillStyle = 'rgba(8,8,8,0.84)'; c.fillRect(bx, by, bw, H0);
    c.fillStyle = 'rgba(255,255,255,0.1)'; c.fillRect(bx, by, bw, 2);
    c.font = S.font(34, S.F.bebas); c.fillStyle = '#d8d6cc'; S.spaced(c, o.title, bx + 22, by + 46, 5);
    c.fillStyle = 'rgba(220,220,214,0.4)'; c.fillRect(bx + 22, by + 60, bw - 44, 1);
    rows.forEach((r, i) => {
      const y = by + 96 + i * rowH, m = S.castBy[r.seat];
      S.drawBadge(c, m, bx + 40, y - 10, 15, {});
      const nmT = S.dname(m).toUpperCase(); let nfs = 26;
      while (nfs > 17 && S.measure(S.font(nfs, S.F.bebas), nmT, 1.5) > 150) nfs -= 1;
      c.font = S.font(nfs, S.F.bebas); c.fillStyle = r.win ? '#fff' : '#cfcdc4'; c.textAlign = 'left'; S.spaced(c, nmT, bx + 66, y, 1.5);
      r.voters.forEach((v, j) => S.drawChip(c, S.castBy[v], bx + 246 + j * 21, y - 10, 11));
      c.font = S.font(44, S.F.bebas); c.fillStyle = r.win ? S.C.TWINE : '#e8e6df'; S.spaced(c, String(r.n), bx + bw - 24, y + 4, 0, 'right');
      if (r.win) { c.strokeStyle = S.C.TWINE; c.lineWidth = 2; c.strokeRect(bx + 8, y - 40, bw - 16, rowH - 8); }
    });
    if (nab) {
      const y = by + 96 + rows.length * rowH;
      c.setLineDash([6, 5]); c.strokeStyle = 'rgba(220,214,200,0.6)'; c.lineWidth = 1.5; c.strokeRect(bx + 8, y - 40, bw - 16, rowH - 8); c.setLineDash([]);
      c.font = S.font(28, S.F.bebas); c.fillStyle = '#bdbbb1'; c.textAlign = 'left'; S.spaced(c, 'ABSTAIN', bx + 26, y, 3);
      o.abst.forEach((v, j) => S.drawChip(c, S.castBy[v], bx + 246 + j * 21, y - 10, 11));
    }
    c.restore();
  };

  // the ABSTAIN tag: a dashed ticket on the voter's card with a struck-through circle
  S.drawAbstain = (c, x, y, a) => {
    const ab = easeOut4(a); if (ab <= 0.01) return;
    c.save(); c.globalAlpha = ab; c.translate(x, y - (1 - ab) * 18);
    S.box(c, 'overlay', -86, -22, 172, 44);
    c.fillStyle = 'rgba(8,8,8,0.92)'; S.rr(c, -86, -22, 172, 44, 6); c.fill();
    c.strokeStyle = '#d9d5c9'; c.lineWidth = 2; c.setLineDash([7, 5]); S.rr(c, -86, -22, 172, 44, 6); c.stroke(); c.setLineDash([]);
    c.beginPath(); c.arc(-58, 0, 12, 0, 6.3); c.moveTo(-66, 8); c.lineTo(-50, -8); c.stroke();
    c.font = S.font(30, S.F.bebas); c.fillStyle = '#f1efe6'; S.spaced(c, 'ABSTAIN', 30, 10, 3, 'center');
    c.restore();
  };

  // Shared by the day vote and the nominations. cfg: { kinds, title, elim, tally, tallyAt?, bannerText(elim,rest,b), tag }
  const ballotScene = (c, E, cfg) => {
    const b = E.B.beat, marks = E.B.marks;
    const vm = marks.filter((m) => cfg.kinds.includes(m.kind)), tm = marks.find((m) => m.kind === 'tally') || (vm.length ? { t: Math.max(...vm.map((m) => m.t)) + 0.9 } : null);
    const landed = vm.filter((m) => E.t >= m.t);
    const counts = {}, voters = {};
    landed.forEach((m) => { if (m.target) { counts[m.target] = (counts[m.target] || 0) + 1; (voters[m.target] = voters[m.target] || []).push(m.seat); } });
    const resolved = tm && E.t >= tm.t, rk = tm ? prog(E.t - tm.t, 0, 0.5) : 0;
    const elim = cfg.elim, last = landed[landed.length - 1];
    const PL = { cx: 1130, cy: 440, k: 0.8 }; // table shifted right: the tally board owns the top-left
    S.tableScene(c, E, {
      place: PL, dark: 0.82,
      glowSeat: last && E.t - last.t < 0.5 ? last.seat : null, glow: last ? Math.max(0, 1 - (E.t - last.t) / 0.5) * 0.8 : 0,
      dim: (s) => (resolved && elim && s !== elim ? 0.45 : 0),
    });
    const ptf = S.placeTf(E, PL), zoom = ptf({ x: 960, y: 560 }).z;
    const win = resolved ? elim : null;
    c.save();
    // pass 1: twine (so every chip and tag sits on top of every string)
    for (const m of vm) {
      const ti = E.t - m.t; if (ti < -0.1 || !m.target) continue;
      const a = seatTop(ptf, zoom, m.seat), bb = seatTop(ptf, zoom, m.target), vi = seatIdx(m.seat);
      const kk = easeOut(prog(ti, 0, 0.55)), hot = win && m.target === win, dim = win && m.target !== win;
      S.World.vote(c, a, bb, kk, { sag: 30 + (counts[m.target] || 1) * 7 + S.h2(vi, 2) * 22, wob: E.t * 2 + vi, tl: ti - 0.55, phase: S.h2(vi, 6), hot, alpha: dim ? 0.38 : 1 });
    }
    // pass 2: voter chips at the tail, abstain tags, pile-up under each target
    for (const m of vm) {
      const ti = E.t - m.t; if (ti < -0.1) continue;
      const a = seatTop(ptf, zoom, m.seat);
      S.drawChip(c, S.castBy[m.seat], a.x, a.y, 17 * Math.max(0.9, zoom), { a: smooth(prog(ti, -0.1, 0.15)) });
      if (!m.target) S.drawAbstain(c, a.x, a.bot + 36, prog(ti, 0, 0.3));
    }
    Object.keys(voters).forEach((tg) => {
      const bb = seatTop(ptf, zoom, tg), arr = voters[tg];
      arr.forEach((v, j) => {
        const mk = landed.find((q) => q.seat === v), ti = E.t - mk.t - 0.5, g = S.easeOutBack(prog(ti, 0, 0.3)); if (g <= 0) return;
        const r = 15 * g, x = bb.x + (j - (arr.length - 1) / 2) * 30, y = bb.bot + 18;
        S.drawChip(c, S.castBy[v], x, y, r);
      });
      if (arr.length > 1) { c.font = S.font(40, S.F.bebas); c.fillStyle = tg === win ? S.C.TWINE : '#f1efe6'; c.shadowColor = '#000'; c.shadowBlur = 10; S.spaced(c, `×${arr.length}`, bb.x + arr.length * 15 + 12, bb.bot + 31, 2, 'left'); c.shadowBlur = 0; }
    });
    c.restore();
    const tallyOf = cfg.tally, seats = Object.keys(tallyOf).sort((x, y) => tallyOf[y] - tallyOf[x] || (x < y ? -1 : 1));
    S.ballotBoard(c, E, {
      title: cfg.title,
      rows: seats.map((s) => ({ seat: s, n: counts[s] || 0, voters: voters[s] || [], win: resolved && s === elim })),
      abst: landed.filter((m) => !m.target).map((m) => m.seat), resolved,
    });
    E.banner = resolved;
    if (resolved) {
      const a = easeOut4(rk), a2 = smooth(prog(E.t - tm.t, 0.1, 0.6));
      c.save(); c.globalAlpha = a2;
      S.box(c, 'overlay', 0, 905, W, 120);
      c.fillStyle = 'rgba(0,0,0,0.78)'; c.fillRect(0, 905, W, 120);
      c.fillStyle = elim ? S.C.TWINE : '#cfcdc4'; c.fillRect(0, 905, W, 3);
      c.font = S.font(74, S.F.bebas);
      const rest = Object.entries(tallyOf).filter(([s]) => s !== elim).reduce((a, [, v]) => Math.max(a, v), 0);
      const txt = cfg.bannerText(elim, rest, b);
      c.fillStyle = '#f1efe6'; c.shadowColor = elim ? 'rgba(236,213,138,0.55)' : 'rgba(255,255,255,0.2)'; c.shadowBlur = 30;
      S.spaced(c, txt, W / 2 + (1 - a) * 60, 988, 10, 'center');
      c.restore();
    }
  };

  SC.vote = (c, E) => {
    const b = E.B.beat;
    ballotScene(c, E, {
      kinds: ['vote', 'abstain'], title: `THE VOTE · DAY ${b.day}`, elim: b.eliminated, tally: b.tally || {},
      bannerText: (elim, rest) => (elim ? `${S.dname(S.castBy[elim]).toUpperCase()}  ELIMINATED  ·  ${(b.tally || {})[elim]}–${rest}` : (b.reason === 'tie' ? 'TIE · NO ELIMINATION' : 'NO ELIMINATION')),
    });
  };

  // Nominations: same grammar as the vote. A day nobody reached the bar on gets a NO TRIAL card.
  SC.nomination = (c, E) => {
    const b = E.B.beat;
    if (b.nominee) {
      ballotScene(c, E, {
        kinds: ['nominate'], title: `NOMINATIONS · DAY ${b.day}`, elim: b.nominee, tally: b.tally || {},
        bannerText: (elim) => `${S.dname(S.castBy[elim]).toUpperCase()}  GOES ON TRIAL  ·  ${(b.tally || {})[elim] || 0} NOMINATIONS`,
      });
      return;
    }
    S.tableScene(c, E, { place: { cx: 960, cy: 470, k: 0.86 }, dark: 0.86, dim: () => 0.12 });
    const k = S.slam(prog(E.lt, 0.2, 0.55)), a = Math.min(1, prog(E.lt, 0.2, 0.4) * 3);
    c.save(); c.globalAlpha = 0.8 * a; c.translate(W / 2, 470); c.rotate(-0.04); c.fillStyle = '#05060a'; S.rr(c, -420, -130, 840, 260, 12); c.fill(); c.restore();
    c.save(); c.translate(W / 2, 470); c.scale(k, k); c.translate(-W / 2, -470);
    S.drawStamp(c, 'NO TRIAL TODAY', W / 2, 470, 120, '#d9d5c9', -0.04, a, 'NOBODY REACHED THE BAR');
    c.restore();
    S.drawPlacard(c, 960, 60, `${S.phaseNice(b.phase)} · NOMINATIONS`, smooth(prog(E.lt, 0, 0.5)), S.C.TWINE, 30);
  };
})();
