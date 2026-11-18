// scenes.js: shared table scene + title / cast / phase / line beats.
(function () {
  const { W, H, clamp, lerp, smooth, easeOut, easeOut4, easeInOut, prog } = S;
  const SC = S.scenes;

  // ---- shared: the table with seven cards --------------------------------
  // o: { blue, deadOverride, hide:Set, flipSeat:{seat,k}, glowSeat, glow, extra(c,pos) }
  // Map table-space points to screen for a placed (shrunk) table; mirrors tableScene's transform.
  S.placeTf = (E, pl) => {
    const k = clamp(E.lt / Math.max(1, E.dur)), seed = S.strHash(E.B.beat.id);
    const z = pl.k * (1 + 0.04 * easeInOut(k));
    const ox = pl.cx + S.n1(E.t * 0.07, seed) * 6, oy = pl.cy + S.n1(E.t * 0.06, seed + 1) * 4;
    return (pt) => ({ x: ox + (pt.x - 960) * z, y: oy + (pt.y - 560) * z, z });
  };

  // The table: world, then atmosphere (lamp pool, blinds, smoke, rain) UNDER the seat tags, so tags stay legible
  // at any corner of the frame. Tags carry their own mood through glow/dim (dim is capped inside drawTag).
  S.tableScene = (c, E, o = {}) => {
    const st = E.state, cast = S.TL.cast;
    const pl = o.place; // { cx, cy, k }: shrink the whole table into a region
    const xf = () => {
      if (pl) {
        const k = clamp(E.lt / Math.max(1, E.dur)), seed = S.strHash(E.B.beat.id);
        const z = pl.k * (1 + 0.04 * easeInOut(k));
        c.translate(pl.cx + S.n1(E.t * 0.07, seed) * 6, pl.cy + S.n1(E.t * 0.06, seed + 1) * 4); c.scale(z, z); c.translate(-960, -560);
      } else S.camera(c, E, { zoom0: o.zoom0 ?? 1.0, zoom1: o.zoom1 ?? 1.04, fx: o.fx, fy: o.fy, pulse: o.pulse });
    };
    c.save(); xf();
    S.World.table(c, E.t, { blue: o.blue });
    c.restore();
    if (pl) S.FX.lamp(c, pl.cx, pl.cy, 880 * pl.k, 520 * pl.k, E.t, o.dark ?? 0.9);
    else S.FX.lamp(c, 960, 560, 880, 520, E.t, o.dark ?? 0.9);
    if (o.blue) { c.fillStyle = 'rgba(30,60,120,0.16)'; c.globalCompositeOperation = 'lighter'; c.fillRect(0, 0, W, H); c.globalCompositeOperation = 'source-over'; }
    S.FX.blinds(c, E.t, (o.blinds ?? 0.35) * 0.7, -0.18);
    S.FX.smoke(c, E.t, (o.smoke ?? 0.2) * 0.8);
    if (o.rain) S.FX.rain(c, E.t, 150, 0.16);
    const rev = S.revealedOf(st);
    c.save(); xf();
    const order = cast.map((m, i) => ({ m, i, p: S.seatPos(i) })).sort((a, b) => a.p.y - b.p.y);
    for (const { m, i, p } of order) {
      if (o.hide && o.hide.has(m.seat)) continue;
      const dead = !!st.dead[m.seat];
      const spk = o.glowSeat === m.seat;
      const flip = o.flip && o.flip[m.seat];
      const jit = S.n1(E.t * 0.4 + i * 9, i) * 0.012;
      S.drawTag(c, m, {
        x: p.x, y: p.y, s: p.s * (spk ? 1.06 : 1), rot: jit + (i % 2 ? 0.02 : -0.02) + (o.rot ? o.rot(m.seat) : 0),
        dead, known: o.knownAll || rev.has(m.seat), glow: spk ? o.glow : 0, flip: flip != null ? flip : null,
        dim: o.dim ? o.dim(m.seat) : 0,
      });
      if (o.after) o.after(c, m, p);
    }
    c.restore();
  };

  S.pairText = (c, txt, x, y, font, color, ls = 0, align = 'left') => { c.font = font; c.fillStyle = color; S.spaced(c, txt, x, y, ls, align); };

  // soft glowing text
  S.glowText = (c, txt, x, y, font, color, glow, ls = 0, align = 'center') => {
    c.save(); c.font = font; c.fillStyle = color; c.shadowColor = glow; c.shadowBlur = 30; S.spaced(c, txt, x, y, ls, align); c.restore();
  };

  // ---- title ----------------------------------------------------------------
  SC.title = (c, E) => {
    const b = E.B.beat, t = E.lt;
    const mk = E.B.marks.find((m) => m.kind === 'title');
    const tt = mk ? E.t - mk.t : t - 1.5;
    c.save();
    S.camera(c, E, { zoom0: 1.0, zoom1: 1.08 });
    S.World.roofs(c, E.t, { parallax: prog(t, 0, E.dur) * 0.7 });
    c.restore();
    // blinds light sweep
    S.FX.blinds(c, E.t, 0.3, -0.25);
    // thunder flash at the title mark
    const th = S.FX.thunder(tt);
    // title lettering
    const cx = W / 2;
    // brand mark, top-left: the series wordmark above the episode title
    const ba = smooth(prog(tt, 0.2, 1.2));
    c.save(); c.globalAlpha = ba * 0.85; c.font = S.font(30, S.F.bebas); c.fillStyle = '#d8d6cc'; S.spaced(c, 'PADRINO', 90, 96, 14);
    c.fillStyle = S.BLOOD; c.beginPath(); c.moveTo(70, 87); c.lineTo(78, 95); c.lineTo(70, 103); c.lineTo(62, 95); c.fill();
    c.fillStyle = 'rgba(216,214,204,0.45)'; c.fillRect(62, 114, 230, 1.5); c.restore();
    // main title: single line if it fits at >=120px, else two lines
    const title = b.title.toUpperCase();
    let fit = S.fit(c, title, S.F.limelight, '', 1640, 300, 170, 120, 1.12, 1);
    if (fit.lines.length > 1) fit = S.fit(c, title, S.F.limelight, '', 1500, 420, 170, 70, 1.12, 2);
    const blockH = fit.lines.length * fit.px * fit.lh;
    const y0 = 560 + fit.px * 0.35 - (fit.lines.length - 1) * fit.px * 0.45;
    const topY = y0 - fit.px * 0.95;
    const kick = (b.kicker || '').toUpperCase();
    const a1 = smooth(prog(tt, -0.2, 0.9));
    if (kick) { c.globalAlpha = a1 * 0.9; c.font = S.font(30, S.F.bebas); c.fillStyle = '#cfcdc4'; S.spaced(c, kick, cx, topY - 58 - (1 - a1) * 14, 14, 'center'); c.globalAlpha = 1; }
    const rw = easeOut4(prog(tt, 0.1, 1.2)) * 360, ry = topY - 32;
    c.fillStyle = 'rgba(220,220,214,0.8)'; c.fillRect(cx - rw - 40, ry, rw, 2); c.fillRect(cx + 40, ry, rw, 2);
    c.fillStyle = S.BLOOD; c.beginPath(); c.moveTo(cx, ry - 10); c.lineTo(cx + 9, ry + 1); c.lineTo(cx, ry + 12); c.lineTo(cx - 9, ry + 1); c.fill();
    const aT = smooth(prog(tt, 0.0, 1.4)), trk = lerp(46, 8, easeOut4(prog(tt, 0, 2.6)));
    c.save();
    c.globalAlpha = aT;
    fit.lines.forEach((ln, i) => {
      const y = y0 + i * fit.px * fit.lh;
      c.font = S.font(fit.px, S.F.limelight);
      const g = c.createLinearGradient(0, y - fit.px, 0, y);
      g.addColorStop(0, '#fbfaf4'); g.addColorStop(0.55, '#d4d2c8'); g.addColorStop(1, '#8c8a82');
      c.fillStyle = g; c.shadowColor = `rgba(255,255,255,${0.3 + th * 0.7})`; c.shadowBlur = 40 + th * 80;
      S.spaced(c, ln, cx, y, trk, 'center');
    });
    c.restore();
    // light sweep across the lettering (text itself is the mask)
    const sw = prog(tt, 1.2, 3.4);
    if (sw > 0 && sw < 1) {
      c.save(); c.globalCompositeOperation = 'lighter'; c.globalAlpha = 0.7 * Math.sin(Math.PI * sw);
      const gx = lerp(-300, W + 300, easeInOut(sw)), g = c.createLinearGradient(gx - 160, 0, gx + 160, 0);
      g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.5, 'rgba(255,255,255,1)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      c.fillStyle = g; c.font = S.font(fit.px, S.F.limelight);
      fit.lines.forEach((ln, i) => S.spaced(c, ln, cx, y0 + i * fit.px * fit.lh, 8, 'center'));
      c.restore();
    }
    // subtitle
    const a3 = smooth(prog(tt, 1.1, 2.3));
    const sub = b.subtitle || '';
    if (sub) {
      c.globalAlpha = a3; const f = S.fit(c, sub, S.F.play, 'italic', 1300, 120, 44, 26, 1.3, 2);
      c.font = S.font(f.px, S.F.play, 'italic'); c.fillStyle = '#c9c7bd';
      const yy = y0 + (fit.lines.length - 1) * fit.px * fit.lh + 92;
      f.lines.forEach((ln, i) => S.spaced(c, ln, cx, yy + i * f.px * f.lh, 2, 'center')); c.globalAlpha = 1;
    }
    S.FX.smoke(c, E.t, 0.25);
    S.FX.rain(c, E.t, 120, 0.15);
    S.FX.flash(c, th * 0.8);
    // fade out at end
    const fo = prog(t, E.dur - 0.8, E.dur);
    if (fo > 0 && E.i > 0) { c.fillStyle = `rgba(0,0,0,${fo * 0.0})`; c.fillRect(0, 0, W, H); }
  };

  // ---- cast line-up -----------------------------------------------------------
  SC.cast = (c, E) => {
    const marks = E.B.marks.filter((m) => m.kind === 'cast_in');
    const cast = S.TL.cast, n = cast.length;
    const sp = 266, x0 = W / 2 - sp * (n - 1) / 2, baseY = 520;
    const slotY = (i) => baseY + (i % 2 ? 18 : -10);
    // who has landed / who is "on" (latest landed)
    const landed = cast.map((m) => { const mk = marks.find((q) => q.seat === m.seat); return mk ? E.t - mk.t : -1; });
    let cur = -1; landed.forEach((ti, i) => { if (ti >= 0) cur = i; });
    // slow push toward the latest card
    const tx = cur >= 0 ? x0 + cur * sp : W / 2;
    const push = 0;
    c.fillStyle = '#0d0d0d'; c.fillRect(0, 0, W, H);
    c.save();
    const zz = 0.985 + 0.03 * prog(E.lt, 0, E.dur);
    c.translate(W / 2, 560); c.scale(zz, zz); c.translate(-W / 2, -560);
    const g = c.createRadialGradient(W / 2, 520, 50, W / 2, 520, 1400); g.addColorStop(0, '#5c5c58'); g.addColorStop(0.6, '#252523'); g.addColorStop(1, '#060606');
    c.fillStyle = g; c.fillRect(-600, -200, W + 1200, H + 400);
    // height-chart wall
    c.strokeStyle = 'rgba(255,255,255,0.1)'; c.fillStyle = 'rgba(255,255,255,0.28)'; c.font = S.font(20, S.F.courier);
    for (let i = 0; i <= 22; i++) {
      const y = 880 - i * 34, mj = i % 5 === 0;
      c.lineWidth = mj ? 2 : 1; c.beginPath(); c.moveTo(-600, y); c.lineTo(mj ? W + 600 : -600, y); c.stroke();
      if (mj) { c.textAlign = 'left'; c.fillText(`${4 + (i / 5 | 0)}'0"`, 30, y - 6); }
    }
    c.fillStyle = 'rgba(0,0,0,0.38)'; c.fillRect(-600, 880, W + 1200, 400);
    // empty slots: outline + silhouette waiting for the suspect
    cast.forEach((m, i) => {
      if (landed[i] >= 0) return;
      const x = x0 + i * sp, y = slotY(i);
      c.save(); c.translate(x, y); c.globalAlpha = 0.55;
      c.strokeStyle = 'rgba(255,255,255,0.18)'; c.lineWidth = 2; c.setLineDash([10, 8]); S.rr(c, -123, -161, 246, 322, 8); c.stroke(); c.setLineDash([]);
      c.fillStyle = 'rgba(0,0,0,0.35)'; c.beginPath(); c.arc(0, -34, 46, 0, 6.3); c.fill(); c.beginPath(); c.ellipse(0, 78, 78, 62, 0, Math.PI, 0); c.fill();
      c.font = S.font(34, S.F.bebas); c.fillStyle = 'rgba(255,255,255,0.28)'; S.spaced(c, m.seat, 0, 140, 6, 'center');
      c.restore();
    });
    let flashK = 0;
    cast.forEach((m, i) => {
      const ti = landed[i]; if (ti < 0) return;
      const e = easeOut4(prog(ti, 0, 0.3));
      const x = x0 + i * sp, y = lerp(-320, slotY(i), e);
      const active = i === cur, nxt = marks.find((q) => q.t > E.t - 0), spk = E.voice && E.voice.narr ? E.voice.level : 0;
      const sc = lerp(1.9, 0.95, e) * (active ? 1 + 0.04 * smooth(prog(ti, 0.3, 1.2)) : 1);
      const lift = active ? -10 * smooth(prog(ti, 0.3, 1.2)) : 0;
      S.drawCard(c, m, { x, y: y + lift, s: sc, rot: lerp((i % 2 ? 1 : -1) * 0.25, (i % 2 ? 0.015 : -0.012), e), dead: false, known: false, glow: active ? 0.35 + spk * 0.5 : 0, dim: active || cur < 0 ? 0 : 0.25 });
      const ap = smooth(prog(ti, 0.3, 0.7));
      if (ap > 0) {
        c.globalAlpha = ap; c.fillStyle = '#e4e0d2'; S.rr(c, x - 113, y + 196, 226, 40, 3); c.fill();
        c.fillStyle = '#15140f'; c.font = S.font(22, S.F.bebas); S.spaced(c, `${m.seat}  ·  ${S.dname(m).toUpperCase()}`, x, y + 224, 3, 'center');
        c.globalAlpha = 1;
      }
      if (ti >= 0.26 && ti < 0.7) flashK = Math.max(flashK, Math.exp(-(ti - 0.26) * 14));
    });
    c.restore();
    c.font = S.font(34, S.F.bebas); c.fillStyle = '#cfcdc4'; S.spaced(c, 'THE USUAL SUSPECTS', 700, 98, 16, 'center');
    c.fillStyle = 'rgba(220,220,214,0.5)'; c.fillRect(400, 116, 600, 2);
    if (flashK > 0.02) { c.fillStyle = `rgba(255,255,255,${flashK * 0.55})`; c.fillRect(0, 0, W, H); }
    S.FX.lamp(c, W / 2, 540, 1300, 620, E.t, 0.55, false);
    S.FX.smoke(c, E.t, 0.14);
  };

  // ---- phase chapter card -------------------------------------------------------
  SC.phase = (c, E) => {
    const b = E.B.beat, t = E.lt, night = b.is_night;
    if (night) {
      c.save(); S.camera(c, E, { zoom0: 1.0, zoom1: 1.06 }); S.World.roofs(c, E.t, { parallax: prog(t, 0, E.dur) * 0.5, moonX: 1500, moonY: 230 }); c.restore();
      c.fillStyle = 'rgba(8,18,40,0.35)'; c.fillRect(0, 0, W, H);
    } else {
      c.fillStyle = '#0e0e0d'; c.fillRect(0, 0, W, H);
      const g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, '#2a2a28'); g.addColorStop(1, '#070707'); c.fillStyle = g; c.fillRect(0, 0, W, H);
      // sun through blinds: bright slats projected on the wall + sun disc
      c.save(); c.globalCompositeOperation = 'screen';
      const sx = 1440, sy = 300, rg = c.createRadialGradient(sx, sy, 20, sx, sy, 900); rg.addColorStop(0, 'rgba(255,250,235,0.85)'); rg.addColorStop(0.2, 'rgba(210,205,190,0.35)'); rg.addColorStop(1, 'rgba(0,0,0,0)');
      c.fillStyle = rg; c.fillRect(0, 0, W, H); c.restore();
      S.FX.blinds(c, E.t * 0.6, 0.8, -0.3);
      S.FX.smoke(c, E.t, 0.16);
      // clock motif
      const cx = 1500, cy = 330, r = 130, a = smooth(prog(t, 0.2, 1.2));
      c.save(); c.globalAlpha = 0.7 * a; c.strokeStyle = '#d8d6cc'; c.lineWidth = 4; c.beginPath(); c.arc(cx, cy, r, 0, 6.3); c.stroke(); c.lineWidth = 2; c.beginPath(); c.arc(cx, cy, r - 12, 0, 6.3); c.stroke();
      for (let i = 0; i < 12; i++) { const an = i * Math.PI / 6; c.lineWidth = i % 3 ? 2 : 5; c.beginPath(); c.moveTo(cx + Math.sin(an) * (r - 14), cy - Math.cos(an) * (r - 14)); c.lineTo(cx + Math.sin(an) * (r - 32), cy - Math.cos(an) * (r - 32)); c.stroke(); }
      const base = (b.day || 1) * 0.9;
      const hr = base + E.t * 0.02, mn = E.t * 0.25;
      c.lineWidth = 8; c.lineCap = 'round'; c.beginPath(); c.moveTo(cx, cy); c.lineTo(cx + Math.sin(hr) * 60, cy - Math.cos(hr) * 60); c.stroke();
      c.lineWidth = 4; c.beginPath(); c.moveTo(cx, cy); c.lineTo(cx + Math.sin(mn) * 94, cy - Math.cos(mn) * 94); c.stroke();
      c.restore();
    }
    // lettering
    const lab = (b.label || '').toUpperCase();
    const parts = lab.split(/\s+/); const top = parts.length > 1 ? parts[0] : '', bot = parts.length > 1 ? parts.slice(1).join(' ') : lab;
    const a = easeOut4(prog(t, 0.15, 1.0)), a2 = smooth(prog(t, 0.5, 1.3));
    const fs = 330;
    c.save(); c.translate(960 - (1 - a) * 80, 650);
    c.globalAlpha = a;
    c.font = S.font(fs, S.F.bebas);
    const tw = Math.min(1500, S.measure(c.font, bot, 14));
    const col = night ? '#cfdcf2' : '#f1efe6';
    c.fillStyle = col; c.shadowColor = night ? 'rgba(120,160,230,0.6)' : 'rgba(255,255,255,0.35)'; c.shadowBlur = 40;
    S.spaced(c, bot, 0, 0, 14, 'center');
    c.shadowBlur = 0;
    if (top) { c.font = S.font(72, S.F.bebas); c.fillStyle = night ? '#9fb3d6' : '#bdbbb1'; c.globalAlpha = a2; S.spaced(c, top, 0, -fs * 0.78, 40, 'center'); }
    c.globalAlpha = a2; c.fillStyle = S.BLOOD; c.fillRect(-tw / 2, 40, tw * a2, 5);
    c.font = S.font(30, S.F.courier, 'bold'); c.fillStyle = '#a8a69c'; S.spaced(c, night ? 'THE LIGHTS GO OUT' : 'THE TOWN WAKES', 0, 96, 12, 'center');
    c.restore();
    if (night) { S.FX.rain(c, E.t, 200, 0.25, 0.25, 1500); S.FX.smoke(c, E.t, 0.18); }
  };
})();
