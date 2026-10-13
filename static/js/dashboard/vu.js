// Analog VU meter: SVG face plus needle ballistics modelled as a damped spring
// (≈300 ms rise time with slight overshoot, like the IEC 60268-17 movement).

const SVG = 'http://www.w3.org/2000/svg';
const SWING = 48 * Math.PI / 180;            // needle half-angle
const MARKS = [-20, -10, -7, -5, -3, -2, -1, 0, 1, 2, 3];
const LABELLED = new Set([-20, -10, -7, -5, -3, 0, 1, 2, 3]);
const W = 300, H = 204;                      // classic studio meter proportions
const PIVOT = [150, 238], SCALE_R = 158;
const REFERENCE_DBFS = -18;                  // 0 VU ≙ −18 dBFS, the usual broadcast alignment

/** The VU scale is linear in voltage, so dB marks bunch up toward the right. */
const position = db => Math.min(1.05, 10 ** (db / 20) / 10 ** (3 / 20));
const angle = p => -SWING + p * 2 * SWING;

function el(name, attrs, parent) {
  const node = document.createElementNS(SVG, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  parent?.appendChild(node);
  return node;
}

function drawFace(svg, channel) {
  const [cx, cy] = PIVOT, r = SCALE_R;
  const point = (p, radius) => [cx + Math.sin(angle(p)) * radius, cy - Math.cos(angle(p)) * radius];
  const arc = (p0, p1, radius) => {
    const [x0, y0] = point(p0, radius), [x1, y1] = point(p1, radius);
    return `M${x0} ${y0} A${radius} ${radius} 0 0 1 ${x1} ${y1}`;
  };
  const defs = el('defs', {}, svg);
  const grad = el('radialGradient', { id: `vu-face-${channel}`, cx: '50%', cy: '90%', r: '95%' }, defs);
  el('stop', { offset: '0', 'stop-color': '#fff6dc' }, grad);
  el('stop', { offset: '.6', 'stop-color': '#f0d9a6' }, grad);
  el('stop', { offset: '1', 'stop-color': '#c99a5c' }, grad);
  el('rect', { x: 0, y: 0, width: W, height: H, fill: `url(#vu-face-${channel})` }, svg);

  // scale line, with a heavier red band above 0 VU
  el('path', { d: arc(0, position(0), r), stroke: '#3b2a1c', 'stroke-width': 1.4, fill: 'none' }, svg);
  el('path', { d: arc(position(0), position(3), r + 3), stroke: '#b8352a', 'stroke-width': 7, fill: 'none' }, svg);

  for (const db of MARKS) {
    const p = position(db), major = LABELLED.has(db);
    const [ax, ay] = point(p, r), [bx, by] = point(p, r + (major ? 11 : 7));
    el('line', { x1: ax, y1: ay, x2: bx, y2: by, stroke: db > 0 ? '#b8352a' : '#3b2a1c', 'stroke-width': major ? 2 : 1.2 }, svg);
    if (!major) continue;
    const [tx, ty] = point(p, r + 22);
    const t = el('text', { x: tx, y: ty, class: 'vu-num' + (db > 0 ? ' hot' : '') }, svg);
    t.textContent = db > 0 ? `+${db}` : db === 0 ? '0' : String(-db);
  }
  // percentage scale underneath, as on real meters
  for (const pct of [0, 50, 100]) {
    const p = pct / 100 * position(0);
    const [ax, ay] = point(p, r - 4), [bx, by] = point(p, r - 9);
    el('line', { x1: ax, y1: ay, x2: bx, y2: by, stroke: '#7a6248', 'stroke-width': 1 }, svg);
    const [tx, ty] = point(p, r - 18);
    el('text', { x: tx, y: ty, class: 'vu-pct' }, svg).textContent = pct;
  }
  el('text', { x: 20, y: 44, class: 'vu-minus' }, svg).textContent = '−';
  el('text', { x: 280, y: 44, class: 'vu-plus' }, svg).textContent = '+';
  el('text', { x: 150, y: 152, class: 'vu-word' }, svg).textContent = 'VU';
  el('text', { x: 286, y: H - 8, class: 'vu-ch' }, svg).textContent = channel;

  const needle = el('g', { class: 'vu-needle' }, svg);
  el('line', { x1: cx, y1: cy, x2: cx, y2: cy - r - 8, stroke: '#1d1712', 'stroke-width': 1.6, 'stroke-linecap': 'round' }, needle);
  // needle cover: the dark housing at the bottom edge hides the pivot
  el('path', { d: `M0 ${H} L0 ${H - 16} Q150 ${H - 42} 300 ${H - 16} L300 ${H} Z`, fill: '#26211c' }, svg);
  return needle;
}

export function createVuMeter(container, channel) {
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `VU-Meter ${channel}` }, container);
  const needle = drawFace(svg, channel);
  const led = document.createElement('i');
  led.className = 'vu-peak';
  led.title = 'Peak';
  container.appendChild(led);

  let p = 0, v = 0, peakUntil = 0;
  const omega = 2 * Math.PI * 2.1, zeta = 0.78;
  return {
    /** rms and peak are linear sample amplitudes (0…1). */
    update(rms, peak, dt, now) {
      const vu = 20 * Math.log10(rms || 1e-6) - REFERENCE_DBFS;
      const target = rms > 0 ? position(vu) : 0;
      const a = omega * omega * (target - p) - 2 * zeta * omega * v;
      v += a * dt;
      p = Math.max(-0.02, Math.min(1.06, p + v * dt));
      needle.setAttribute('transform', `rotate(${angle(p) * 180 / Math.PI} ${PIVOT[0]} ${PIVOT[1]})`);
      if (peak > 0.89) peakUntil = now + 600;   // ≈ −1 dBFS
      led.classList.toggle('on', now < peakUntil);
    },
  };
}
