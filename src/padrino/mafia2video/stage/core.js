// core.js: namespace, math, seeded PRNG, noise textures, text helpers.
// Everything here is deterministic: no Date, no Math.random, no rAF.
(function () {
  const S = (window.S = {});
  S.scenes = {};
  S.W = 1920;
  S.H = 1080;

  // ---- math -------------------------------------------------------------
  S.clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  S.lerp = (a, b, k) => a + (b - a) * k;
  S.prog = (t, a, b) => S.clamp((t - a) / (b - a));
  S.smooth = (x) => { x = S.clamp(x); return x * x * (3 - 2 * x); };
  S.easeOut = (x) => 1 - Math.pow(1 - S.clamp(x), 3);
  S.easeOut4 = (x) => 1 - Math.pow(1 - S.clamp(x), 4);
  S.easeIn = (x) => Math.pow(S.clamp(x), 3);
  S.easeInOut = (x) => { x = S.clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
  S.easeOutBack = (x) => { x = S.clamp(x); const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); };
  S.easeOutElastic = (x) => { x = S.clamp(x); if (x === 0 || x === 1) return x; return Math.pow(2, -9 * x) * Math.sin((x * 10 - 0.75) * (2 * Math.PI / 3)) + 1; };
  // slam: overshoots then settles (for stamps): scale 1.8 -> 1 with tiny bounce
  S.slam = (x) => { x = S.clamp(x); return x < 0.6 ? S.lerp(2.2, 0.94, S.easeIn(x / 0.6)) : S.lerp(0.94, 1, S.smooth((x - 0.6) / 0.4)); };

  // ---- seeded randomness ------------------------------------------------
  S.h1 = (n) => {
    n = Math.imul(n ^ (n >>> 16), 0x45d9f3b);
    n = Math.imul(n ^ (n >>> 16), 0x45d9f3b);
    n ^= n >>> 16;
    return (n >>> 0) / 4294967296;
  };
  S.h2 = (a, b) => S.h1(Math.imul(a | 0, 0x9e3779b1) ^ Math.imul((b | 0) + 0x7f4a7c15, 0x85ebca6b));
  S.rng = (seed) => {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  };
  S.strHash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };
  // smooth 1-D value noise from the integer hash (for drift / flicker / weave)
  S.n1 = (x, seed = 0) => {
    const i = Math.floor(x), f = x - i, u = f * f * (3 - 2 * f);
    return S.lerp(S.h2(i, seed), S.h2(i + 1, seed), u) * 2 - 1;
  };

  // ---- canvases ---------------------------------------------------------
  S.mk = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };

  // Tileable fBm value-noise texture. Returns canvas with white pixels, alpha = shaped noise.
  S.noiseTex = (size, seed, octaves, base, lo, hi) => {
    const rnd = S.rng(seed);
    const grids = [];
    for (let o = 0; o < octaves; o++) {
      const n = base << o;
      const g = new Float32Array(n * n);
      for (let i = 0; i < g.length; i++) g[i] = rnd();
      grids.push({ n, g });
    }
    const c = S.mk(size, size), ctx = c.getContext('2d');
    const img = ctx.createImageData(size, size), d = img.data;
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        let v = 0, amp = 0.5, tot = 0;
        for (let o = 0; o < octaves; o++) {
          const { n, g } = grids[o];
          const fx = (x / size) * n, fy = (y / size) * n;
          const x0 = Math.floor(fx), y0 = Math.floor(fy);
          const tx = fx - x0, ty = fy - y0;
          const ux = tx * tx * (3 - 2 * tx), uy = ty * ty * (3 - 2 * ty);
          const xa = x0 % n, xb = (x0 + 1) % n, ya = y0 % n, yb = (y0 + 1) % n;
          const a = S.lerp(g[ya * n + xa], g[ya * n + xb], ux);
          const b = S.lerp(g[yb * n + xa], g[yb * n + xb], ux);
          v += S.lerp(a, b, uy) * amp;
          tot += amp;
          amp *= 0.5;
        }
        v /= tot;
        const k = S.smooth((v - lo) / (hi - lo));
        const p = (y * size + x) * 4;
        d[p] = d[p + 1] = d[p + 2] = 255;
        d[p + 3] = Math.round(k * 255);
      }
    }
    ctx.putImageData(img, 0, 0);
    return c;
  };

  // ---- text -------------------------------------------------------------
  S.F = {
    bebas: 'Bebas Neue', limelight: 'Limelight', play: 'Playfair Display', elite: 'Special Elite',
    courier: 'Courier Prime', hand: 'Caveat',
  };
  S.font = (px, fam, style = '') => `${style ? style + ' ' : ''}${px}px "${fam}", serif`;
  const meas = S.mk(8, 8).getContext('2d');
  S.measure = (font, text, ls = 0) => { meas.font = font; meas.letterSpacing = ls + 'px'; return meas.measureText(text).width; };

  // Greedy wrap at maxW using ctx.font, then shrink the width until the line count would grow:
  // balanced lines, no one-word widows.
  S.wrap = (ctx, text, maxW) => {
    const greedy = (w) => {
      const out = [];
      for (const para of String(text).split('\n')) {
        let line = '';
        for (const word of para.split(/\s+/).filter(Boolean)) {
          const test = line ? line + ' ' + word : word;
          if (line && ctx.measureText(test).width > w) { out.push(line); line = word; } else line = test;
        }
        out.push(line);
      }
      return out;
    };
    const base = greedy(maxW);
    if (base.length < 2) return base;
    let lo = maxW * 0.5, hi = maxW, best = base;
    for (let i = 0; i < 9; i++) {
      const mid = (lo + hi) / 2, r = greedy(mid);
      if (r.length <= base.length) { best = r; hi = mid; } else lo = mid;
    }
    // never wider than maxW even if a single word is wider than the box (hard break)
    return best;
  };

  // Find the largest font size in [minPx,maxPx] where the text fits maxW x maxH in <= maxLines.
  S.fit = (ctx, text, fam, style, maxW, maxH, maxPx, minPx, lh = 1.28, maxLines = 99) => {
    for (let px = maxPx; px >= minPx; px -= 2) {
      ctx.font = S.font(px, fam, style);
      const lines = S.wrap(ctx, text, maxW);
      if (lines.length <= maxLines && lines.length * px * lh <= maxH) return { px, lines, lh };
    }
    ctx.font = S.font(minPx, fam, style);
    return { px: minPx, lines: S.wrap(ctx, text, maxW), lh };
  };

  // Split wrapped lines into pages of <= perPage lines; returns {pages, starts[], total} where
  // starts are cumulative char offsets so a typewriter can pick page + visible chars.
  S.paginate = (lines, perPage) => {
    const pages = [], starts = [];
    let acc = 0;
    for (let i = 0; i < lines.length; i += perPage) {
      const pg = lines.slice(i, i + perPage);
      pages.push(pg);
      starts.push(acc);
      acc += pg.join(' ').length + 1;
    }
    return { pages, starts, total: acc };
  };
  S.typewriter = (pag, nChars) => {
    let pi = 0;
    for (let i = 0; i < pag.pages.length; i++) if (nChars >= pag.starts[i]) pi = i;
    let left = nChars - pag.starts[pi];
    const vis = pag.pages[pi].map((ln) => { const s = ln.slice(0, Math.max(0, left)); left -= ln.length + 1; return s; });
    return { page: pi, lines: pag.pages[pi], visible: vis, pageCount: pag.pages.length };
  };

  // Draw text with tracking. align 'left'|'center'|'right'. Compensates canvas letterSpacing trailing gap.
  S.spaced = (ctx, text, x, y, ls = 0, align = 'left') => {
    ctx.letterSpacing = ls + 'px';
    ctx.textAlign = align === 'center' ? 'center' : align === 'right' ? 'right' : 'left';
    const dx = align === 'center' ? ls / 2 : align === 'right' ? ls : 0;
    ctx.fillText(text, x + dx, y);
    ctx.letterSpacing = '0px';
  };
  S.strokeSpaced = (ctx, text, x, y, ls = 0, align = 'left') => {
    ctx.letterSpacing = ls + 'px';
    ctx.textAlign = align === 'center' ? 'center' : align === 'right' ? 'right' : 'left';
    const dx = align === 'center' ? ls / 2 : align === 'right' ? ls : 0;
    ctx.strokeText(text, x + dx, y);
    ctx.letterSpacing = '0px';
  };

  S.rr = (ctx, x, y, w, h, r) => { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); };
  S.hex = (hex, a = 1) => {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  };
  S.mix = (hex, k) => { // mix colour with black (k<1) or white (k>1)
    const n = parseInt(hex.slice(1), 16);
    let r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    const f = (v) => Math.round(S.clamp(k <= 1 ? v * k : v + (255 - v) * (k - 1), 0, 255));
    return `rgb(${f(r)},${f(g)},${f(b)})`;
  };
  S.BLOOD = '#B3122E';
  S.PAPER = '#d9d5c9';
  S.INK = '#15140f';
})();
