// cards.js: logo baking and the "dossier card" every seat is drawn with.
(function () {
  const { clamp, lerp } = S;

  S.roleName = (r) => S.roleLabel(r);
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

  // ---- team palettes. Team = shape + paper + band word; never the brand colour. ---------------
  const pal = (mafia, dead) => {
    const C = S.C;
    if (dead) return mafia
      ? { band: '#5c1722', p0: '#3c2022', p1: '#2a1618', ink: '#150a0b', txt: '#fff0ec', sub: '#e6c8c4', strip: '#2a1215', rule: '#8a3a44', roleTxt: '#fff0ec' }
      : { band: '#3a4856', p0: '#3a3d40', p1: '#2a2c2e', ink: '#101010', txt: '#f6f5f0', sub: '#d8d6cf', strip: '#2a2d30', rule: '#6a7480', roleTxt: '#f6f5f0' };
    return mafia
      ? { band: '#c41a35', p0: '#a8162c', p1: '#6a0c1a', ink: '#230409', txt: '#fff1e6', sub: '#f6cfc9', strip: '#3d0710', rule: '#ffb4a8', roleTxt: '#fff4ea' }
      : { band: C.TOWN, p0: '#d8dde0', p1: '#b3bcc3', ink: '#15140f', txt: '#15140f', sub: '#2a3640', strip: '#243a4d', rule: C.TOWN, roleTxt: '#f3ece0' };
  };
  // overlay factor on every colour of a card: its own dim (capped so text stays readable), the dead wash, the scene dim
  const DIM_CAP = 0.18;
  const lightFactor = (dim, dead) => (1 - Math.min(dim || 0, DIM_CAP)) * (dead ? 0.88 : 1) * (1 - (S.sceneDim || 0));
  const auditCard = (kind, c, P, dim, dead, namePx, rolePx, sc) => {
    if (!S.audit) return;
    const f = lightFactor(dim, dead);
    S.audit.tags.push({
      kind, seat: c.seat, namePx: namePx * sc, rolePx: rolePx * sc,
      nameCR: Math.min(S.cr(P.txt, P.p0, f), S.cr(P.txt, P.p1, f)), roleCR: S.cr(P.roleTxt, P.strip, f),
    });
  };

  // Team band across the top. Hatched = only the viewer knows; solid = the table has learned it.
  const drawBand = (ctx, c, x, y, w, h, known, dead, label, seatTxt, fs, seatFs) => {
    const P = pal(S.isMafia(c), dead);
    ctx.fillStyle = P.band; ctx.fillRect(x, y, w, h);
    if (!known) S.hatch(ctx, x, y, w, h, 'rgba(0,0,0,0.38)', fs * 0.42, fs * 0.17);
    ctx.textAlign = 'left';
    ctx.font = S.font(seatFs, S.F.bebas); const avail = w - 40 - S.measure(ctx.font, seatTxt, 1);
    while (fs > 16 && S.measure(S.font(fs, S.F.bebas), label, fs * 0.16) > avail) fs -= 1;
    ctx.font = S.font(fs, S.F.bebas);
    ctx.lineJoin = 'round'; ctx.lineWidth = fs * 0.22; ctx.strokeStyle = P.band;
    const by = y + h / 2 + fs * 0.34;
    S.strokeSpaced(ctx, label, x + 14, by, fs * 0.16); ctx.fillStyle = dead ? '#cfcac2' : S.C.CREAM; S.spaced(ctx, label, x + 14, by, fs * 0.16);
    ctx.font = S.font(seatFs, S.F.bebas); const sy = y + h / 2 + seatFs * 0.34;
    S.strokeSpaced(ctx, seatTxt, x + w - 12, sy, 1, 'right'); S.spaced(ctx, seatTxt, x + w - 12, sy, 1, 'right');
  };

  // frame: Mafia = angular double-ruled poster frame, Town = single rounded rule
  const drawFrame = (ctx, c, W, H, dead, rad, cut) => {
    const mafia = S.isMafia(c), P = pal(mafia, dead);
    ctx.strokeStyle = P.rule; ctx.lineWidth = mafia ? 3 : 2.5; S.shapePath(ctx, 5, 5, W - 10, H - 10, mafia, rad - 2, cut - 4); ctx.stroke();
    if (mafia) { ctx.lineWidth = 1.4; S.shapePath(ctx, 10, 10, W - 20, H - 20, true, rad - 3, cut - 7); ctx.stroke(); }
  };

  // Draw one dossier card centred on (x,y). Base size 260x340 scaled by s.
  // o: { s, rot, dead, known (table knows the role), flip (0..1: squash; known flips at 0.5), glow, dim }
  S.CARD_W = 260; S.CARD_H = 340;
  S.drawCard = (ctx, c, o = {}) => {
    const s = o.s ?? 1, x = o.x ?? 0, y = o.y ?? 0, rot = o.rot ?? 0;
    let known = !!o.known, sx = 1;
    if (o.flip != null) { const k = clamp(o.flip); sx = Math.max(0.02, Math.abs(Math.cos(Math.PI * k))); known = k >= 0.5; }
    if (o.lockKnown != null) known = o.lockKnown;
    const dead = !!o.dead, W = S.CARD_W, H = S.CARD_H, mafia = S.isMafia(c), P = pal(mafia, dead);
    ctx.save();
    ctx.translate(x, y); ctx.rotate(rot); ctx.scale(s * sx, s);
    const glow = o.glow || 0;
    if (glow > 0.01 && !dead) { ctx.shadowColor = S.hex(c.color, 0.95); ctx.shadowBlur = 24 + glow * 60; }
    else { ctx.shadowColor = 'rgba(0,0,0,0.7)'; ctx.shadowBlur = 24; ctx.shadowOffsetY = 12; }
    ctx.fillStyle = '#000'; S.shapePath(ctx, -W / 2, -H / 2, W, H, mafia, 8, 18); ctx.fill();
    ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.shadowColor = 'transparent';
    ctx.translate(-W / 2, -H / 2);
    ctx.save(); S.shapePath(ctx, 0, 0, W, H, mafia, 8, 18); ctx.clip();
    const pg = ctx.createLinearGradient(0, 0, W, H); pg.addColorStop(0, P.p0); pg.addColorStop(1, P.p1);
    ctx.fillStyle = pg; ctx.fillRect(0, 0, W, H);
    const rnd = S.rng(S.strHash(c.seat));
    for (let i = 0; i < 26; i++) { ctx.fillStyle = `rgba(0,0,0,${rnd() * 0.06})`; ctx.fillRect(rnd() * W, rnd() * H, 1 + rnd() * 18, 1); }
    drawBand(ctx, c, 0, 0, W, 46, known, dead, mafia ? 'WANTED · MAFIA' : 'CASE FILE · TOWN', c.seat, 30, 40);
    // photo window
    ctx.save(); ctx.translate(20, 58); S.rr(ctx, 0, 0, 220, 138, 2); ctx.clip();
    ctx.drawImage(getPhotoBg(), 0, 0, 220, 138);
    const lg = S.logo[c.seat], lsz = 96;
    if (!dead && glow > 0.01) { const gg = ctx.createRadialGradient(110, 69, 5, 110, 69, 95); gg.addColorStop(0, S.hex(c.color, 0.25 + glow * 0.35)); gg.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = gg; ctx.fillRect(0, 0, 220, 138); }
    const ga0 = ctx.globalAlpha; ctx.globalAlpha = ga0 * (dead ? 0.75 : 1);
    ctx.drawImage(dead ? lg.gray : lg.color, 110 - lsz / 2, 69 - lsz / 2, lsz, lsz);
    ctx.globalAlpha = ga0;
    ctx.fillStyle = dead ? '#555' : c.color; ctx.fillRect(0, 0, 6, 138);
    if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.3)'; ctx.fillRect(0, 0, 220, 138); }
    ctx.restore();
    S.drawRank(ctx, c.seat, 222, 176, 1.25, dead);
    ctx.strokeStyle = P.ink; ctx.lineWidth = 2; S.rr(ctx, 20, 58, 220, 138, 2); ctx.stroke();
    // role strip: pictogram badge + word (team shape + role icon + word = three redundant channels)
    ctx.fillStyle = P.strip; ctx.fillRect(0, 204, W, 50);
    ctx.fillStyle = P.ink; ctx.fillRect(0, 204, W, 2); ctx.fillRect(0, 252, W, 2);
    ctx.font = S.font(40, S.F.bebas); ctx.fillStyle = P.roleTxt;
    ctx.lineJoin = 'round'; ctx.lineWidth = 5; ctx.strokeStyle = P.ink;
    const rl = S.roleLabel(c.role);
    S.strokeSpaced(ctx, rl, 76, 242, 3); S.spaced(ctx, rl, 76, 242, 3);
    // name: reporting name headline, model underneath
    ctx.fillStyle = P.txt;
    const fit = S.fit(ctx, S.dname(c), S.F.play, 'bold', 224, 54, 28, 24, 1.04, 2);
    ctx.font = S.font(fit.px, S.F.play, 'bold'); ctx.textAlign = 'left';
    const ny = fit.lines.length > 1 ? 282 : 292;
    fit.lines.forEach((ln, i) => ctx.fillText(ln, 18, ny + i * fit.px * fit.lh));
    if (ctx.globalAlpha > 0.9 && sx > 0.9) auditCard('card', c, P, o.dim, dead, fit.px, 40, S.scaleOf(ctx));
    ctx.font = S.font(15, S.F.courier, 'bold'); ctx.fillStyle = P.sub;
    let sub = (c.name ? `${c.model_name} · ${c.lab}` : c.lab).toUpperCase();
    if (S.measure(ctx.font, sub, 1) > 224) sub = (c.name ? c.model_name : c.lab).toUpperCase();
    while (sub.length > 4 && S.measure(ctx.font, sub, 1) > 224) sub = sub.slice(0, -2);
    S.spaced(ctx, sub, 18, 332, 1);
    ctx.restore(); // clip
    S.drawBadge(ctx, c, 38, 229, 27, { dead });
    drawFrame(ctx, c, W, H, dead, 8, 18);
    ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.lineWidth = 2; S.shapePath(ctx, 1, 1, W - 2, H - 2, mafia, 8, 18); ctx.stroke();
    if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.12)'; S.shapePath(ctx, 0, 0, W, H, mafia, 8, 18); ctx.fill(); }
    if (o.dim) { ctx.fillStyle = `rgba(0,0,0,${Math.min(o.dim, DIM_CAP)})`; S.shapePath(ctx, 0, 0, W, H, mafia, 8, 18); ctx.fill(); }
    S.box(ctx, 'card', 0, 0, W, H); S.box(ctx, 'cardtext', 0, 0, W, 46); S.box(ctx, 'cardtext', 0, 204, W, 136);
    ctx.restore();
  };

  // Compact seat tag used round the table.
  // o: { x,y,s,rot,dead,known,flip(0..1|null: squash, known flips at 0.5),glow,dim }
  S.TAG_W = 220; S.TAG_H = 224;
  S.drawTag = (ctx, c, o = {}) => {
    const s = o.s ?? 1, W = S.TAG_W, H = S.TAG_H, dead = !!o.dead, mafia = S.isMafia(c), P = pal(mafia, dead);
    let sx = 1, known = !!o.known;
    if (o.flip != null) { const k = clamp(o.flip); sx = Math.max(0.02, Math.abs(Math.cos(Math.PI * k))); known = k >= 0.5; }
    const glow = o.glow || 0;
    ctx.save();
    ctx.translate(o.x ?? 0, o.y ?? 0); ctx.rotate(o.rot ?? 0); ctx.scale(s * sx, s);
    if (glow > 0.01 && !dead) { ctx.shadowColor = S.hex(c.color, 0.95); ctx.shadowBlur = 22 + glow * 50; }
    else { ctx.shadowColor = 'rgba(0,0,0,0.75)'; ctx.shadowBlur = 18; ctx.shadowOffsetY = 9; }
    ctx.fillStyle = '#000'; S.shapePath(ctx, -W / 2, -H / 2, W, H, mafia, 7, 14); ctx.fill();
    ctx.shadowBlur = 0; ctx.shadowOffsetY = 0; ctx.shadowColor = 'transparent';
    ctx.translate(-W / 2, -H / 2);
    ctx.save(); S.shapePath(ctx, 0, 0, W, H, mafia, 7, 14); ctx.clip();
    const pg = ctx.createLinearGradient(0, 0, W, H); pg.addColorStop(0, P.p0); pg.addColorStop(1, P.p1);
    ctx.fillStyle = pg; ctx.fillRect(0, 0, W, H);
    drawBand(ctx, c, 0, 0, W, 34, known, dead, mafia ? 'MAFIA' : 'TOWN', c.seat, 27, 30);
    // logo window with the lab name beside it (brand lives here and only here)
    ctx.save(); ctx.translate(14, 40); S.rr(ctx, 0, 0, W - 28, 54, 2); ctx.clip();
    ctx.drawImage(getPhotoBg(), 0, 0, W - 28, 54);
    const lg = S.logo[c.seat];
    if (!dead && glow > 0.01) { const gg = ctx.createRadialGradient(36, 27, 4, 36, 27, 80); gg.addColorStop(0, S.hex(c.color, 0.25 + glow * 0.35)); gg.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = gg; ctx.fillRect(0, 0, W, 54); }
    const gb = ctx.globalAlpha; ctx.globalAlpha = gb * (dead ? 0.7 : 1); ctx.drawImage(dead ? lg.gray : lg.color, 6, 3, 48, 48); ctx.globalAlpha = gb;
    ctx.fillStyle = dead ? '#555' : c.color; ctx.fillRect(66, 34, 44, 4);
    ctx.font = S.font(15, S.F.courier, 'bold'); ctx.fillStyle = dead ? '#9a9a95' : '#d8d6cc'; ctx.textAlign = 'left';
    S.spaced(ctx, c.lab.toUpperCase(), 66, 27, 1);
    if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.35)'; ctx.fillRect(0, 0, W, 54); }
    ctx.restore();
    ctx.strokeStyle = P.ink; ctx.lineWidth = 1.5; S.rr(ctx, 14, 40, W - 28, 54, 2); ctx.stroke();
    S.drawRank(ctx, c.seat, W - 26, 67, 0.95, dead);
    // role strip: word at 36px
    ctx.fillStyle = P.strip; ctx.fillRect(0, 100, W, 42);
    ctx.fillStyle = P.ink; ctx.fillRect(0, 100, W, 1.5); ctx.fillRect(0, 141, W, 1.5);
    ctx.font = S.font(36, S.F.bebas); ctx.textAlign = 'left'; ctx.fillStyle = P.roleTxt;
    ctx.lineJoin = 'round'; ctx.lineWidth = 3; ctx.strokeStyle = P.strip;
    const rl = S.roleLabel(c.role); S.strokeSpaced(ctx, rl, 60, 133, 3); S.spaced(ctx, rl, 60, 133, 3);
    // name: reporting name headline (up to 2 lines, never below 29px so it reads at table scale)
    // min 31px: x the smallest table scale in use (0.72 x 0.98) that is still >= 22px on the 1080p canvas
    const fit = S.fit(ctx, S.dname(c), S.F.play, 'bold', W - 20, 76, 36, 31, 1.04, 2);
    ctx.font = S.font(fit.px, S.F.play, 'bold'); ctx.fillStyle = P.txt; ctx.textAlign = 'left';
    const ny = 146 + fit.px * 0.86;
    fit.lines.forEach((ln, i) => ctx.fillText(ln, 10, ny + i * fit.px * fit.lh));
    if (c.name && fit.lines.length === 1) { ctx.font = S.font(15, S.F.courier, 'bold'); ctx.fillStyle = P.sub; S.spaced(ctx, c.model_name.slice(0, 24), 10, ny + 28, 0.5); }
    if (dead) {
      ctx.strokeStyle = 'rgba(0,0,0,0.6)'; ctx.lineWidth = 7; ctx.beginPath(); ctx.moveTo(W - 66, 46); ctx.lineTo(W - 14, 94); ctx.moveTo(W - 14, 46); ctx.lineTo(W - 66, 94); ctx.stroke();
    }
    ctx.restore();
    S.drawBadge(ctx, c, 30, 121, 25, { dead });
    drawFrame(ctx, c, W, H, dead, 7, 14);
    ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.lineWidth = 2; S.shapePath(ctx, 1, 1, W - 2, H - 2, mafia, 7, 14); ctx.stroke();
    if (dead) { ctx.fillStyle = 'rgba(0,0,0,0.12)'; S.shapePath(ctx, 0, 0, W, H, mafia, 7, 14); ctx.fill(); }
    if (o.dim) { ctx.fillStyle = `rgba(0,0,0,${Math.min(o.dim, DIM_CAP)})`; S.shapePath(ctx, 0, 0, W, H, mafia, 7, 14); ctx.fill(); }
    if (ctx.globalAlpha > 0.9 && sx > 0.9) auditCard('tag', c, P, o.dim, dead, fit.px, 36, S.scaleOf(ctx));
    S.box(ctx, 'tagtext', 0, 96, W, H - 96);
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
    S.box(ctx, 'stamp', -bw / 2, top, bw, bh);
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
