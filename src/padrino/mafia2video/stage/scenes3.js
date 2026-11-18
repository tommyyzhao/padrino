// scenes3.js: night, reveal, narration tableaux, verdict, outro.
(function () {
  const { W, H, clamp, lerp, smooth, easeOut, easeOut4, easeInOut, prog } = S;
  const SC = S.scenes;
  const seatIdx = (seat) => S.TL.cast.findIndex((m) => m.seat === seat);
  const BLOOD = S.BLOOD;

  // camera transform used by tableScene, so overlays can anchor to seats
  const camTf = (E, o = {}) => {
    if (o.place) return S.placeTf(E, o.place);
    const k = clamp(E.lt / Math.max(1, E.dur)), z0 = o.zoom0 ?? 1.0, z1 = o.zoom1 ?? 1.04;
    const zoom = z0 + (z1 - z0) * easeInOut(k) + (o.pulse || 0);
    const seed = S.strHash(E.B.beat.id);
    const dx = S.n1(E.t * 0.07, seed) * 9, dy = S.n1(E.t * 0.06, seed + 1) * 6;
    const fx = o.fx ?? W / 2, fy = o.fy ?? H / 2;
    return (pt) => ({ x: W / 2 + dx + (pt.x - fx) * zoom, y: H / 2 + dy + (pt.y - fy) * zoom, z: zoom });
  };
  S.camTf = camTf;
  const seatXY = (tf, seat, dy = -20) => { const p = S.seatPos(seatIdx(seat)); const q = tf({ x: p.x, y: p.y + dy }); return { x: q.x, y: q.y, s: p.s * q.z }; };

  // ---- icons -----------------------------------------------------------------------
  const iconShield = (c, s) => { c.beginPath(); c.moveTo(0, -s); c.quadraticCurveTo(s * 0.9, -s * 0.8, s * 0.85, -s * 0.2); c.quadraticCurveTo(s * 0.8, s * 0.6, 0, s); c.quadraticCurveTo(-s * 0.8, s * 0.6, -s * 0.85, -s * 0.2); c.quadraticCurveTo(-s * 0.9, -s * 0.8, 0, -s); c.closePath(); };
  const iconSyringe = (c, s) => {
    c.rotate(-0.6); c.fillRect(-s * 0.9, -s * 0.16, s * 1.2, s * 0.32); c.fillRect(s * 0.3, -s * 0.05, s * 0.7, s * 0.1);
    c.fillRect(-s * 1.05, -s * 0.34, s * 0.14, s * 0.68); c.fillRect(-s * 1.3, -s * 0.07, s * 0.28, s * 0.14);
    c.fillRect(-s * 0.4, -s * 0.28, s * 0.12, s * 0.56);
  };
  const iconMagnifier = (c, s) => {
    c.lineWidth = s * 0.16; c.beginPath(); c.arc(-s * 0.15, -s * 0.15, s * 0.6, 0, 6.3); c.stroke();
    c.lineWidth = s * 0.24; c.lineCap = 'round'; c.beginPath(); c.moveTo(s * 0.3, s * 0.3); c.lineTo(s * 0.95, s * 0.95); c.stroke();
    c.lineWidth = s * 0.05; c.beginPath(); c.arc(-s * 0.15, -s * 0.15, s * 0.42, 3.6, 4.6); c.stroke();
  };
  const iconRevolver = (c, s) => {
    c.beginPath(); c.moveTo(-s * 0.9, -s * 0.25); c.lineTo(s * 0.9, -s * 0.25); c.lineTo(s * 0.9, 0); c.lineTo(-s * 0.1, 0); c.lineTo(-s * 0.35, s * 0.2); c.lineTo(-s * 0.1, s * 0.75);
    c.lineTo(-s * 0.55, s * 0.78); c.lineTo(-s * 0.72, s * 0.15); c.lineTo(-s * 0.9, s * 0.08); c.closePath(); c.fill();
    c.beginPath(); c.arc(-s * 0.05, -s * 0.12, s * 0.2, 0, 6.3); c.fill();
  };

  const ICON = {
    protect: { col: '#e8eef8', draw: (c, s) => { c.fillStyle = '#e8eef8'; iconShield(c, s); c.fill(); c.strokeStyle = '#0a0f18'; c.lineWidth = s * 0.1; c.beginPath(); c.moveTo(0, -s * 0.5); c.lineTo(0, s * 0.5); c.moveTo(-s * 0.4, -s * 0.05); c.lineTo(s * 0.4, -s * 0.05); c.stroke(); }, label: 'PROTECT' },
    investigate: { col: '#d8d6cc', draw: (c, s) => { c.strokeStyle = '#e6e3d8'; iconMagnifier(c, s); }, label: 'INVESTIGATE' },
    kill: { col: BLOOD, draw: (c, s) => { c.fillStyle = '#d9d6cc'; iconRevolver(c, s); }, label: 'TARGET' },
  };

  // stamps land from 1.25x, not 2.2x: a landing stamp must never cover the legend or the card text behind it
  const slamSoft = (x) => { x = clamp(x); return x < 0.6 ? lerp(1.25, 0.96, S.easeIn(x / 0.6)) : lerp(0.96, 1, smooth((x - 0.6) / 0.4)); };
  // ---- night --------------------------------------------------------------------------
  SC.night = (c, E) => {
    const b = E.B.beat, marks = E.B.marks;
    // which seats are glowing for the active mark
    const PL = { cx: 960, cy: 480, k: 0.9 }, tf = camTf(E, { place: PL });
    const active = marks.filter((m) => ['protect', 'investigate', 'kill'].includes(m.kind) && E.t >= m.t && E.t < m.t + 1.8);
    const saved = marks.find((m) => m.kind === 'save' && E.t >= m.t);
    S.tableScene(c, E, {
      blue: 1, place: PL, dark: 0.93, blinds: 0.15, smoke: 0.14, rain: true,
      dim: (s) => (active.length && !active.some((m) => m.seat === s || m.target === s) ? 0.5 : 0),
    });
    const kills2 = marks.filter((m) => m.kind === 'kill');
    // icons travelling actor -> target
    for (const m of marks) {
      if (!['protect', 'investigate', 'kill'].includes(m.kind)) continue;
      const ti = E.t - m.t; if (ti < 0 || ti > 3.2) continue;
      if (saved && m.kind === 'kill') continue; // SAVED supersedes the shot
      if (m.kind === 'kill' && kills2.length > 1 && new Set(kills2.map((k) => k.target)).size > 1 && E.t >= Math.max(...kills2.map((k) => k.t)) + 1.0) continue; // so does the NO AGREEMENT stamp
      const A = seatXY(tf, m.seat, -50), T = seatXY(tf, m.target, -50), ic = ICON[m.kind];
      const k = easeInOut(prog(ti, 0, 0.9)), fade = 1 - smooth(prog(ti, 2.4, 3.2));
      const x = lerp(A.x, T.x, k), y = lerp(A.y, T.y, k) - Math.sin(Math.PI * k) * 90;
      c.save(); c.globalAlpha = fade;
      // dotted trail
      c.strokeStyle = m.kind === 'kill' ? 'rgba(179,18,46,0.7)' : 'rgba(210,220,240,0.55)'; c.lineWidth = 3; c.setLineDash([2, 14]); c.lineCap = 'round';
      c.beginPath(); for (let i = 0; i <= 30 * k; i++) { const u = i / 30; const px = lerp(A.x, T.x, easeInOut(u)), py = lerp(A.y, T.y, easeInOut(u)) - Math.sin(Math.PI * easeInOut(u)) * 90; i ? c.lineTo(px, py) : c.moveTo(px, py); } c.stroke(); c.setLineDash([]);
      // medallion
      const R = 54 + (k >= 1 ? Math.sin(ti * 6) * 2 : 0);
      c.translate(x, y);
      c.shadowColor = m.kind === 'kill' ? 'rgba(179,18,46,0.9)' : 'rgba(180,200,240,0.8)'; c.shadowBlur = 36;
      c.fillStyle = 'rgba(8,10,16,0.92)'; c.beginPath(); c.arc(0, 0, R, 0, 6.3); c.fill();
      c.shadowBlur = 0; c.strokeStyle = m.kind === 'kill' ? BLOOD : '#cfd8ea'; c.lineWidth = 3; c.stroke();
      c.save(); c.scale(0.6, 0.6); ic.draw(c, 60); c.restore();
      c.restore();
      // muzzle flash on arrival
      if (m.kind === 'kill') {
        const a = prog(ti, 0.85, 1.0), fl = ti > 0.85 ? Math.exp(-(ti - 0.85) * 9) : 0;
        if (fl > 0.02) {
          c.save(); c.translate(T.x, T.y); c.globalCompositeOperation = 'lighter';
          const g = c.createRadialGradient(0, 0, 2, 0, 0, 260 * fl + 60); g.addColorStop(0, `rgba(255,240,210,${fl})`); g.addColorStop(0.3, `rgba(255,120,60,${fl * 0.6})`); g.addColorStop(1, 'rgba(0,0,0,0)');
          c.fillStyle = g; c.fillRect(-340, -340, 680, 680);
          c.rotate(0.5); c.fillStyle = `rgba(255,230,190,${fl})`;
          for (let i = 0; i < 8; i++) { c.rotate(Math.PI / 4); c.beginPath(); c.moveTo(0, 0); c.lineTo(-9, 100 * fl + 30); c.lineTo(9, 100 * fl + 30); c.fill(); }
          c.restore();
          c.fillStyle = `rgba(255,255,255,${fl * 0.28})`; c.fillRect(0, 0, W, H);
        }
      }

    }
    // Plaques (NO AGREEMENT stamp, SAVED stamp, case-file findings) are shown strictly one at a
    // time: each starts at its mark (or right after the previous plaque), holds, then fades out.
    const kills = marks.filter((m) => m.kind === 'kill');
    const plaques = [];
    if (kills.length > 1 && new Set(kills.map((k) => k.target)).size > 1) plaques.push({ kind: 'split', t: Math.max(...kills.map((k) => k.t)) + 1.0, hold: 2.4 });
    marks.filter((m) => m.kind === 'save').forEach((m) => plaques.push({ kind: 'save', t: m.t, hold: 2.4, m }));
    marks.filter((m) => m.kind === 'finding').forEach((m) => plaques.push({ kind: 'finding', t: m.t, hold: 4.2, m }));
    plaques.sort((p, q) => p.t - q.t);
    let cursor = -1e9;
    plaques.forEach((p, i) => { p.s = Math.max(p.t, cursor + 0.3); p.e = i === plaques.length - 1 ? E.B.t1 + 5 : p.s + p.hold; cursor = p.e; });
    const cur = plaques.find((p) => E.t >= p.s && E.t < p.e);
    let plaqueA = 0;
    if (cur) {
      const ti = E.t - cur.s, a = Math.min(smooth(prog(ti, 0, 0.12)), smooth(prog(cur.e - E.t, 0, 0.35)));
      plaqueA = a;
      if (cur.kind === 'split') {
        c.save(); c.translate(W / 2, 400); const sc = slamSoft(prog(ti, 0, 0.3)); c.scale(sc, sc); c.translate(-W / 2, -400);
        S.drawStamp(c, 'NO AGREEMENT', W / 2, 400, 92, BLOOD, -0.06, a * 0.96, 'NO KILL TONIGHT');
        // the doctor's shield stays on its target, dimmed, so the audience sees the split was what saved nobody
        const pm = marks.find((q) => q.kind === 'protect');
        if (pm) {
          const P = seatXY(tf, pm.target, -50);
          c.save(); c.globalAlpha = 0.6 * a; c.translate(P.x, P.y);
          c.fillStyle = 'rgba(8,10,16,0.92)'; c.beginPath(); c.arc(0, 0, 44, 0, 6.3); c.fill();
          c.strokeStyle = '#cfd8ea'; c.lineWidth = 3; c.stroke();
          c.save(); c.scale(0.5, 0.5); ICON.protect.draw(c, 60); c.restore();
          c.restore();
        }
        c.restore();
        if (ti < 0.4) { c.fillStyle = `rgba(179,18,46,${0.3 * (1 - ti / 0.4)})`; c.fillRect(0, 0, W, H); }
      } else if (cur.kind === 'save') {
        const T0 = seatXY(tf, cur.m.target, -20), T = { x: S.clamp(T0.x, 380, 1540), y: Math.max(T0.y, 270) };
        const sc = slamSoft(prog(ti, 0, 0.35));
        c.save(); c.translate(T.x, T.y); c.scale(sc, sc); c.translate(-T.x, -T.y);
        S.drawStamp(c, 'SAVED', T.x, T.y, 100, '#eceae2', -0.12, a * 0.97, 'THE DOCTOR WAS THERE');
        c.restore();
        if (ti < 0.5) { c.fillStyle = `rgba(255,255,255,${0.25 * (1 - ti / 0.5)})`; c.fillRect(0, 0, W, H); }
      } else {
        const m = cur.m, mafia = m.value === 'MAFIA', ap = easeOut4(prog(ti, 0, 0.4)) * a;
        const w = 760, h = 250, x = W / 2 - w / 2, y = 500 + (1 - easeOut4(prog(ti, 0, 0.4))) * 40;
        c.save(); c.globalAlpha = ap; c.translate(x + w / 2, y + h / 2); c.rotate(-0.012); c.translate(-w / 2, -h / 2);
        c.shadowColor = 'rgba(0,0,0,0.85)'; c.shadowBlur = 40; c.shadowOffsetY = 14;
        c.fillStyle = '#dcd8c8'; c.fillRect(0, 0, w, h); c.shadowBlur = 0; c.shadowOffsetY = 0;
        c.fillStyle = '#c4bfae'; c.fillRect(0, 0, w, 14);
        c.font = S.font(22, S.F.courier, 'bold'); c.fillStyle = '#4c4a40'; S.spaced(c, 'CASE FILE · DETECTIVE\'S REPORT', 34, 54, 3);
        c.fillStyle = 'rgba(0,0,0,0.25)'; c.fillRect(34, 68, w - 68, 1.5);
        const full = `${m.target}`, tail = ' — ' + m.value;
        const line = full + tail, nch = Math.floor(prog(ti, 0.2, 1.3) * line.length);
        c.font = S.font(104, S.F.elite); c.textAlign = 'left';
        const shown = line.slice(0, nch);
        const part1 = shown.slice(0, full.length + 3), part2 = shown.slice(full.length + 3);
        c.fillStyle = '#16150f'; c.fillText(part1, 34, 184);
        c.fillStyle = mafia ? BLOOD : '#f6f4ec'; if (!mafia) { c.strokeStyle = '#16150f'; c.lineWidth = 5; c.strokeText(part2, 34 + S.measure(c.font, part1), 184); }
        c.fillText(part2, 34 + S.measure(c.font, part1), 184);
        c.font = S.font(20, S.F.courier, 'bold'); c.fillStyle = '#6a665a'; S.spaced(c, `FILED BY ${m.seat}`, w - 34, h - 22, 3, 'right');
        c.restore();
      }
    }
    // action label (actor -> target) sits on top and steps aside while a plaque is up
    for (const m of marks) {
      if (!['protect', 'investigate', 'kill'].includes(m.kind)) continue;
      const ti = E.t - m.t; if (ti < 0.9 || ti > 3.2) continue;
      if (marks.some((o) => o !== m && ['protect', 'investigate', 'kill'].includes(o.kind) && o.t > m.t && E.t >= o.t)) continue;
      c.save(); c.globalAlpha = (1 - smooth(prog(ti, 2.4, 3.2))) * smooth(prog(ti, 0.9, 1.3)) * (1 - plaqueA);
      c.font = S.font(30, S.F.bebas); c.fillStyle = m.kind === 'kill' ? '#ff6a80' : '#dfe6f4';
      S.spaced(c, `${S.dname(S.castBy[m.seat]).toUpperCase()}  ${m.kind === 'kill' ? 'TAKES AIM AT' : m.kind === 'protect' ? 'SHIELDS' : 'INVESTIGATES'}  ${S.dname(S.castBy[m.target]).toUpperCase()}`, W / 2, 96, 6, 'center'); c.restore();
    }
  };

  // ---- reveal ----------------------------------------------------------------------------
  SC.reveal = (c, E) => {
    const b = E.B.beat, m = S.castBy[b.seat], marks = E.B.marks;
    const fm = marks.find((q) => q.kind === 'flip'), sm = marks.find((q) => q.kind === 'stamp');
    const mafia = b.faction === 'MAFIA';
    const fk = fm ? prog(E.t - fm.t, 0, 0.7) : 1;
    // dim table behind
    const hide = new Set([b.seat]);
    S.sceneDim = 0.3;
    // table sits high so the subtitle band below it is clear of every seat tag
    S.tableScene(c, E, { place: { cx: 960, cy: 452, k: 0.8 }, dark: 0.96, hide, blues: 0, smoke: 0.2, blinds: 0.25 });
    c.fillStyle = 'rgba(0,0,0,0.3)'; c.fillRect(0, 0, W, H); S.sceneDim = 0; // the dim sits behind the dossier card, so the card itself is undimmed
    // spotlight
    c.save(); c.globalCompositeOperation = 'lighter';
    const g = c.createRadialGradient(W / 2, 470, 30, W / 2, 470, 620); g.addColorStop(0, mafia && fk > 0.5 ? 'rgba(130,20,34,0.55)' : 'rgba(220,220,210,0.32)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    c.fillStyle = g; c.fillRect(0, 0, W, H); c.restore();
    const tin = easeOut4(prog(E.lt, 0, 0.6));
    const sc = 1.95 + S.n1(E.t * 0.5, 4) * 0.01;
    const shake = sm ? Math.exp(-(E.t - sm.t) * 12) * (E.t >= sm.t ? 1 : 0) : 0;
    const dead = true;
    c.save(); c.translate((S.h1(S.FX.fi(E.t) * 3) - 0.5) * 16 * shake, (S.h1(S.FX.fi(E.t) * 7) - 0.5) * 16 * shake);
    c.globalAlpha = tin;
    S.drawCard(c, m, { x: W / 2, y: 500 + (1 - tin) * 60, s: sc * (0.8 + 0.2 * tin), rot: -0.02, dead: fk >= 0.5 ? true : false, flip: fk, lockKnown: S.revealLearned(E) ? undefined : false });
    // stamp: sits on the card's PHOTO window (card y 58..196 at 1.95x), so it never covers the name, role or team band
    if (sm && E.t >= sm.t) {
      const ti = E.t - sm.t, k = prog(ti, 0, 0.28);
      const text = mafia ? 'MAFIA' : S.roleName(b.role) === 'VILLAGER' ? 'VILLAGER' : S.roleName(b.role);
      const sub = S.revealLearned(E) ? (mafia ? 'THE TOWN GOT ONE' : 'TOWN · AN INNOCENT') : (mafia ? 'A KILLER' : 'AN INNOCENT');
      const col = mafia ? '#ff5a72' : '#ecebe3', cs = sc * (0.8 + 0.2 * tin), sy = 500 + (1 - tin) * 60 + (127 - 170) * cs;
      c.save(); const sl = k < 0.6 ? lerp(1.2, 0.97, S.easeIn(k / 0.6)) : lerp(0.97, 1, smooth((k - 0.6) / 0.4));
      c.translate(W / 2, sy); c.scale(sl, sl);
      c.save(); c.globalAlpha = Math.min(1, k * 4) * 0.8; c.rotate(-0.1); c.fillStyle = '#0b0507'; S.rr(c, -250, -96, 500, 192, 12); c.fill(); c.restore();
      S.drawStamp(c, text, 0, 0, 104, col, -0.1, Math.min(1, k * 4), sub);
      c.restore();
    }
    c.restore();
    // two-state plaque: before the flip only the viewer knows (hatched); after the stamp the table has caught up (solid)
    const learns = S.revealLearned(E), learned = learns ? (sm ? smooth(prog(E.t - sm.t, 0, 0.35)) : 0) : 0;
    const ta = smooth(prog(E.lt, 0.5, 1.1));
    c.save(); c.globalAlpha = ta; c.translate(W / 2, 116); c.rotate(-0.008);
    // v1 (and any reveal the data does not mark role_revealed): hatched and PERSISTENT for the whole beat, no tick, no shockwave
    const msg = learned > 0.5 ? 'THE TABLE LEARNS · ROLE ON THE RECORD' : (learns ? 'ONLY YOU KNEW · THE TABLE DID NOT' : 'ONLY YOU KNOW · THE TABLE NEVER LEARNS');
    if (ta > 0.5) S.plaque(msg);
    c.font = S.font(30, S.F.courier, 'bold'); const tw = S.measure(c.font, msg, 4) + 150;
    S.box(c, 'overlay', -tw / 2, -32, tw, 64);
    c.fillStyle = 'rgba(6,6,6,0.9)'; c.strokeStyle = learned > 0.5 ? (mafia ? S.C.MAFIA_HI : S.C.TOWN_HI) : 'rgba(220,220,214,0.55)'; c.lineWidth = 2.5;
    if (learned <= 0.5) c.setLineDash([9, 6]);
    S.rr(c, -tw / 2, -32, tw, 64, 3); c.fill(); c.stroke(); c.setLineDash([]);
    const sw = { x: -tw / 2 + 22, y: -16, w: 50, h: 32 };
    c.fillStyle = mafia ? S.C.MAFIA : S.C.TOWN; c.fillRect(sw.x, sw.y, sw.w, sw.h);
    if (learned <= 0.5) S.hatch(c, sw.x, sw.y, sw.w, sw.h, 'rgba(0,0,0,0.45)', 8, 3);
    else { c.strokeStyle = '#fff'; c.lineWidth = 4; c.lineCap = 'round'; c.beginPath(); c.moveTo(sw.x + 12, sw.y + 17); c.lineTo(sw.x + 22, sw.y + 26); c.lineTo(sw.x + 39, sw.y + 7); c.stroke(); }
    c.fillStyle = '#e4e1d6'; c.textAlign = 'left'; S.spaced(c, msg, sw.x + sw.w + 20, 10, 4);
    c.restore();
    // shockwave when the table catches up
    if (learns && sm && E.t >= sm.t && E.t - sm.t < 0.9) {
      const k = (E.t - sm.t) / 0.9;
      c.save(); c.strokeStyle = mafia ? S.C.MAFIA_HI : S.C.TOWN_HI; c.globalAlpha = (1 - k) * 0.8; c.lineWidth = 8 * (1 - k) + 1;
      c.beginPath(); c.arc(W / 2, 470, 220 + k * 760, 0, 6.3); c.stroke(); c.restore();
    }
    // caption
    const ca = smooth(prog(E.lt, 0.2, 0.9));
    c.globalAlpha = ca; c.font = S.font(40, S.F.bebas); c.fillStyle = '#bdbbb1';
    const f = E.state.dead[b.seat] ? '' : '';
    const capTxt = b.cause === 'day_vote' ? 'VOTED OUT BY THE TOWN' : 'FOUND DEAD AT DAWN';
    c.font = S.font(40, S.F.bebas); const capW = S.measure(c.font, capTxt, 14);
    S.box(c, 'subtitle', W / 2 - capW / 2 - 8, 852, capW + 16, 52);
    S.spaced(c, capTxt, W / 2, 890, 14, 'center');
    c.globalAlpha = 1;
    if (sm && E.t >= sm.t && E.t - sm.t < 0.4) { c.fillStyle = `rgba(${mafia ? '179,18,46' : '255,255,255'},${0.35 * (1 - (E.t - sm.t) / 0.4)})`; c.fillRect(0, 0, W, H); }
  };

  // ---- narration tableaux --------------------------------------------------------------
  const caption = (c, E, txt, y = 150, big = true) => {
    if (!txt) return;
    const a = smooth(prog(E.lt, 0.3, 1.1));
    c.save(); c.globalAlpha = a;
    const f = S.fit(c, txt.toUpperCase(), S.F.bebas, '', 1500, 140, big ? 96 : 64, 44, 1.05, 2);
    c.font = S.font(f.px, S.F.bebas); c.fillStyle = '#f1efe6'; c.shadowColor = 'rgba(0,0,0,0.9)'; c.shadowBlur = 30;
    f.lines.forEach((ln, i) => S.spaced(c, ln, W / 2, y + i * f.px * f.lh + (1 - a) * 14, 10, 'center'));
    const w = Math.max(...f.lines.map((l) => S.measure(c.font, l, 10)));
    c.shadowBlur = 0; c.fillStyle = BLOOD; c.fillRect(W / 2 - w * a / 2, y + (f.lines.length - 1) * f.px * f.lh + 24, w * a, 4);
    c.restore();
  };

  SC.narration = (c, E) => {
    const b = E.B.beat, k = prog(E.lt, 0, E.dur);
    if (b.scene === 'city') {
      c.save(); S.camera(c, E, { zoom0: 1.0, zoom1: 1.1 }); S.World.city(c, E.t, { parallax: k * 0.5 }); c.restore();
      caption(c, E, b.caption, 200);
    } else if (b.scene === 'night') {
      c.save(); S.camera(c, E, { zoom0: 1.0, zoom1: 1.1 }); S.World.roofs(c, E.t, { parallax: k * 0.5, moonX: 1560, moonY: 700 }); c.restore();
      c.fillStyle = 'rgba(10,20,50,0.25)'; c.fillRect(0, 0, W, H);
      caption(c, E, b.caption, 200);
    } else if (b.scene === 'table') {
      S.tableScene(c, E, { zoom0: 1.0, zoom1: 1.1, dark: 0.85, revealAll: false });
      caption(c, E, b.caption, 130, false);
    } else if (b.scene === 'board') {
      boardScene(c, E);
    } else if (b.scene === 'newspaper') {
      newspaper(c, E);
    }
  };

  const boardPos = (i) => { const col = i % 4, row = (i / 4) | 0, n = row ? 3 : 4; const x0 = W / 2 - (n - 1) * 215; return { x: x0 + col * 430 - (row ? 0 : 0), y: 300 + row * 380, r: ((S.h2(i, 5) - 0.5) * 0.12) }; };
  const boardScene = (c, E) => {
    const b = E.B.beat, cast = S.TL.cast;
    c.save(); S.camera(c, E, { zoom0: 1.0, zoom1: 1.06 });
    S.World.boardBg(c, E.t);
    const pos = cast.map((m, i) => boardPos(i));
    // red strings first (under cards), connecting a plausible web
    const links = [[0, 1], [1, 4], [4, 6], [6, 5], [5, 2], [2, 3], [3, 0], [4, 5], [0, 6]];
    links.forEach(([a, bb], li) => { const kk = easeOut(prog(E.lt, 0.8 + li * 0.18, 1.5 + li * 0.18)); S.World.string(c, { x: pos[a].x, y: pos[a].y - 120 }, { x: pos[bb].x, y: pos[bb].y - 120 }, kk, BLOOD, 40 + li * 6, E.t); });
    cast.forEach((m, i) => {
      const a = easeOut4(prog(E.lt, i * 0.12, i * 0.12 + 0.5)), p = pos[i];
      c.save(); c.globalAlpha = a;
      S.drawCard(c, m, { x: p.x, y: p.y - (1 - a) * 40, s: 0.95, rot: p.r, dead: !!E.state.dead[m.seat], known: S.revealedOf(E.state).has(m.seat) });
      S.World.pin(c, { x: p.x, y: p.y - 150 });
      c.restore();
    });
    c.restore();
    caption(c, E, b.caption, 100, false);
  };

  // newspaper: spins in then lands on the headline
  const newspaper = (c, E) => {
    const b = E.B.beat, k = prog(E.lt, 0, Math.min(2.4, E.dur * 0.5));
    const e = easeOut4(k);
    c.fillStyle = '#060606'; c.fillRect(0, 0, W, H);
    const g = c.createRadialGradient(W / 2, H / 2, 50, W / 2, H / 2, 900); g.addColorStop(0, '#3a3a38'); g.addColorStop(1, '#050505'); c.fillStyle = g; c.fillRect(0, 0, W, H);
    S.FX.blinds(c, E.t, 0.4, -0.3);
    const rot = lerp(Math.PI * 6 + 0.4, -0.035, e), sc = lerp(0.1, 1, e) * (1 + 0.04 * prog(E.lt, 2.4, E.dur));
    const blur = (1 - e) * 10;
    c.save(); c.translate(W / 2, H / 2 - 70); c.rotate(rot); c.scale(sc * 0.84, sc * 0.84);
    if (blur > 0.5) c.filter = `blur(${blur}px)`;
    const pw = 1000, ph = 1020;
    c.shadowColor = 'rgba(0,0,0,0.85)'; c.shadowBlur = 60; c.shadowOffsetY = 26;
    c.fillStyle = '#d7d1bf'; c.fillRect(-pw / 2, -ph / 2, pw, ph); c.shadowBlur = 0; c.shadowOffsetY = 0;
    c.save(); c.beginPath(); c.rect(-pw / 2, -ph / 2, pw, ph); c.clip(); c.translate(-pw / 2, -ph / 2);
    // paper stains
    const r = S.rng(3);
    for (let i = 0; i < 40; i++) { c.fillStyle = `rgba(90,70,30,${r() * 0.05})`; c.beginPath(); c.arc(r() * pw, r() * ph, 20 + r() * 80, 0, 6.3); c.fill(); }
    const ink = '#16150f';
    // masthead
    c.fillStyle = ink; c.textAlign = 'center'; c.font = S.font(80, S.F.limelight); c.fillText('THE PADRINO GAZETTE', pw / 2, 120);
    c.fillRect(34, 140, pw - 68, 4); c.fillRect(34, 150, pw - 68, 1.5);
    c.font = S.font(17, S.F.courier, 'bold'); c.textAlign = 'left'; c.fillText('VOL. CXVII · No. 4', 34, 176); c.textAlign = 'center'; c.fillText('LATE CITY EDITION · FIVE CENTS', pw / 2, 176); c.textAlign = 'right'; c.fillText('TUESDAY, NOVEMBER 16', pw - 34, 176);
    c.fillRect(34, 186, pw - 68, 2);
    // headline
    const hl = (b.caption || 'EXTRA').toUpperCase();
    const f = S.fit(c, hl, S.F.bebas, '', pw - 90, 220, 150, 60, 0.98, 3);
    c.font = S.font(f.px, S.F.bebas); c.textAlign = 'center';
    f.lines.forEach((ln, i) => c.fillText(ln, pw / 2, 215 + f.px * 0.82 + i * f.px * f.lh));
    const hy = 215 + f.lines.length * f.px * f.lh + 20;
    c.fillRect(34, hy, pw - 68, 3);
    // halftone photo of a card + columns
    const photoW = 380, photoH = 300, phx = 34, phy = hy + 24;
    c.fillStyle = '#2a2a28'; c.fillRect(phx, phy, photoW, photoH);
    const seat = (E.state.alive.find((s) => S.TL.cast.find((m) => m.seat === s && m.role === 'DETECTIVE')) || E.state.alive[0]);
    const m = S.castBy[seat] || S.TL.cast[0];
    const lg = S.logo[m.seat];
    c.save(); c.beginPath(); c.rect(phx, phy, photoW, photoH); c.clip();
    const bg = c.createRadialGradient(phx + 190, phy + 130, 10, phx + 190, phy + 130, 260); bg.addColorStop(0, '#8d8b84'); bg.addColorStop(1, '#2d2c29'); c.fillStyle = bg; c.fillRect(phx, phy, photoW, photoH);
    c.drawImage(lg.gray, phx + 100, phy + 40, 180, 180);
    // halftone dots overlay (dark dots on lighter)
    c.fillStyle = 'rgba(15,14,10,0.75)';
    for (let y = 0; y < photoH; y += 7) for (let x = 0; x < photoW; x += 7) { const rr = 0.4 + 2.6 * S.h2(x * 3, y * 5) * (0.4 + 0.6 * (y / photoH)); c.beginPath(); c.arc(phx + x + (y / 7 % 2) * 3.5, phy + y, rr, 0, 6.3); c.fill(); }
    c.restore();
    c.strokeStyle = ink; c.lineWidth = 2; c.strokeRect(phx, phy, photoW, photoH);
    c.font = S.font(15, S.F.courier); c.textAlign = 'left'; c.fillStyle = ink; c.fillText(`${m.model_name} (${m.seat}), photographed at the table.`, phx, phy + photoH + 22);
    // body columns of tiny filler
    const words = 'the town council met late into the evening as rumours spread through the district while officers questioned witnesses about the events at the card table where seven players sat beneath a single lamp and none would say who had fired the shot nor who had held the cards'.split(' ');
    const rnd = S.rng(S.strHash(b.id));
    c.font = S.font(15, S.F.play); c.textAlign = 'left';
    const colW = 246, gx = phx + photoW + 30;
    const col = (x, y0, y1, hy2) => {
      let y = y0, line = '';
      while (y < y1) { line = ''; while (S.measure(c.font, line + ' w') < colW) line += (line ? ' ' : '') + words[(rnd() * words.length) | 0]; c.fillText(line, x, y); y += 19; }
    };
    col(gx, phy + 14, hy + 24 + photoH + 10);
    col(gx + colW + 22, phy + 14, hy + 24 + photoH + 10);
    // lower columns
    c.fillRect(34, phy + photoH + 40, pw - 68, 2);
    const cw3 = (pw - 68 - 48) / 3;
    for (let i = 0; i < 3; i++) {
      const x = 34 + i * (cw3 + 24), y0 = phy + photoH + 72;
      c.font = S.font(22, S.F.bebas); c.fillText(['POLICE BAFFLED', 'DOCTOR SPEAKS', 'WEATHER: RAIN'][i], x, y0 - 12);
      c.font = S.font(14, S.F.play);
      let y = y0 + 10; while (y < ph - 20) { let ln = ''; while (S.measure(c.font, ln + ' w') < cw3) ln += (ln ? ' ' : '') + words[(rnd() * words.length) | 0]; c.fillText(ln, x, y); y += 17.5; }
    }
    c.restore();
    c.restore();
    // paper vignette
    c.save(); c.globalCompositeOperation = 'multiply'; c.restore();
  };

  // ---- verdict ----------------------------------------------------------------------------
  SC.verdict = (c, E) => {
    const b = E.B.beat, town = b.winner === 'TOWN', vm = E.B.marks.find((q) => q.kind === 'verdict');
    const vt = vm ? E.t - vm.t : E.lt - 1;
    // all cards reveal their true roles on a table
    const flipStart = vm ? vm.t + 0.3 : E.B.t0 + 1.3;
    const flips = {};
    S.TL.cast.forEach((m, i) => { flips[m.seat] = prog(E.t - flipStart, i * 0.18, i * 0.18 + 0.6); });
    S.tableScene(c, E, { place: { cx: 960, cy: 548, k: 0.78 }, dark: 0.82, flip: flips, blinds: 0.4 });
    const gr = c.createLinearGradient(0, 0, 0, 320); gr.addColorStop(0, 'rgba(0,0,0,0.92)'); gr.addColorStop(1, 'rgba(0,0,0,0)'); c.fillStyle = gr; c.fillRect(0, 0, W, 320);
    // mafia cards get blood glow after flip
    c.fillStyle = `rgba(0,0,0,${0.35 * smooth(prog(vt, 0, 0.6))})`; c.fillRect(0, 0, W, 200);
    // banner
    const a = easeOut4(prog(vt, 0, 0.5));
    const txt = town ? 'THE TOWN WINS' : 'THE MAFIA WINS';
    c.save();
    const cy = 150;
    c.globalAlpha = Math.max(0, a);
    const sc = lerp(1.35, 1, a);
    c.translate(W / 2, cy); c.scale(sc, sc);
    c.font = S.font(150, S.F.bebas);
    c.fillStyle = town ? '#f3f1e8' : '#ff3a56'; c.shadowColor = town ? 'rgba(255,255,255,0.5)' : 'rgba(179,18,46,0.9)'; c.shadowBlur = 60;
    S.spaced(c, txt, 0, 0, 22, 'center'); c.shadowBlur = 0;
    c.fillStyle = town ? 'rgba(240,238,230,0.8)' : BLOOD; c.fillRect(-520 * a, 28, 1040 * a, 4);
    c.font = S.font(28, S.F.courier, 'bold'); c.fillStyle = '#b8b6ac'; S.spaced(c, (b.reason || '').replace(/_/g, ' '), 0, 74, 10, 'center');
    c.restore();
    // gavel
    if (vm) {
      const g = vt;
      const hit = prog(g, -0.3, 0.0);
      const ang = g < 0 ? lerp(-1.2, 0.1, easeIn(prog(g, -0.35, 0))) : lerp(0.1, -0.35, easeOut(prog(g, 0.05, 0.5)));
      const shake = g >= 0 ? Math.exp(-g * 10) : 0;
      if (g > -0.4 && g < 1.8) {
        const al = 1 - smooth(prog(g, 1.2, 1.8));
        c.save(); c.globalAlpha = al * smooth(prog(g, -0.4, -0.2)); c.translate(1560, 760); c.rotate(ang);
        c.fillStyle = '#4a4a47'; c.fillRect(-14, -10, 28, 300);
        c.fillStyle = '#8d8b84'; c.fillRect(-90, -50, 180, 90); c.fillStyle = '#2a2a28'; c.fillRect(-90, -50, 14, 90); c.fillRect(76, -50, 14, 90);
        c.restore();
        c.save(); c.globalAlpha = al; c.fillStyle = '#2a2a28'; c.beginPath(); c.ellipse(1480, 1010, 150, 26, 0, 0, 6.3); c.fill(); c.restore();
      }
      if (g >= 0 && g < 0.6) { c.fillStyle = `rgba(255,255,255,${0.4 * Math.exp(-g * 12)})`; c.fillRect(0, 0, W, H); }
    }
    if (b.caption) { const ca = smooth(prog(vt, 1.2, 2)); c.globalAlpha = ca; c.font = S.font(34, S.F.play, 'italic'); c.fillStyle = '#d6d4c9'; S.spaced(c, b.caption, W / 2, 1010, 2, 'center'); c.globalAlpha = 1; }
  };
  const easeIn = (x) => S.easeIn(x);

  // ---- outro -------------------------------------------------------------------------------
  SC.outro = (c, E) => {
    const b = E.B.beat;
    c.fillStyle = '#050505'; c.fillRect(0, 0, W, H);
    c.save(); S.camera(c, E, { zoom0: 1.0, zoom1: 1.05 }); S.World.roofs(c, E.t, { parallax: 0.2 }); c.restore();
    c.fillStyle = 'rgba(0,0,0,0.72)'; c.fillRect(0, 0, W, H);
    // credits only: no stats, no notes (those belong in the write-up). Facts on old timelines are ignored.
    const credits = b.credits || [], factT = 0.2;
    // rolling credits: a heading gets extra room, blank lines are short gaps
    const ct = E.lt - (factT - 0.2);
    if (ct > 0 && credits.length) {
      const rows = []; let yy = 0;
      credits.forEach((ln, i) => {
        if (!ln) { yy += 44; return; }
        const head = i === 0;
        rows.push({ ln, y: yy, head });
        yy += head ? 190 : 78;
      });
      const total = yy, start = H - 190, end = H / 2 - (total - 78); // last line parks mid-screen
      const travel = Math.max(4, E.dur - factT - 2.4);
      const y0 = lerp(start, end, prog(ct, 0, travel));
      c.save();
      rows.forEach((r) => {
        const y = y0 + r.y;
        if (y < -120 || y > H + 120) return;
        const edge = Math.min(smooth(prog(y, -20, 170)), 1 - smooth(prog(y, H - 170, H + 20)));
        c.globalAlpha = edge * smooth(prog(ct, 0, 0.5));
        if (r.head) { c.font = S.font(104, S.F.limelight); c.fillStyle = '#f3f1e8'; c.shadowColor = 'rgba(255,255,255,0.3)'; c.shadowBlur = 30; S.spaced(c, r.ln.toUpperCase(), W / 2, y + 40, 10, 'center'); c.shadowBlur = 0; }
        else { c.font = S.font(34, S.F.bebas); c.fillStyle = '#cfcdc4'; S.spaced(c, r.ln.toUpperCase(), W / 2, y, 8, 'center'); }
      });
      c.restore();
    }
    S.FX.smoke(c, E.t, 0.12);
  };
})();
