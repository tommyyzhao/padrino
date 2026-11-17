// cards.js: logo baking and the "dossier card" every seat is drawn with.
(function () {
  const { clamp, lerp } = S;

  S.roleName = (r) => ({ MAFIA_GOON: 'MAFIA', MAFIA: 'MAFIA', DOCTOR: 'DOCTOR', DETECTIVE: 'DETECTIVE', VILLAGER: 'VILLAGER' }[r] || String(r).replace(/_/g, ' '));
  S.isMafia = (c) => c.faction === 'MAFIA';
  S.seatNo = (seat) => seat; // "P05"

  // Bake each cast logo into a 256px canvas, colour + grayscale (for dead seats).
  S.bakeLogos = async (cast, logos) => {
    S.logo = {};
    for (const c of cast) {
      if (S.logo[c.seat]) continue;
      let svg = logos[c.logo] || '';
      svg = svg.replace(/currentColor/g, c.color)
        .replace(/height="1em"/, 'height="256"').replace(/width="1em"/, 'width="256"')
        .replace(/style="[^"]*"/, '');
      const img = new Image();
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
      await img.decode();
      const col = S.mk(256, 256), cx = col.getContext('2d');
      cx.drawImage(img, 0, 0, 256, 256);
      const gray = S.mk(256, 256), gx = gray.getContext('2d');
      gx.filter = 'grayscale(1) brightness(0.8) contrast(0.9)';
      gx.drawImage(col, 0, 0);
      const white = S.mk(256, 256), wx = white.getContext('2d');
      wx.drawImage(col, 0, 0); wx.globalCompositeOperation = 'source-in'; wx.fillStyle = '#e8e6df'; wx.fillRect(0, 0, 256, 256);
      S.logo[c.seat] = { color: col, gray, white };
    }
  };

  // Photo background: grey studio wall with a height chart. Pre-baked once per size.
  let photoBg = null;
  const getPhotoBg = () => {
    if (photoBg) return photoBg;
    const w = 220, h = 170, c = S.mk(w, h), x = c.getContext('2d');
    const g = x.createLinearGradient(0, 0, 0, h);
    g.addColorStop(0, '#2c2c2b'); g.addColorStop(1, '#161616');
    x.fillStyle = g; x.fillRect(0, 0, w, h);
    const rg = x.createRadialGradient(w / 2, h * 0.45, 5, w / 2, h * 0.45, w * 0.7);
    rg.addColorStop(0, 'rgba(255,255,255,0.14)'); rg.addColorStop(1, 'rgba(0,0,0,0.3)');
    x.fillStyle = rg; x.fillRect(0, 0, w, h);
    x.strokeStyle = 'rgba(255,255,255,0.28)'; x.fillStyle = 'rgba(255,255,255,0.4)'; x.font = '9px "Courier Prime"';
    for (let i = 0; i <= 17; i++) {
      const y = h - 6 - i * 9.4, major = i % 5 === 0;
      x.lineWidth = major ? 1.4 : 0.8;
      x.beginPath(); x.moveTo(0, y); x.lineTo(major ? 20 : 11, y); x.stroke();
      x.beginPath(); x.moveTo(w, y); x.lineTo(w - (major ? 20 : 11), y); x.stroke();
      if (major && i) { x.textAlign = 'left'; x.fillText(String(4 + i / 5 * 0.5 | 0) + "'" + (i % 10 ? '6' : '0'), 24, y + 3); }
    }
    return (photoBg = c);
  };

  // Draw one dossier card centred on (x,y). Base size 260x340 scaled by s.
  // o: { s, rot, dead, role (show role?), flip (0..1 or null), glow (0..1), dim (0..1), seatLabel,
  //      stampAlpha, stampScale, hideRole }
  S.CARD_W = 260; S.CARD_H = 340;
  S.drawCard = (ctx, c, o = {}) => {
    const s = o.s ?? 1, x = o.x ?? 0, y = o.y ?? 0, rot = o.rot ?? 0;
    let showRole = !!o.role;
    let sx = 1;
    if (o.flip != null) { const k = clamp(o.flip); sx = Math.max(0.02, Math.abs(Math.cos(Math.PI * k))); showRole = k >= 0.5; }
    const dead = !!o.dead;
    const W = S.CARD_W, H = S.CARD_H;
    const mafia = S.isMafia(c);
    ctx.save();
    ctx.translate(x, y); ctx.rotate(rot); ctx.scale(s * sx, s);
    // glow when speaking
    const glow = o.glow || 0;
    if (glow > 0.01 && !dead) { ctx.shadowColor = S.hex(c.color, 0.95); ctx.shadowBlur = 24 + glow * 60; }
    else { ctx.shadowColor = 'rgba(0,0,0,0.7)'; ctx.shadowBlur = 24; ctx.shadowOffsetY = 12; }
    ctx.fillStyle = '#000'; S.rr(ctx, -W / 2, -H / 2, W, H, 8); ctx.fill();
    ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.shadowColor = 'transparent';
    ctx.translate(-W / 2, -H / 2);
    ctx.save();
    S.rr(ctx, 0, 0, W, H, 8); ctx.clip();
    // paper
    const pg = ctx.createLinearGradient(0, 0, W, H);
    pg.addColorStop(0, dead ? '#6b6a66' : '#dcd8cc'); pg.addColorStop(1, dead ? '#4a4945' : '#b9b5a8');
    ctx.fillStyle = pg; ctx.fillRect(0, 0, W, H);
    // paper fibres
    const rnd = S.rng(S.strHash(c.seat));
    for (let i = 0; i < 26; i++) { ctx.fillStyle = `rgba(0,0,0,${rnd() * 0.06})`; ctx.fillRect(rnd() * W, rnd() * H, 1 + rnd() * 18, 1); }
    // header
    ctx.fillStyle = dead ? '#222' : '#15140f';
    ctx.font = S.font(11, S.F.courier, 'bold'); ctx.textAlign = 'left';
    S.spaced(ctx, 'PADRINO P.D. · CASE FILE', 20, 28, 1.2);
    ctx.fillRect(20, 36, W - 40, 2);
    // seat number
    ctx.font = S.font(54, S.F.bebas); ctx.textAlign = 'right';
    ctx.fillStyle = dead ? '#222' : '#15140f';
    S.spaced(ctx, c.seat, W - 20, 92, 1, 'right');
    // brand colour tab (the only colour on the card besides the logo)
    ctx.fillStyle = dead ? '#555' : c.color; ctx.fillRect(20, 52, 6, 40);
    ctx.font = S.font(11, S.F.courier, 'bold'); ctx.fillStyle = dead ? '#2a2a2a' : '#3a3830'; ctx.textAlign = 'left';
    S.spaced(ctx, 'SUBJECT', 36, 62, 1.5); S.spaced(ctx, 'AI MODEL', 36, 78, 1.5);
    // photo
    ctx.save(); ctx.translate(20, 102); S.rr(ctx, 0, 0, 220, 156, 2); ctx.clip();
    ctx.drawImage(getPhotoBg(), 0, 0);
    const lg = S.logo[c.seat];
    const lsz = 104;
    if (!dead && glow > 0.01) { const gg = ctx.createRadialGradient(110, 78, 5, 110, 78, 95); gg.addColorStop(0, S.hex(c.color, 0.25 + glow * 0.35)); gg.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = gg; ctx.fillRect(0, 0, 220, 156); }
    const ga0 = ctx.globalAlpha; ctx.globalAlpha = ga0 * (dead ? 0.75 : 1);
    ctx.drawImage(dead ? lg.gray : lg.color, 110 - lsz / 2, 78 - lsz / 2 - 2, lsz, lsz);
    ctx.globalAlpha = ga0;
    if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.3)'; ctx.fillRect(0, 0, 220, 156); }
    ctx.restore();
    ctx.strokeStyle = '#15140f'; ctx.lineWidth = 2; S.rr(ctx, 20, 102, 220, 156, 2); ctx.stroke();
    // name
    ctx.fillStyle = dead ? '#1a1a1a' : '#15140f';
    const fit = S.fit(ctx, c.model_name, S.F.play, 'bold', 218, 60, 28, 19, 1.08, 2);
    ctx.font = S.font(fit.px, S.F.play, 'bold'); ctx.textAlign = 'left';
    const ny = fit.lines.length > 1 ? 284 : 294;
    fit.lines.forEach((ln, i) => ctx.fillText(ln, 20, ny + i * fit.px * fit.lh));
    // lab + role
    ctx.font = S.font(11, S.F.courier, 'bold'); ctx.fillStyle = dead ? '#2a2a2a' : '#3a3830';
    S.spaced(ctx, c.lab.toUpperCase(), 20, 328, 2.2);
        // role strip
    ctx.textAlign = 'right';
    ctx.font = S.font(13, S.F.elite);
    if (showRole && !o.hideRole) {
      ctx.fillStyle = mafia ? S.BLOOD : (dead ? '#111' : '#15140f');
      S.spaced(ctx, S.roleName(c.role), W - 20, 328, 1, 'right');
    } else {
      ctx.fillStyle = '#6a675c'; S.spaced(ctx, 'ROLE: ???', W - 20, 328, 1, 'right');
    }
    ctx.restore(); // clip
    // outer border
    ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.lineWidth = 2; S.rr(ctx, 1, 1, W - 2, H - 2, 8); ctx.stroke();
    if (dead) {
      ctx.fillStyle = 'rgba(0,0,0,0.28)'; S.rr(ctx, 0, 0, W, H, 8); ctx.fill();
    }
    if (o.dim) { ctx.fillStyle = `rgba(0,0,0,${o.dim})`; S.rr(ctx, 0, 0, W, H, 8); ctx.fill(); }
    ctx.restore();
  };

  // Compact seat tag used round the table: big readable name, logo, seat number.
  // o: { x,y,s,rot,dead,flip(0..1|null),role(show role face),glow,dim,tell(audience faction strip) }
  S.TAG_W = 220; S.TAG_H = 196;
  S.drawTag = (ctx, c, o = {}) => {
    const s = o.s ?? 1, W = S.TAG_W, H = S.TAG_H, dead = !!o.dead, mafia = S.isMafia(c);
    let sx = 1, face = !!o.role;
    if (o.flip != null) { const k = clamp(o.flip); sx = Math.max(0.02, Math.abs(Math.cos(Math.PI * k))); face = k >= 0.5; }
    const glow = o.glow || 0;
    ctx.save();
    ctx.translate(o.x ?? 0, o.y ?? 0); ctx.rotate(o.rot ?? 0); ctx.scale(s * sx, s);
    if (glow > 0.01 && !dead) { ctx.shadowColor = S.hex(c.color, 0.95); ctx.shadowBlur = 22 + glow * 50; }
    else { ctx.shadowColor = 'rgba(0,0,0,0.75)'; ctx.shadowBlur = 18; ctx.shadowOffsetY = 9; }
    ctx.fillStyle = '#000'; S.rr(ctx, -W / 2, -H / 2, W, H, 7); ctx.fill();
    ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.shadowColor = 'transparent';
    ctx.translate(-W / 2, -H / 2);
    ctx.save(); S.rr(ctx, 0, 0, W, H, 7); ctx.clip();
    if (face) {
      const bg = ctx.createLinearGradient(0, 0, 0, H);
      bg.addColorStop(0, mafia ? '#3a0a12' : '#232322'); bg.addColorStop(1, mafia ? '#14030a' : '#0c0c0c');
      ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
      ctx.strokeStyle = mafia ? S.BLOOD : '#b8b6ac'; ctx.lineWidth = 3; S.rr(ctx, 8, 8, W - 16, H - 16, 4); ctx.stroke();
      // model name big, role under it: the audience must connect model and role at a glance
      ctx.fillStyle = mafia ? '#e08a96' : '#a8a69c'; ctx.font = S.font(15, S.F.courier, 'bold'); S.spaced(ctx, `${c.seat} · ${c.lab.toUpperCase()}`, W / 2, 34, 2, 'center');
      const nm = c.model_name.toUpperCase(), nf = S.fit(ctx, nm, S.F.bebas, '', W - 52, 74, 46, 24, 1.0, 2);
      ctx.font = S.font(nf.px, S.F.bebas); ctx.fillStyle = '#f1efe6';
      const ny0 = 62 + nf.px * 0.78 - (nf.lines.length - 1) * 0 ;
      nf.lines.forEach((ln, i) => S.spaced(ctx, ln, W / 2, ny0 + i * nf.px * nf.lh, 2, 'center'));
      ctx.fillStyle = mafia ? S.BLOOD : '#b8b6ac'; ctx.fillRect(34, 124, W - 68, 2);
      const role = S.roleName(c.role), fit = S.fit(ctx, role, S.F.bebas, '', W - 28, 60, 54, 30, 1, 1);
      ctx.font = S.font(fit.px, S.F.bebas); ctx.fillStyle = mafia ? '#ff3a56' : '#f1efe6'; S.spaced(ctx, role, W / 2, 128 + fit.px * 0.86, 4, 'center');
    } else {
      const pg = ctx.createLinearGradient(0, 0, W, H);
      pg.addColorStop(0, dead ? '#6b6a66' : '#dcd8cc'); pg.addColorStop(1, dead ? '#4a4945' : '#b9b5a8');
      ctx.fillStyle = pg; ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = dead ? '#222' : '#3a3830'; ctx.font = S.font(12, S.F.courier, 'bold'); S.spaced(ctx, c.lab.toUpperCase(), 14, 24, 2);
      ctx.fillStyle = dead ? '#555' : c.color; ctx.fillRect(14, 31, 40, 4);
      ctx.fillStyle = dead ? '#1a1a1a' : '#15140f'; ctx.font = S.font(46, S.F.bebas); S.spaced(ctx, c.seat, W - 14, 46, 1, 'right');
      // logo window
      ctx.save(); ctx.translate(14, 54); S.rr(ctx, 0, 0, W - 28, 80, 2); ctx.clip();
      ctx.drawImage(getPhotoBg(), 0, 0, W - 28, 80);
      const lg = S.logo[c.seat];
      if (!dead && glow > 0.01) { const gg = ctx.createRadialGradient((W - 28) / 2, 40, 4, (W - 28) / 2, 40, 80); gg.addColorStop(0, S.hex(c.color, 0.25 + glow * 0.35)); gg.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = gg; ctx.fillRect(0, 0, W, 80); }
      const gb = ctx.globalAlpha; ctx.globalAlpha = gb * (dead ? 0.7 : 1); ctx.drawImage(dead ? lg.gray : lg.color, (W - 28) / 2 - 33, 7, 66, 66); ctx.globalAlpha = gb;
      if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.35)'; ctx.fillRect(0, 0, W, 80); }
      ctx.restore();
      ctx.strokeStyle = '#15140f'; ctx.lineWidth = 1.5; S.rr(ctx, 14, 54, W - 28, 80, 2); ctx.stroke();
      // name
      const fit = S.fit(ctx, c.model_name, S.F.play, 'bold', W - 28, 48, 26, 17, 1.05, 2);
      ctx.font = S.font(fit.px, S.F.play, 'bold'); ctx.fillStyle = dead ? '#1a1a1a' : '#15140f'; ctx.textAlign = 'left';
      const ny = fit.lines.length > 1 ? 158 : 170;
      fit.lines.forEach((ln, i) => ctx.fillText(ln, 14, ny + i * fit.px * fit.lh));
      if (dead) { // audience-only tell: faction strip at the foot
        ctx.fillStyle = mafia ? S.BLOOD : '#cfcdc4'; ctx.fillRect(0, H - 7, W, 7);
        ctx.strokeStyle = 'rgba(0,0,0,0.55)'; ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(W - 64, 4); ctx.lineTo(W - 12, 52); ctx.moveTo(W - 12, 4); ctx.lineTo(W - 64, 52); ctx.stroke();
      }
    }
    ctx.restore();
    ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.lineWidth = 2; S.rr(ctx, 1, 1, W - 2, H - 2, 7); ctx.stroke();
    if (dead && !face) { ctx.fillStyle = 'rgba(0,0,0,0.28)'; S.rr(ctx, 0, 0, W, H, 7); ctx.fill(); }
    if (o.dim) { ctx.fillStyle = `rgba(0,0,0,${o.dim})`; S.rr(ctx, 0, 0, W, H, 7); ctx.fill(); }
    ctx.restore();
  };

  // Rubber stamp text with rough ink edge. cx,cy centre; colour css; rot radians.
  S.drawStamp = (ctx, text, cx, cy, size, color, rot, alpha, sub) => {
    if (alpha <= 0.01) return;
    ctx.save();
    ctx.translate(cx, cy); ctx.rotate(rot); ctx.globalAlpha = alpha;
    const ls = size * 0.06, mainF = S.font(size, S.F.bebas), subF = S.font(size * 0.28, S.F.courier, 'bold'), sls = size * 0.05;
    let tw = S.measure(mainF, text, ls);
    if (sub) tw = Math.max(tw, S.measure(subF, sub, sls));
    const mh = size * 0.78, sh = sub ? size * 0.46 : 0, padX = size * 0.3, padY = size * 0.2;
    const th = mh + sh, bw = tw + padX * 2, bh = th + padY * 2, top = -bh / 2;
    ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = Math.max(3, size * 0.07);
    S.rr(ctx, -bw / 2, top, bw, bh, size * 0.08); ctx.stroke();
    ctx.lineWidth = Math.max(1.5, size * 0.025);
    S.rr(ctx, -bw / 2 + size * 0.09, top + size * 0.09, bw - size * 0.18, bh - size * 0.18, size * 0.04); ctx.stroke();
    ctx.textBaseline = 'alphabetic';
    ctx.font = mainF; S.spaced(ctx, text, 0, top + padY + mh * 0.92, ls, 'center');
    if (sub) { ctx.font = subF; S.spaced(ctx, sub, 0, top + padY + mh + sh * 0.68, sls, 'center'); }
    // ink wear: erase specks
    ctx.globalCompositeOperation = 'destination-out';
    const r = S.rng(S.strHash(text) + 5);
    for (let i = 0; i < 70; i++) { ctx.globalAlpha = 0.35 + r() * 0.5; ctx.beginPath(); ctx.arc((r() - 0.5) * bw, (r() - 0.5) * bh, 0.6 + r() * size * 0.03, 0, 6.3); ctx.fill(); }
    ctx.restore();
  };
})();
