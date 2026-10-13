// Procedural textures. Everything is drawn at runtime, so the project ships no image assets.
import * as THREE from 'three';

// Record dimensions in centimetres (12" LP).
export const RECORD = {
  radius: 15,
  leadIn: 14.6,      // outer edge of the first track
  runOut: 5.9,       // inner edge of the last track
  label: 5,
};

// Small deterministic PRNG so the record looks the same on every load.
export function rng(seed = 1) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function canvas(w, h = w) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  return c;
}

function dataTexture(c, { color = false, repeat } = {}) {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  t.anisotropy = 8;
  if (repeat) {
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(...repeat);
  }
  return t;
}

/** Track layout of the fake record: widths of program bands, separated by gaps. */
export function trackBands(seed = 7) {
  const rand = rng(seed);
  const count = 5 + Math.floor(rand() * 2);
  const weights = Array.from({ length: count }, () => 0.6 + rand());
  const total = weights.reduce((a, b) => a + b, 0);
  const gap = 0.12;
  const span = RECORD.leadIn - RECORD.runOut - gap * (count - 1);
  const bands = [];
  let outer = RECORD.leadIn;
  for (const w of weights) {
    const inner = outer - (w / total) * span;
    bands.push({ outer, inner, loudness: 0.45 + rand() * 0.55 });
    outer = inner - gap;
  }
  return bands;
}

/**
 * Vinyl surface. Produces three maps from one pass:
 *  - color: near-black with faint groove modulation
 *  - roughness: grooves are satin, gaps and run-out are glossy
 *  - anisotropy: tangential direction, which is what gives real records
 *    their characteristic radial "bow-tie" highlight.
 */
export function recordMaps(size = 2048, seed = 7) {
  const bands = trackBands(seed);
  const rand = rng(seed * 31);
  const colorC = canvas(size), roughC = canvas(size), anisoC = canvas(size);
  const col = colorC.getContext('2d').createImageData(size, size);
  const rough = roughC.getContext('2d').createImageData(size, size);
  const aniso = anisoC.getContext('2d').createImageData(size, size);
  const half = size / 2;
  const cmPerPx = RECORD.radius / half;

  // Slow "dynamics" curve so groove contrast varies like real music would.
  const wobble = Array.from({ length: 256 }, () => rand());
  const dynamics = r => {
    const x = (r / RECORD.radius) * 255;
    const i = Math.floor(x), f = x - i;
    return wobble[i] * (1 - f) + wobble[Math.min(255, i + 1)] * f;
  };

  for (let py = 0; py < size; py++) {
    // Canvas textures are flipped, so canvas-down is geometry-down (-v).
    const y = (half - py - 0.5) * cmPerPx;
    for (let px = 0; px < size; px++) {
      const x = (px + 0.5 - half) * cmPerPx;
      const r = Math.hypot(x, y);
      const i = (py * size + px) * 4;
      let base = 11, roughness = 0.2, strength = 0.35;

      if (r > RECORD.radius) {
        roughness = 0.5; strength = 0;
      } else if (r > RECORD.leadIn) {
        // lead-in: wide, glossy grooves
        roughness = 0.16 + 0.05 * Math.sin(r * 140);
        strength = 0.55;
      } else if (r > RECORD.runOut) {
        const band = bands.find(b => r <= b.outer && r >= b.inner);
        if (band) {
          const d = dynamics(r) * band.loudness;
          const groove = Math.sin(r * 2 * Math.PI / 0.045);
          base = 12 + d * 5 + groove * 1.5;
          roughness = 0.3 + 0.12 * d + 0.05 * groove;
          strength = 0.75 + 0.25 * d;
        } else {
          // gap between tracks: smoother, reads as a darker, shinier ring
          base = 8; roughness = 0.1; strength = 0.4;
        }
      } else if (r > RECORD.label) {
        // run-out / dead wax: glossy with a faint wide spiral
        const theta = Math.atan2(y, x);
        const spiral = Math.sin((r + theta / (2 * Math.PI) * 0.35) * 2 * Math.PI / 0.35);
        base = 7; roughness = 0.24 + 0.04 * spiral; strength = 0.15;
      }

      const v = Math.max(0, Math.min(255, base));
      col.data[i] = v; col.data[i + 1] = v; col.data[i + 2] = v + 2; col.data[i + 3] = 255;

      const rv = Math.round(Math.max(0, Math.min(1, roughness)) * 255);
      rough.data[i] = rv; rough.data[i + 1] = rv; rough.data[i + 2] = rv; rough.data[i + 3] = 255;

      // tangent direction (-y, x), encoded from [-1, 1] to [0, 255]
      const tx = r ? -y / r : 1, ty = r ? x / r : 0;
      aniso.data[i] = (tx * 0.5 + 0.5) * 255;
      aniso.data[i + 1] = (ty * 0.5 + 0.5) * 255;
      aniso.data[i + 2] = strength * 255;
      aniso.data[i + 3] = 255;
    }
  }
  colorC.getContext('2d').putImageData(col, 0, 0);
  roughC.getContext('2d').putImageData(rough, 0, 0);
  anisoC.getContext('2d').putImageData(aniso, 0, 0);

  // Wear: a few hairline scratches (rougher) and dust specks (lighter).
  const rc = roughC.getContext('2d');
  rc.strokeStyle = 'rgba(200,200,200,.35)';
  rc.lineWidth = 0.8;
  for (let n = 0; n < 9; n++) {
    const a = rand() * Math.PI * 2, rr = (RECORD.runOut + rand() * 8) / cmPerPx;
    const len = 0.05 + rand() * 0.25;
    rc.beginPath();
    rc.arc(half + Math.cos(a) * 30 * rand(), half + Math.sin(a) * 30 * rand(), rr, a, a + len);
    rc.stroke();
  }
  const cc = colorC.getContext('2d');
  for (let n = 0; n < 140; n++) {
    const a = rand() * Math.PI * 2, rr = (RECORD.label + rand() * 9.8) / cmPerPx;
    cc.fillStyle = `rgba(190,185,175,${0.15 + rand() * 0.35})`;
    cc.fillRect(half + Math.cos(a) * rr, half + Math.sin(a) * rr, 1 + rand() * 1.4, 1 + rand() * 1.4);
  }

  return {
    map: dataTexture(colorC, { color: true }),
    roughnessMap: dataTexture(roughC),
    anisotropyMap: dataTexture(anisoC),
    bands,
  };
}

/** Fine linear brushing, used as roughness/bump for aluminium surfaces. */
export function brushedMaps(seed = 3, repeat = [1, 1]) {
  const w = 1024, h = 256, c = canvas(w, h), ctx = c.getContext('2d');
  const rand = rng(seed);
  ctx.fillStyle = 'rgb(118,118,118)';
  ctx.fillRect(0, 0, w, h);
  for (let n = 0; n < 2600; n++) {
    const y = rand() * h, v = 90 + rand() * 80;
    ctx.strokeStyle = `rgba(${v},${v},${v},${0.18 + rand() * 0.3})`;
    ctx.lineWidth = 0.4 + rand() * 0.9;
    const x = rand() * w, len = 80 + rand() * 600;
    ctx.beginPath();
    ctx.moveTo(x - len / 2, y);
    ctx.lineTo(x + len / 2, y);
    ctx.stroke();
  }
  return { roughnessMap: dataTexture(c, { repeat }), bumpMap: dataTexture(c, { repeat }) };
}

/** Knurling for knobs and the VTA collar: vertical ridges around a cylinder. */
export function knurlMap(ridges = 96) {
  const c = canvas(512, 32), ctx = c.getContext('2d');
  for (let i = 0; i < ridges; i++) {
    const x = (i / ridges) * 512;
    const g = ctx.createLinearGradient(x, 0, x + 512 / ridges, 0);
    g.addColorStop(0, '#202020'); g.addColorStop(0.5, '#e8e8e8'); g.addColorStop(1, '#202020');
    ctx.fillStyle = g;
    ctx.fillRect(x, 0, 512 / ridges + 1, 32);
  }
  return dataTexture(c);
}

function arcText(ctx, text, cx, cy, radius, centerAngle, { inward = false } = {}) {
  const chars = [...text];
  const widths = chars.map(ch => ctx.measureText(ch).width);
  const total = widths.reduce((a, b) => a + b, 0);
  let angle = centerAngle + (inward ? 1 : -1) * (total / radius) / 2;
  chars.forEach((ch, i) => {
    const step = widths[i] / radius;
    angle += (inward ? -1 : 1) * step / 2;
    ctx.save();
    ctx.translate(cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius);
    ctx.rotate(angle + (inward ? -Math.PI / 2 : Math.PI / 2));
    ctx.fillText(ch, 0, 0);
    ctx.restore();
    angle += (inward ? -1 : 1) * step / 2;
  });
}

/**
 * Centre label. Drawn on a canvas so the station name (and later recognised
 * track info / cover art) can be swapped at runtime.
 */
export function drawLabel(c, { title = 'VINYL', subtitle = 'Live from the turntable', side = 'A', image } = {}) {
  const s = c.width, m = s / 2, ctx = c.getContext('2d');
  const ink = '#2b1e15', paper = '#cfae78';
  ctx.clearRect(0, 0, s, s);

  ctx.save();
  ctx.beginPath(); ctx.arc(m, m, m, 0, Math.PI * 2); ctx.clip();

  if (image) {
    // cover art fills the label, cropped to a circle
    const k = Math.max(s / image.width, s / image.height);
    ctx.drawImage(image, m - image.width * k / 2, m - image.height * k / 2, image.width * k, image.height * k);
    const vignette = ctx.createRadialGradient(m, m, s * 0.3, m, m, m);
    vignette.addColorStop(0, 'rgba(0,0,0,0)'); vignette.addColorStop(1, 'rgba(0,0,0,.45)');
    ctx.fillStyle = vignette; ctx.fillRect(0, 0, s, s);
  } else {
    // paper with soft radial tone and fibre grain
    const g = ctx.createRadialGradient(m * 0.8, m * 0.7, 0, m, m, m);
    g.addColorStop(0, '#e2c592'); g.addColorStop(1, paper);
    ctx.fillStyle = g; ctx.fillRect(0, 0, s, s);
    const rand = rng(11);
    for (let n = 0; n < 4000; n++) {
      ctx.fillStyle = `rgba(${rand() > 0.5 ? '255,240,210' : '90,60,30'},${rand() * 0.06})`;
      ctx.fillRect(rand() * s, rand() * s, 1 + rand() * 6, 1);
    }
    // outer band with fine guilloche rings
    ctx.fillStyle = '#b48f58';
    ctx.beginPath(); ctx.arc(m, m, m, 0, Math.PI * 2); ctx.arc(m, m, m * 0.8, 0, Math.PI * 2, true); ctx.fill();
    ctx.strokeStyle = 'rgba(60,40,20,.35)'; ctx.lineWidth = 1;
    for (let r = m * 0.81; r < m * 0.99; r += m * 0.012) {
      ctx.beginPath(); ctx.arc(m, m, r, 0, Math.PI * 2); ctx.stroke();
    }
  }

  ctx.fillStyle = image ? '#f4ead8' : ink;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const font = (w, px, family = 'Helvetica Neue, Helvetica, Arial, sans-serif') => `${w} ${px}px ${family}`;

  if (!image) {
    ctx.font = font(700, s * 0.11);
    ctx.letterSpacing = `${s * 0.03}px`;
    ctx.fillText(title.toUpperCase().slice(0, 14), m, m * 0.62);
    ctx.letterSpacing = '0px';
    ctx.font = font('italic 400', s * 0.045, 'Georgia, serif');
    ctx.fillText(subtitle.slice(0, 40), m, m * 0.8);
  }

  // side marker and speed either side of the spindle
  ctx.font = font(700, s * 0.05);
  ctx.fillText('SIDE', m - s * 0.22, m - s * 0.02);
  ctx.font = font(800, s * 0.09);
  ctx.fillText(side, m - s * 0.22, m + s * 0.055);
  ctx.font = font(700, s * 0.05);
  ctx.fillText('33⅓', m + s * 0.22, m - s * 0.02);
  ctx.font = font(500, s * 0.035);
  ctx.fillText('RPM', m + s * 0.22, m + s * 0.04);

  // hairline under the title area
  if (!image) {
    ctx.strokeStyle = ink; ctx.lineWidth = s * 0.003;
    ctx.beginPath(); ctx.moveTo(m - s * 0.18, m * 0.9); ctx.lineTo(m + s * 0.18, m * 0.9); ctx.stroke();
  }

  // circumference lettering
  ctx.font = font(600, s * 0.034);
  ctx.letterSpacing = `${s * 0.006}px`;
  arcText(ctx, 'STEREO · HIGH FIDELITY · LIVE BROADCAST', m, m, m * 0.88, Math.PI / 2, { inward: true });
  arcText(ctx, 'VINYL RECORDS · OPEN SOURCE', m, m, m * 0.86, -Math.PI / 2);
  ctx.letterSpacing = '0px';
  ctx.restore();

  // spindle hole
  ctx.fillStyle = '#0a0a0a';
  ctx.beginPath(); ctx.arc(m, m, s * 0.028, 0, Math.PI * 2); ctx.fill();
}

export function labelTexture(options) {
  const c = canvas(1024);
  drawLabel(c, options);
  const texture = dataTexture(c, { color: true });
  return {
    texture,
    update(next) { drawLabel(c, next); texture.needsUpdate = true; },
  };
}

/** Printed legends on the plinth top plate (transparent background). */
export function legendTexture(draw, w = 1024, h = 256) {
  const c = canvas(w, h), ctx = c.getContext('2d');
  ctx.fillStyle = '#cfd2d6';
  ctx.strokeStyle = '#cfd2d6';
  ctx.textBaseline = 'middle';
  draw(ctx, w, h);
  return dataTexture(c, { color: true });
}
