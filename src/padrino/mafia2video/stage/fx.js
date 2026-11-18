// fx.js: film look. Grain, dust, scratches, vignette, blinds, smoke, rain, lamp, weave.
// All pure functions of (t, frame index). Textures are generated once from fixed seeds.
(function () {
  const { W, H, clamp, lerp, h1, h2, n1, mk } = S;
  const FX = (S.FX = {});
  const cache = {};

  FX.init = () => {
    // grain: 8 tiles of 384^2 gray noise, mean 0.5
    cache.grain = [];
    for (let k = 0; k < 8; k++) {
      const c = mk(384, 384), x = c.getContext('2d'), im = x.createImageData(384, 384), r = S.rng(1000 + k);
      for (let i = 0; i < 384 * 384; i++) {
        const v = Math.round(128 + (r() + r() + r() - 1.5) * 90);
        im.data[i * 4] = im.data[i * 4 + 1] = im.data[i * 4 + 2] = v; im.data[i * 4 + 3] = 255;
      }
      x.putImageData(im, 0, 0);
      cache.grain.push(c);
    }
    cache.smokeA = S.noiseTex(384, 7, 5, 3, 0.42, 0.78);
    cache.smokeB = S.noiseTex(384, 11, 5, 4, 0.45, 0.8);
    cache.cloud = S.noiseTex(256, 23, 4, 2, 0.35, 0.8);
    // vignette
    const v = mk(W, H), vx = v.getContext('2d');
    const g = vx.createRadialGradient(W / 2, H / 2, H * 0.32, W / 2, H / 2, H * 1.0);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.55, 'rgba(0,0,0,0.35)'); g.addColorStop(1, 'rgba(0,0,0,0.92)');
    vx.fillStyle = g; vx.fillRect(0, 0, W, H);
    cache.vig = v;
    // blinds slat pattern: one period (tall), soft dark bands
    const P = 150, b = mk(64, P), bx = b.getContext('2d');
    const bg = bx.createLinearGradient(0, 0, 0, P);
    bg.addColorStop(0, 'rgba(0,0,0,0.0)'); bg.addColorStop(0.12, 'rgba(0,0,0,0.0)');
    bg.addColorStop(0.2, 'rgba(0,0,0,1)'); bg.addColorStop(0.9, 'rgba(0,0,0,1)'); bg.addColorStop(1, 'rgba(0,0,0,0.0)');
    bx.fillStyle = bg; bx.fillRect(0, 0, 64, P);
    cache.blind = b; cache.blindP = P;
  };

  FX.fi = (t) => Math.round(t * S.FPS);
  FX.cloudTex = () => cache.cloud;

  // tile an image across the frame with a wrapped offset
  const tile = (ctx, img, ox, oy, sz) => {
    ox = ((ox % sz) + sz) % sz; oy = ((oy % sz) + sz) % sz;
    for (let y = -oy; y < H; y += sz) for (let x = -ox; x < W; x += sz) ctx.drawImage(img, x, y, sz, sz);
  };

  // lite: ONE texture pass with larger tiles (fewer, larger blits); same look at low alpha, ~half the fill cost
  FX.smokeLite = (ctx, t, alpha, seed = 0) => {
    ctx.save(); ctx.globalCompositeOperation = 'screen'; ctx.globalAlpha = alpha;
    tile(ctx, cache.smokeB, t * 12 + seed * 71, -t * 13 + seed * 29, 1920);
    ctx.restore();
  };

  FX.smoke = (ctx, t, alpha, tint = '#ffffff', seed = 0) => {
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.globalAlpha = alpha;
    tile(ctx, cache.smokeA, t * 14 + seed * 97, -t * 9 + seed * 31 + Math.sin(t * 0.3) * 30, 1100);
    ctx.globalAlpha = alpha * 0.75;
    tile(ctx, cache.smokeB, -t * 10 + seed * 53, -t * 16 + 200, 1500);
    ctx.restore();
    if (tint !== '#ffffff') {
      ctx.save(); ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 1; ctx.fillStyle = tint; ctx.fillRect(0, 0, W, H); ctx.restore();
    }
  };

  // Venetian blinds: slanted bands of shadow drifting slowly.
  FX.blinds = (ctx, t, strength = 0.5, angle = -0.2, x0 = 0, x1 = W, y0 = 0, y1 = H) => {
    const P = cache.blindP;
    ctx.save();
    ctx.beginPath(); ctx.rect(x0, y0, x1 - x0, y1 - y0); ctx.clip();
    ctx.translate(W / 2, H / 2); ctx.rotate(angle); ctx.translate(-W / 2, -H / 2);
    ctx.globalAlpha = strength;
    const off = (t * 7) % P;
    for (let y = -600 - off; y < H + 600; y += P) ctx.drawImage(cache.blind, -600, y, W + 1200, P);
    ctx.restore();
  };

  FX.rain = (ctx, t, density = 160, alpha = 0.3, slant = 0.28, speed = 1500, seed = 0) => {
    ctx.save();
    ctx.strokeStyle = `rgba(200,215,235,${alpha})`; ctx.lineWidth = 1.2; ctx.lineCap = 'round';
    ctx.beginPath();
    for (let i = 0; i < density; i++) {
      const hx = h2(i, 91 + seed), hy = h2(i, 17 + seed), hs = 0.6 + h2(i, 5 + seed) * 0.8;
      const len = 40 + hs * 60, sp = speed * hs;
      const y = ((hy * (H + 200) + t * sp) % (H + 200)) - 100;
      const x = (hx * (W + 400) - y * slant) % (W + 400) - 100;
      ctx.moveTo(x, y); ctx.lineTo(x - len * slant, y - len);
    }
    ctx.stroke();
    ctx.restore();
  };

  // Hanging lamp: darkness everywhere but a cone/pool of light.
  FX.lamp = (ctx, cx, cy, rx, ry, t, dark = 0.92, cone = true) => {
    const sway = n1(t * 0.35, 3) * 10, fl = 1 + n1(t * 5, 9) * 0.015;
    ctx.save();
    ctx.translate(cx + sway, cy); ctx.scale(1, ry / rx);
    const g = ctx.createRadialGradient(0, 0, rx * 0.15, 0, 0, rx * 1.45 * fl);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.45, `rgba(0,0,0,${dark * 0.32})`);
    g.addColorStop(0.8, `rgba(0,0,0,${dark * 0.8})`); g.addColorStop(1, `rgba(0,0,0,${dark})`);
    ctx.fillStyle = g; ctx.fillRect(-W * 2, -H * 4, W * 4, H * 8);
    ctx.restore();
    // cone from the lamp above
    if (!cone) return;
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    const g2 = ctx.createLinearGradient(0, -40, 0, cy);
    g2.addColorStop(0, 'rgba(255,250,235,0.16)'); g2.addColorStop(1, 'rgba(255,250,235,0.02)');
    ctx.fillStyle = g2;
    ctx.beginPath(); ctx.moveTo(cx + sway * 0.2 - 28, -40); ctx.lineTo(cx + sway * 0.2 + 28, -40);
    ctx.lineTo(cx + sway + rx * 0.9, cy); ctx.lineTo(cx + sway - rx * 0.9, cy); ctx.closePath(); ctx.fill();
    ctx.restore();
  };

  FX.vignette = (ctx, a = 1) => { ctx.globalAlpha = a; ctx.drawImage(cache.vig, 0, 0); ctx.globalAlpha = 1; };

  FX.grain = (ctx, fi, amt = 0.16) => {
    const k = Math.floor(h1(fi * 7 + 1) * 8);
    const ox = Math.floor(h1(fi * 13 + 5) * 384), oy = Math.floor(h1(fi * 17 + 9) * 384);
    ctx.save();
    ctx.globalCompositeOperation = 'overlay'; ctx.globalAlpha = amt;
    tile(ctx, cache.grain[k], ox, oy, 384);
    ctx.restore();
  };

  FX.dust = (ctx, fi) => {
    const r = S.rng(fi * 977 + 13);
    ctx.save();
    const n = Math.floor(r() * 5);
    for (let i = 0; i < n; i++) {
      const x = r() * W, y = r() * H, s = 0.8 + r() * 2.2, d = r() < 0.5;
      ctx.fillStyle = d ? 'rgba(255,255,255,0.55)' : 'rgba(0,0,0,0.5)';
      ctx.beginPath(); ctx.ellipse(x, y, s, s * (0.5 + r()), r() * 3, 0, 6.3); ctx.fill();
      if (r() < 0.15) { ctx.strokeStyle = 'rgba(255,255,255,0.35)'; ctx.lineWidth = 0.8; ctx.beginPath(); ctx.moveTo(x, y); ctx.quadraticCurveTo(x + r() * 30 - 15, y + 8, x + r() * 40 - 20, y + 20 + r() * 20); ctx.stroke(); }
    }
    // vertical scratch, persisting ~3 frames
    const sk = Math.floor(fi / 3);
    if (h1(sk * 31 + 7) < 0.07) {
      const x = h1(sk * 41 + 3) * W;
      ctx.strokeStyle = `rgba(255,255,255,${0.12 + h1(sk) * 0.2})`; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x + (h1(sk * 3) - 0.5) * 6, H); ctx.stroke();
    }
    ctx.restore();
  };

  FX.flicker = (ctx, fi) => {
    const f = (h1(fi * 5 + 3) - 0.5) * 0.06 + n1(fi * 0.07, 2) * 0.02;
    ctx.fillStyle = f > 0 ? `rgba(255,255,255,${f})` : `rgba(0,0,0,${-f * 2})`;
    ctx.fillRect(0, 0, W, H);
  };

  FX.weave = (fi) => ({ x: n1(fi * 0.18, 21) * 1.6 + (h1(fi * 3) - 0.5) * 0.8, y: n1(fi * 0.22, 8) * 1.3 + (h1(fi * 5 + 1) - 0.5) * 0.8 });

  // film burn / thunder flash: white flash decaying
  FX.flash = (ctx, k, color = '255,255,255') => { if (k > 0) { ctx.fillStyle = `rgba(${color},${clamp(k)})`; ctx.fillRect(0, 0, W, H); } };

  // Lightning-style double flash envelope for time since event
  FX.thunder = (dt) => (dt < 0 ? 0 : Math.max(0.9 * Math.exp(-dt * 7) * (dt < 1.6 ? 1 : 0), 0.55 * Math.exp(-Math.abs(dt - 0.38) * 14)));
})();
