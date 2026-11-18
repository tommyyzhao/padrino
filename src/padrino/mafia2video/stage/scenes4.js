// scenes4.js: backroom eavesdrop, nomination, trial. Same grammar as the vote: amber = ballot machinery,
// red/blue = team, brand colour = lab only.
(function () {
  const { W, H, clamp, lerp, smooth, easeOut, easeOut4, prog } = S;
  const SC = S.scenes;
  const seatIdx = (seat) => S.TL.cast.findIndex((m) => m.seat === seat);
  const castOf = (seat) => S.castBy[seat];
  const nonNarr = (E) => E.clips.filter((q) => q.speaker !== 'narrator');
  S.phaseNice = (p) => {
    const m = /^(DAY|NIGHT)_(\d+)(?:_\w*?ROUND_(\d+))?/.exec(p || '');
    return m ? `${m[1]} ${m[2]}${m[3] ? ' · ROUND ' + m[3] : ''}` : String(p || '').replace(/_/g, ' ');
  };

  // underline every complete seat mention in the visible text in that seat's TEAM colour:
  // the viewer sees, as the sentence is typed, whether the speaker is naming a Mafia or a Town seat.
  S.mentionMarks = (c, tw, f, x, y, lh) => {
    const font = c.font;
    tw.visible.forEach((ln, i) => {
      const re = /\bP0?\d\b|\bP\d{2}\b/g; let m;
      while ((m = re.exec(ln))) {
        const seat = m[0].length === 2 ? 'P0' + m[0][1] : m[0], cm = castOf(seat); if (!cm) continue;
        const x0 = x + S.measure(font, ln.slice(0, m.index)), w = S.measure(font, m[0]), yy = y + i * f.px * lh + f.px * 0.16;
        c.save(); c.strokeStyle = S.isMafia(cm) ? S.C.MAFIA_HI : S.C.TOWN_HI; c.lineWidth = 3.5; c.lineCap = 'round'; c.beginPath();
        for (let k = 0; k <= w; k += 4) { const py = yy + Math.sin(k * 0.55) * 1.6; k ? c.lineTo(x0 + k, py) : c.moveTo(x0, py); }
        c.stroke(); c.restore();
      }
    });
  };

  // ---- backroom eavesdrop ------------------------------------------------------------------------
  SC.mafia_chat = (c, E) => {
    const b = E.B.beat, msgs = b.messages || [], clips = nonNarr(E);
    const slot = (i) => {
      const q = clips[i];
      if (q) return { t0: q.t0 - 0.3, t1: q.t1 };
      const n = Math.max(1, msgs.length), span = (E.dur - 1.2) / n;
      return { t0: E.B.t0 + 0.6 + i * span, t1: E.B.t0 + 0.6 + (i + 1) * span - 0.2 };
    };
    let cur = -1; msgs.forEach((_, i) => { if (E.t >= slot(i).t0) cur = i; });
    if (S.audit) msgs.forEach((mm) => { if (E.state.dead[mm.seat]) S.audit.errors.push(`dead seat ${mm.seat} speaks in ${b.id}`); });
    S.World.backroom(c, E.t);
    const tin = easeOut4(prog(E.lt, 0, 0.7));
    // who sits at this table: every Mafia seat, alive or not (the dead partner stays as an empty chair)
    const mafia = S.TL.cast.filter((m) => S.isMafia(m));
    const left = mafia[0], right = mafia[1];
    const spk = cur >= 0 ? msgs[cur].seat : null;
    const level = E.voice && E.voice.speaker === spk ? E.voice.level : 0;
    const cardAt = (m, x, rot) => {
      if (!m) return;
      const dead = !!E.state.dead[m.seat];
      c.save(); c.globalAlpha = tin;
      S.drawCard(c, m, { x, y: 420 + (1 - tin) * 40, s: 0.92 + (m.seat === spk ? level * 0.03 : 0), rot, dead, known: S.revealedOf(E.state).has(m.seat), glow: m.seat === spk ? level * 0.7 : 0, dim: m.seat === spk || spk == null ? 0 : 0.35 });
      if (dead) S.drawPlacard(c, x, 640, 'EMPTY CHAIR', 1, '#c9a0a0', 30);
      c.restore();
    };
    cardAt(left, 235, -0.03); cardAt(right, 1685, 0.03);
    // transcript panel
    const px = 470, pw = 980, py = 170;
    c.save(); c.globalAlpha = tin;
    // header: bugged channel
    c.fillStyle = 'rgba(14,4,6,0.9)'; c.fillRect(px, py, pw, 60);
    c.strokeStyle = 'rgba(255,90,100,0.7)'; c.lineWidth = 2; c.strokeRect(px, py, pw, 60);
    const blink = Math.floor(S.FX.fi(E.t) / 15) % 2 === 0;
    c.fillStyle = blink ? S.C.MAFIA_HI : '#5a1a22'; c.beginPath(); c.arc(px + 32, py + 30, 10, 0, 6.3); c.fill();
    c.font = S.font(30, S.F.bebas); c.fillStyle = '#f3dcdc'; c.textAlign = 'left';
    S.spaced(c, `BUGGED · THE BACKROOM · ${S.phaseNice(b.phase)}`, px + 58, py + 41, 4);
    c.font = S.font(20, S.F.courier, 'bold'); c.fillStyle = '#c98a90'; S.spaced(c, 'THE TOWN CANNOT HEAR THIS', px + pw - 20, py + 38, 3, 'right');
    // log ribbons: the last three messages before the live one
    const prior = msgs.slice(Math.max(0, cur - 3), Math.max(0, cur));
    prior.forEach((mm, i) => {
      const m = castOf(mm.seat), y = py + 78 + i * 50, age = prior.length - i;
      c.save(); c.globalAlpha *= 0.85 - age * 0.15;
      c.fillStyle = 'rgba(30,10,12,0.9)'; c.fillRect(px, y, pw, 42);
      c.fillStyle = S.isMafia(m) ? S.C.MAFIA : S.C.TOWN; c.fillRect(px, y, 8, 42);
      S.drawChip(c, m, px + 36, y + 21, 15);
      c.font = S.font(21, S.F.elite); c.fillStyle = '#d9b8b8'; c.textAlign = 'left';
      let t = mm.text.replace(/\s+/g, ' '); while (S.measure(c.font, t + '…') > pw - 120 && t.length > 8) t = t.slice(0, -4);
      S.spaced(c, t + (t.length < mm.text.length ? '…' : ''), px + 64, y + 28, 0);
      c.restore();
    });
    // the live message
    if (cur >= 0) {
      const mm = msgs[cur], m = castOf(mm.seat), sl = slot(cur), isLeft = m === left;
      c.font = S.font(34, S.F.elite); const nlin = Math.min(7, S.fit(c, mm.text, S.F.elite, '', pw - 80, 7 * 34 * 1.42, 34, 22, 1.42, 7).lines.length);
      const by = py + 78 + Math.max(0, prior.length) * 50 + 14, bh = Math.max(240, 132 + nlin * 34 * 1.42 + 30);
      const nF = prog(E.t, sl.t0 + 0.3, sl.t1);
      c.fillStyle = 'rgba(23,9,11,0.94)'; c.fillRect(px, by, pw, bh);
      c.fillStyle = S.isMafia(m) ? S.C.MAFIA : S.C.TOWN; c.fillRect(isLeft ? px : px + pw - 10, by, 10, bh);
      // speech tail toward the speaker's portrait
      c.fillStyle = 'rgba(23,9,11,0.94)'; c.beginPath();
      if (isLeft) { c.moveTo(px, by + 60); c.lineTo(px - 34, by + 90); c.lineTo(px, by + 112); } else { c.moveTo(px + pw, by + 60); c.lineTo(px + pw + 34, by + 90); c.lineTo(px + pw, by + 112); }
      c.fill();
      c.textAlign = 'left'; c.font = S.font(34, S.F.bebas); c.fillStyle = '#f3dcdc';
      S.spaced(c, S.dname(m).toUpperCase(), px + 36, by + 46, 3);
      const w1 = S.measure(c.font, S.dname(m).toUpperCase(), 3);
      S.rolePill(c, m, px + 36 + w1 + 22, by + 12, 40, { hatch: !S.revealedOf(E.state).has(m.seat) });
      c.font = S.font(18, S.F.courier, 'bold'); c.fillStyle = '#b97278'; S.spaced(c, `MESSAGE ${cur + 1} OF ${msgs.length}`, px + pw - 24, by + 40, 3, 'right');
      c.fillStyle = 'rgba(179,18,46,0.6)'; c.fillRect(px + 36, by + 62, pw - 72, 2);
      const r = S.typeText(c, mm.text, S.F.elite, '', '#f3dcdc', px + 36, by + 112, pw - 80, 7, 34, 22, 1.42, nF, { caret: '#f3dcdc', t: E.t, after: S.mentionMarks });
      if (r.pageCount > 1) { c.font = S.font(18, S.F.elite); c.fillStyle = '#b97278'; S.spaced(c, `${r.page + 1}/${r.pageCount}`, px + pw - 24, by + bh - 16, 2, 'right'); }
    }
    c.restore();
    // the town sleeps: the viewer's vantage point. They know who is who; the sleepers do not.
    const sleepers = S.TL.cast.filter((m) => !S.isMafia(m) && !E.state.dead[m.seat]);
    c.save(); c.globalAlpha = tin;
    c.font = S.font(24, S.F.bebas); c.fillStyle = '#b3a9aa'; c.textAlign = 'center'; S.spaced(c, 'THE TOWN SLEEPS · THEY HEAR NOTHING', W / 2, 838, 8, 'center');
    const n = sleepers.length, gap = 168, x0 = W / 2 - (n - 1) * gap / 2;
    // 0.72 keeps the name >= 22px and the role word >= 25px on the 1080p canvas
    sleepers.forEach((m, i) => S.drawTag(c, m, { x: x0 + i * gap, y: 955, s: 0.72, rot: 0, dead: false, known: false, dim: 0.18 }));
    c.restore();
    S.FX.smoke(c, E.t, 0.1);
  };

  // ---- trial: nominee in the dock, a verdict token per juror ------------------------------------------
  SC.trial = (c, E) => {
    const b = E.B.beat, nominee = b.nominee || b.eliminated || b.target, nm = castOf(nominee), tin = easeOut4(prog(E.lt, 0, 0.7));
    c.fillStyle = '#0c0c0b'; c.fillRect(0, 0, W, H);
    const g = c.createRadialGradient(560, 480, 60, 560, 480, 1100); g.addColorStop(0, '#3a3a36'); g.addColorStop(0.6, '#181816'); g.addColorStop(1, '#050505'); c.fillStyle = g; c.fillRect(0, 0, W, H);
    S.FX.blinds(c, E.t, 0.55, -0.18); S.FX.smoke(c, E.t, 0.16);
    // marks: trial_vote marks carry the verdict in `value`; fall back to b.votes spread over the beat
    let vs = E.B.marks.filter((m) => m.kind === 'trial_vote').map((m) => ({ voter: m.seat, v: m.value || null, t: m.t }));
    if (!vs.length) vs = (b.votes || []).map((q, i) => ({ voter: q.voter, v: q.verdict || null, t: E.B.t0 + 1.2 + i * 0.7 }));
    const land = vs.filter((q) => E.t >= q.t);
    const col = (k) => land.filter((q) => (q.v || 'abstain') === k);
    const cols = [{ k: 'innocent', x: 1130, title: 'INNOCENT', sub: 'SPARE HIM' }, { k: 'guilty', x: 1600, title: 'GUILTY', sub: 'CONDEMN' }];
    // dock
    c.save(); c.globalAlpha = tin;
    S.drawCard(c, nm, { x: 470, y: 520 + (1 - tin) * 50, s: 1.3, rot: -0.02, dead: false, known: S.revealedOf(E.state).has(nominee), glow: 0.25 });
    S.drawPlacard(c, 470, 224, 'ON TRIAL', 1, S.C.TWINE, 44);
    c.restore();
    // columns
    const tot = { innocent: col('innocent').length, guilty: col('guilty').length };
    const resolved = E.B.marks.find((m) => m.kind === 'tally'), res = resolved ? E.t >= resolved.t : (vs.length && E.t >= Math.max(...vs.map((q) => q.t)) + 1.2);
    const condemned = b.outcome ? b.outcome === 'eliminated' : !!b.eliminated;
    cols.forEach((o) => {
      const win = res && ((o.k === 'guilty') === condemned);
      c.save(); c.globalAlpha = tin;
      c.fillStyle = 'rgba(8,8,8,0.82)'; c.fillRect(o.x - 210, 200, 420, 560);
      c.strokeStyle = win ? S.C.TWINE : 'rgba(220,214,200,0.4)'; c.lineWidth = win ? 4 : 2; c.strokeRect(o.x - 210, 200, 420, 560);
      // icon: guilty = filled hexagon with a cross; innocent = open ring with a tick (shape differs, not just colour)
      c.save(); c.translate(o.x - 150, 262);
      if (o.k === 'guilty') { c.beginPath(); for (let i = 0; i < 6; i++) { const a = i * Math.PI / 3 + Math.PI / 6; c.lineTo(Math.cos(a) * 30, Math.sin(a) * 30); } c.closePath(); c.fillStyle = S.C.TWINE; c.fill(); c.strokeStyle = '#17140c'; c.lineWidth = 6; c.lineCap = 'round'; c.beginPath(); c.moveTo(-12, -12); c.lineTo(12, 12); c.moveTo(12, -12); c.lineTo(-12, 12); c.stroke(); }
      else { c.strokeStyle = '#f1efe6'; c.lineWidth = 5; c.lineCap = 'round'; c.beginPath(); c.arc(0, 0, 28, 0, 6.3); c.stroke(); c.beginPath(); c.moveTo(-13, 2); c.lineTo(-3, 13); c.lineTo(15, -11); c.stroke(); }
      c.restore();
      c.font = S.font(54, S.F.bebas); c.fillStyle = win ? S.C.TWINE : '#f1efe6'; c.textAlign = 'left'; S.spaced(c, o.title, o.x - 100, 280, 5);
      c.font = S.font(22, S.F.courier, 'bold'); c.fillStyle = '#a9a79d'; S.spaced(c, o.sub, o.x - 100, 312, 5);
      c.font = S.font(150, S.F.bebas); c.fillStyle = win ? S.C.TWINE : '#e8e6df'; S.spaced(c, String(tot[o.k]), o.x + 190, 480, 0, 'right');
      col(o.k).forEach((q, j) => {
        const mk = vs.find((z) => z.voter === q.voter), gg = S.easeOutBack(prog(E.t - mk.t, 0, 0.3)), cm = castOf(q.voter);
        const x = o.x - 150 + (j % 4) * 100, y = 560 + ((j / 4) | 0) * 100;
        S.drawChip(c, cm, x, y, 32 * gg);
        c.font = S.font(22, S.F.bebas); c.fillStyle = S.isMafia(cm) ? '#ff6a80' : '#9cc0dc'; c.globalAlpha = tin * gg; S.spaced(c, q.voter, x, y + 56, 2, 'center'); c.globalAlpha = tin;
      });
      c.restore();
    });
    const ab = col('abstain');
    if (ab.length) {
      c.save(); c.globalAlpha = tin; ab.forEach((q, j) => { const mk = vs.find((z) => z.voter === q.voter); S.drawAbstain(c, 1365, 800 + j * 56, prog(E.t - mk.t, 0, 0.3)); S.drawChip(c, castOf(q.voter), 1250, 800 + j * 56, 20); }); c.restore();
    }
    E.banner = res;
    if (res) {
      const a2 = smooth(prog(E.t - (resolved ? resolved.t : Math.max(...vs.map((q) => q.t)) + 1.2), 0.1, 0.6));
      c.save(); c.globalAlpha = a2; c.fillStyle = 'rgba(0,0,0,0.8)'; c.fillRect(0, 905, W, 120); c.fillStyle = condemned ? S.C.TWINE : '#cfcdc4'; c.fillRect(0, 905, W, 3);
      c.font = S.font(74, S.F.bebas); c.fillStyle = '#f1efe6'; c.shadowColor = condemned ? 'rgba(236,213,138,0.5)' : 'rgba(255,255,255,0.2)'; c.shadowBlur = 30;
      S.spaced(c, condemned ? `${S.dname(nm).toUpperCase()}  CONDEMNED  ·  ${tot.guilty}–${tot.innocent}` : `ACQUITTED  ·  ${tot.innocent}–${tot.guilty}`, W / 2, 988, 10, 'center');
      c.restore();
    }
    S.drawPlacard(c, 960, 60, `${S.phaseNice(b.phase)} · THE TRIAL`, tin, S.C.TWINE, 30);
  };
})();
