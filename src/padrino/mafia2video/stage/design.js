// design.js: the visual language. One channel per question the viewer asks:
//   team   -> frame shape + paper colour + band text   (MAFIA = red angular poster, TOWN = steel round file)
//   role   -> pictogram badge + word                    (hat / house / cross / lens)
//   lab    -> logo + brand tab                          (never used for team or role)
//   votes  -> amber twine, arrowheads                   (amber is reserved for ballots; red is reserved for Mafia)
//   known  -> striped band = only the viewer knows; solid band + tick = the table has learned it
// Nothing here depends on colour alone: team is also shape + word, role is also pictogram + word.
(function () {
  const { clamp } = S;
  const C = (S.C = {
    MAFIA: '#B3122E', MAFIA_DK: '#6e0f1d', MAFIA_HI: '#ff3a56', MAFIA_PAPER: '#8e1426', MAFIA_INK: '#f6e9dc',
    TOWN: '#3f607b', TOWN_DK: '#243a4d', TOWN_HI: '#9cc0dc', TOWN_PAPER: '#d9d5c9', TOWN_INK: '#15140f',
    TWINE: '#ecd58a', TWINE_DK: '#9a8446', CREAM: '#f3ece0',
  });

  // ---- audit hooks: the stage can report, per frame, how big and how contrasty its text really is ----
  // window.auditAt(t) -> { tags:[{seat,namePx,rolePx,nameCR,roleCR}], boxes:[{name,x0,y0,x1,y1}] }
  // namePx/rolePx are effective pixels at the 1920x1080 canvas (card scale x camera zoom). Contrast includes the
  // card's own dim/dead overlays and the scene overlay declared via S.sceneDim; it excludes lamp, smoke and vignette.
  S.audit = null; S.sceneDim = 0;
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  S.lum = (hex, f = 1) => { const n = parseInt(hex.slice(1), 16); return 0.2126 * lin(((n >> 16) & 255) * f) + 0.7152 * lin(((n >> 8) & 255) * f) + 0.0722 * lin((n & 255) * f); };
  S.cr = (fg, bg, f = 1) => { const a = S.lum(fg, f), b = S.lum(bg, f); return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); };
  S.scaleOf = (ctx) => { const m = ctx.getTransform(); return Math.hypot(m.a, m.b); };
  S.box = (ctx, name, x, y, w, h) => {
    if (!S.audit || ctx.globalAlpha < 0.5) return; // still fading in/out: not yet (or no longer) a collision
    const m = ctx.getTransform(), xs = [], ys = [];
    [[x, y], [x + w, y], [x, y + h], [x + w, y + h]].forEach(([px, py]) => { xs.push(m.a * px + m.c * py + m.e); ys.push(m.b * px + m.d * py + m.f); });
    S.audit.boxes.push({ name, x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) });
  };

  S.faction = (c) => (c.faction === 'MAFIA' ? 'MAFIA' : 'TOWN');
  S.isMafia = (c) => c.faction === 'MAFIA';
  // reporting name is the headline when the film has one; the model stays visible as the second line
  S.dname = (c) => c.name || c.model_name;
  S.sname = (c) => (c.name ? c.model_name : String(c.lab || '').toUpperCase());
  S.roleLabel = (r) => ({ MAFIA_GOON: 'MAFIA', MAFIA: 'MAFIA', DOCTOR: 'DOCTOR', DETECTIVE: 'DETECTIVE', VILLAGER: 'VILLAGER' }[r] || String(r).replace(/_/g, ' '));
  // what the TABLE knows: BoardState.revealed. Under mini7_v1 it is always empty (the table never learns a role),
  // so dead seats stay hatched ("only the viewer knows") and the reveal never claims the table learned anything.
  S.revealedOf = (st) => new Set((st && st.revealed) || []);
  // Did the TABLE learn this beat's role? Only the data says so: RevealBeat.role_revealed, or (older timelines) the dying seat
  // appearing in the NEXT beat's revealed set. Never inferred from the ruleset, never from "the seat is dead".
  S.revealLearned = (E) => {
    const b = E.B.beat;
    if (typeof b.role_revealed === 'boolean') return b.role_revealed;
    const nxt = S.TL.beats[E.i + 1];
    return !!(nxt && nxt.state.revealed && nxt.state.revealed.includes(b.seat));
  };
  S.plaque = (text) => { if (S.audit) S.audit.plaques.push(text); };

  // ---- rank pips: tell same-lab seats apart by shape, not by brand colour ----------------
  S.rankOf = {};
  S.initDesign = (cast) => {
    const byLab = {};
    cast.forEach((c) => { (byLab[c.lab] = byLab[c.lab] || []).push(c); });
    cast.forEach((c) => {
      const n = (byLab[c.lab] || []).length;
      if (n < 2) { S.rankOf[c.seat] = null; return; }
      const nm = c.model_name.toLowerCase();
      let k = /haiku|mini|flash|lite/.test(nm) ? 1 : /sonnet|pro|plus/.test(nm) ? 2 : /opus|max|ultra/.test(nm) ? 3 : 0;
      if (!k) k = byLab[c.lab].indexOf(c) + 1;
      S.rankOf[c.seat] = { k, letter: c.model_name.replace(/^.*?\b([A-Za-z])[A-Za-z]*\s*[\d.]*\s*$/, '$1').toUpperCase().slice(0, 1) };
    });
  };
  // k stacked chevrons (military-insignia style) in cream with a dark outline, centred at x,y
  S.drawRank = (ctx, seat, x, y, s = 1, dead = false) => {
    const r = S.rankOf[seat]; if (!r) return;
    ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
    const w = 11, h = 6, gap = 7, tot = (r.k - 1) * gap;
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (let i = 0; i < r.k; i++) {
      const yy = -tot / 2 + i * gap;
      ctx.beginPath(); ctx.moveTo(-w, yy + h / 2); ctx.lineTo(0, yy - h / 2); ctx.lineTo(w, yy + h / 2);
      ctx.strokeStyle = 'rgba(0,0,0,0.85)'; ctx.lineWidth = 6.5; ctx.stroke();
      ctx.strokeStyle = dead ? '#9a9890' : '#f3ece0'; ctx.lineWidth = 3.2; ctx.stroke();
    }
    ctx.restore();
  };

  // ---- team-shaped outlines ---------------------------------------------------------------
  // Mafia = chamfered corners, Town = rounded. Same call for fill, clip and stroke.
  S.shapePath = (ctx, x, y, w, h, mafia, rad = 7, cut = 13) => {
    ctx.beginPath();
    if (!mafia) { ctx.roundRect(x, y, w, h, rad); return; }
    ctx.moveTo(x + cut, y); ctx.lineTo(x + w - cut, y); ctx.lineTo(x + w, y + cut); ctx.lineTo(x + w, y + h - cut);
    ctx.lineTo(x + w - cut, y + h); ctx.lineTo(x + cut, y + h); ctx.lineTo(x, y + h - cut); ctx.lineTo(x, y + cut); ctx.closePath();
  };

  // diagonal stripes clipped to a rect: "only the viewer knows this"
  S.hatch = (ctx, x, y, w, h, color, gap = 9, lw = 3) => {
    ctx.save(); ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip();
    ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.beginPath();
    for (let k = -h; k < w + h; k += gap) { ctx.moveTo(x + k, y + h); ctx.lineTo(x + k + h, y); }
    ctx.stroke(); ctx.restore();
  };

  // ---- role pictograms (original geometry, no licensed art) -------------------------------
  const icon = {
    DOCTOR: (c, r) => { c.fillRect(-0.16 * r, -0.52 * r, 0.32 * r, 1.04 * r); c.fillRect(-0.52 * r, -0.16 * r, 1.04 * r, 0.32 * r); },
    DETECTIVE: (c, r) => {
      c.lineWidth = 0.14 * r; c.beginPath(); c.arc(-0.12 * r, -0.12 * r, 0.36 * r, 0, 6.2832); c.stroke();
      c.lineCap = 'round'; c.lineWidth = 0.2 * r; c.beginPath(); c.moveTo(0.16 * r, 0.16 * r); c.lineTo(0.52 * r, 0.52 * r); c.stroke();
    },
    VILLAGER: (c, r, plate) => {
      c.beginPath(); c.moveTo(-0.56 * r, 0.02 * r); c.lineTo(0, -0.5 * r); c.lineTo(0.56 * r, 0.02 * r); c.lineTo(0.42 * r, 0.02 * r);
      c.lineTo(0.42 * r, 0.5 * r); c.lineTo(-0.42 * r, 0.5 * r); c.lineTo(-0.42 * r, 0.02 * r); c.closePath(); c.fill();
      c.fillStyle = plate; c.fillRect(-0.1 * r, 0.16 * r, 0.2 * r, 0.34 * r);
    },
    MAFIA: (c, r, plate) => {
      c.beginPath(); c.ellipse(0, 0.2 * r, 0.62 * r, 0.15 * r, 0, 0, 6.2832); c.fill();
      c.beginPath(); c.moveTo(-0.34 * r, 0.18 * r); c.quadraticCurveTo(-0.38 * r, -0.46 * r, -0.08 * r, -0.46 * r); c.lineTo(0.08 * r, -0.46 * r);
      c.quadraticCurveTo(0.38 * r, -0.46 * r, 0.34 * r, 0.18 * r); c.closePath(); c.fill();
      c.fillStyle = plate; c.fillRect(-0.36 * r, -0.02 * r, 0.72 * r, 0.12 * r);
    },
  };
  const iconKey = (role) => (role === 'MAFIA_GOON' ? 'MAFIA' : role);

  // faction-shaped plate with the role pictogram. c = cast member (or {role, faction}).
  S.drawBadge = (ctx, c, x, y, r, o = {}) => {
    const mafia = S.isMafia(c), dead = !!o.dead, key = iconKey(c.role);
    const plate = mafia ? (dead ? '#4d1a22' : C.MAFIA) : (dead ? '#4a5560' : C.TOWN);
    const ink = dead ? '#b9b7b0' : C.CREAM;
    ctx.save(); ctx.translate(x, y);
    ctx.shadowColor = 'rgba(0,0,0,0.6)'; ctx.shadowBlur = r * 0.35; ctx.shadowOffsetY = r * 0.12;
    ctx.beginPath();
    if (mafia) { for (let i = 0; i < 8; i++) { const a = Math.PI / 8 + i * Math.PI / 4; ctx.lineTo(Math.cos(a) * r * 1.06, Math.sin(a) * r * 1.06); } ctx.closePath(); }
    else ctx.arc(0, 0, r, 0, 6.2832);
    ctx.fillStyle = plate; ctx.fill(); ctx.shadowColor = 'transparent'; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0;
    ctx.strokeStyle = ink; ctx.lineWidth = Math.max(2, r * 0.09); ctx.stroke();
    ctx.fillStyle = ink; ctx.strokeStyle = ink;
    (icon[key] || icon.VILLAGER)(ctx, r * 0.9, plate);
    ctx.restore();
  };

  // team-shaped pill: badge + role word. Returns its width. h = height.
  S.rolePill = (ctx, c, x, y, h, o = {}) => {
    const mafia = S.isMafia(c), word = o.word || S.roleLabel(c.role), fs = h * 0.74;
    ctx.save(); ctx.font = S.font(fs, S.F.bebas);
    const tw = S.measure(ctx.font, word, fs * 0.1), w = h + tw + h * 0.55;
    S.shapePath(ctx, x, y, w, h, mafia, h / 2, h * 0.3);
    ctx.fillStyle = mafia ? C.MAFIA : C.TOWN; ctx.fill();
    if (o.hatch) { ctx.save(); S.shapePath(ctx, x, y, w, h, mafia, h / 2, h * 0.3); ctx.clip(); S.hatch(ctx, x, y, w, h, 'rgba(0,0,0,0.4)', h * 0.3, h * 0.11); ctx.restore(); }
    ctx.strokeStyle = mafia ? '#ffb4a8' : C.TOWN_HI; ctx.lineWidth = 2; ctx.stroke();
    S.drawBadge(ctx, c, x + h / 2, y + h / 2, h * 0.5);
    ctx.fillStyle = C.CREAM; ctx.textAlign = 'left'; S.spaced(ctx, word, x + h + 8, y + h * 0.5 + fs * 0.34, fs * 0.1);
    ctx.restore();
    return w;
  };

  // hanging cardboard placard: amber = "this is a vote-system moment" (nomination, defense, ballots)
  S.drawPlacard = (ctx, x, y, text, a = 1, col = C.TWINE, fs = 34) => {
    if (a <= 0.01) return;
    ctx.save(); ctx.globalAlpha *= a; ctx.translate(x, y); ctx.rotate(-0.02);
    ctx.font = S.font(fs, S.F.bebas); const w = S.measure(ctx.font, text, 4) + 44, h = fs * 1.5;
    S.box(ctx, 'overlay', -w / 2, -h / 2, w, h);
    ctx.shadowColor = 'rgba(0,0,0,0.7)'; ctx.shadowBlur = 14; ctx.shadowOffsetY = 6;
    ctx.fillStyle = '#17140c'; S.rr(ctx, -w / 2, -h / 2, w, h, 4); ctx.fill(); ctx.shadowColor = 'transparent';
    ctx.strokeStyle = col; ctx.lineWidth = 3; S.rr(ctx, -w / 2, -h / 2, w, h, 4); ctx.stroke();
    ctx.lineWidth = 1.2; S.rr(ctx, -w / 2 + 5, -h / 2 + 5, w - 10, h - 10, 2); ctx.stroke();
    ctx.fillStyle = col; ctx.textAlign = 'left'; S.spaced(ctx, text, 0, fs * 0.34, 4, 'center');
    ctx.restore();
  };

  // ---- legend: the key to the language, baked once, drawn on (almost) every beat -----------
  let legend = null;
  const bakeLegend = () => {
    const items = [
      { c: { role: 'MAFIA_GOON', faction: 'MAFIA' }, t: 'MAFIA' }, { c: { role: 'VILLAGER', faction: 'TOWN' }, t: 'TOWN' },
      { c: { role: 'DOCTOR', faction: 'TOWN' }, t: 'DOCTOR' }, { c: { role: 'DETECTIVE', faction: 'TOWN' }, t: 'DETECTIVE' },
      { hatch: true, t: 'ONLY YOU KNOW' },
    ];
    const cv = S.mk(1000, 64), x = cv.getContext('2d');
    x.font = S.font(22, S.F.bebas);
    let w = 18;
    const widths = items.map((it) => S.measure(x.font, it.t, 2));
    items.forEach((_, i) => { w += 34 + 10 + widths[i] + 24; });
    w -= 6;
    x.fillStyle = 'rgba(6,6,6,0.78)'; S.rr(x, 2, 2, w, 52, 26); x.fill();
    x.strokeStyle = 'rgba(220,214,200,0.28)'; x.lineWidth = 1.5; x.stroke();
    let px = 22;
    items.forEach((it, i) => {
      if (it.hatch) {
        x.fillStyle = C.MAFIA_PAPER; x.fillRect(px, 14, 34, 24); S.hatch(x, px, 14, 34, 24, 'rgba(0,0,0,0.55)', 7, 3);
        x.strokeStyle = C.CREAM; x.lineWidth = 1.5; x.setLineDash([4, 3]); x.strokeRect(px, 14, 34, 24); x.setLineDash([]);
      } else S.drawBadge(x, it.c, px + 17, 27, 15);
      x.font = S.font(22, S.F.bebas); x.fillStyle = '#e0ddd2'; x.textAlign = 'left'; S.spaced(x, it.t, px + 44, 35, 2);
      px += 34 + 10 + widths[i] + 24;
    });
    legend = { cv, w: w + 4 };
  };
  S.legendOn = (E) => !['title', 'outro', 'phase', 'verdict'].includes(E.B.beat.kind);
  // ---- phase chip: there are no phase cards any more, so the day / phase rides on every beat -------------
  const CHIP_SKIP = ['title', 'cast', 'phase', 'verdict', 'outro'];
  S.chipOn = (E) => !CHIP_SKIP.includes(E.B.beat.kind) && !S.isColdBeat(E.i);
  S.chipText = (E) => {
    const st = E.state, b = E.B.beat, m = /ROUND_(\d+)/.exec(b.phase || '');
    const base = String(st.phase_label || '').toUpperCase();
    if (b.kind === 'mafia_chat') return base || S.phaseNice(b.phase);
    return base + (m ? ` · ROUND ${m[1]}` : '');
  };
  // public lines park the legend top-left, so their chip sits just under it
  S.chipY = (E) => (S.legendPos(E) != null ? 84 : 22);
  S.drawPhaseChip = (ctx, E, a) => {
    const txt = S.chipText(E); if (!txt) return;
    const night = E.state.is_night, fs = 28, h = 46, y = S.chipY(E), x = 56;
    ctx.save(); ctx.globalAlpha *= a; ctx.font = S.font(fs, S.F.bebas);
    const w = S.measure(ctx.font, txt, 4) + 52;
    ctx.fillStyle = 'rgba(6,6,6,0.82)'; S.rr(ctx, x, y, w, h, 6); ctx.fill();
    ctx.strokeStyle = night ? '#9fb3d6' : '#e8e6df'; ctx.lineWidth = 2; ctx.stroke();
    // sun / moon pictogram: shape, not just colour, says day vs night
    ctx.fillStyle = night ? '#cfdcf2' : '#f1efe6';
    if (night) { ctx.beginPath(); ctx.arc(x + 24, y + h / 2, 9, 0, 6.3); ctx.fill(); ctx.globalCompositeOperation = 'destination-out'; ctx.beginPath(); ctx.arc(x + 29, y + h / 2 - 3, 8, 0, 6.3); ctx.fill(); ctx.globalCompositeOperation = 'source-over'; }
    else { ctx.beginPath(); ctx.arc(x + 24, y + h / 2, 6, 0, 6.3); ctx.fill(); for (let i = 0; i < 8; i++) { const an = i * Math.PI / 4; ctx.beginPath(); ctx.moveTo(x + 24 + Math.cos(an) * 9, y + h / 2 + Math.sin(an) * 9); ctx.lineTo(x + 24 + Math.cos(an) * 13, y + h / 2 + Math.sin(an) * 13); ctx.lineWidth = 2; ctx.stroke(); } }
    ctx.fillStyle = '#e8e6df'; ctx.textAlign = 'left'; S.spaced(ctx, txt, x + 44, y + h / 2 + fs * 0.34, 4);
    S.box(ctx, 'overlay', x, y, w, h);
    ctx.restore();
  };
  // public lines park the table top-right, so their legend sits top-left
  S.legendPos = (E) => (E.B.beat.kind === 'line' && E.B.beat.channel === 'public' ? 56 : null);
  S.drawLegend = (ctx, a = 1, x = null, y = 18) => {
    if (!legend) bakeLegend();
    ctx.save(); ctx.globalAlpha = a;
    const lx = x ?? (S.W - legend.w - 22);
    ctx.drawImage(legend.cv, 0, 0, legend.w, 58, lx, y, legend.w, 58);
    S.box(ctx, 'legend', lx, y, legend.w, 58);
    ctx.restore();
  };

  // ---- vote chip: tiny voter avatar (logo on a dark disc, brand ring) ----------------------
  S.drawChip = (ctx, c, x, y, r, o = {}) => {
    const lg = S.logo[c.seat];
    ctx.save(); ctx.translate(x, y); ctx.globalAlpha *= o.a ?? 1;
    ctx.shadowColor = 'rgba(0,0,0,0.7)'; ctx.shadowBlur = 8; ctx.shadowOffsetY = 3;
    ctx.fillStyle = '#0c0c0b'; ctx.beginPath(); ctx.arc(0, 0, r, 0, 6.2832); ctx.fill();
    ctx.shadowColor = 'transparent'; ctx.shadowBlur = 0; ctx.shadowOffsetY = 0;
    ctx.strokeStyle = o.dead ? '#777' : c.color; ctx.lineWidth = 3; ctx.stroke();
    ctx.drawImage(o.dead ? lg.gray : lg.color, -r * 0.62, -r * 0.62, r * 1.24, r * 1.24);
    ctx.restore();
  };
})();
