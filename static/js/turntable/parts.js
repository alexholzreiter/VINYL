// Geometry of the turntable. Units are centimetres; the plinth top sits at y = 0.
import * as THREE from 'three';
import { RECORD, recordMaps, brushedMaps, knurlMap, labelTexture, legendTexture } from './textures.js';

export const LAYOUT = {
  plinth: { w: 46, d: 35, h: 6.6, radius: 2.2 },
  spindle: new THREE.Vector3(-5, 0, 0),
  platterTop: 2.9,
  recordTop: 3.4,
  pivot: new THREE.Vector3(14, 5.5, -9.5),
  armLength: 23,            // pivot to stylus (effective length)
  headshellOffset: THREE.MathUtils.degToRad(22),
  startButton: new THREE.Vector3(-18.4, 0, 15.4),
  strobeLamp: new THREE.Vector3(-18.6, 0, 11.2),
  speedButtons: [new THREE.Vector3(-12.6, 0, 15.6), new THREE.Vector3(-9.6, 0, 15.6)],
  pitch: { x: 20.8, z0: 6, z1: 14.5 },
  powerKnob: new THREE.Vector3(20, 0, -14.4),
};
// cue platform height when lowered: just under the arm tube
LAYOUT.cueRest = LAYOUT.pivot.y - 0.36 - 0.14 - 0.25;

// ── materials ────────────────────────────────────────────────────────────────

export function createMaterials() {
  const brushed = brushedMaps(3, [1 / 30, 1 / 6]);
  const brushedRing = brushedMaps(5, [1, 1]);
  const knurl = knurlMap();
  return {
    topPlate: new THREE.MeshPhysicalMaterial({
      color: 0x2a2c31, metalness: 1, roughness: 0.42,
      roughnessMap: brushed.roughnessMap, bumpMap: brushed.bumpMap, bumpScale: 0.6,
      clearcoat: 0.25, clearcoatRoughness: 0.35,
    }),
    body: new THREE.MeshPhysicalMaterial({ color: 0x18191c, metalness: 0.6, roughness: 0.38, clearcoat: 0.6, clearcoatRoughness: 0.2 }),
    shadowGap: new THREE.MeshStandardMaterial({ color: 0x050506, roughness: 1 }),
    aluminium: new THREE.MeshPhysicalMaterial({
      color: 0xc9ccd1, metalness: 1, roughness: 0.3,
      roughnessMap: brushedRing.roughnessMap, bumpMap: brushedRing.bumpMap, bumpScale: 0.3,
    }),
    chrome: new THREE.MeshStandardMaterial({ color: 0xeef0f3, metalness: 1, roughness: 0.08 }),
    gold: new THREE.MeshPhysicalMaterial({ color: 0xd8b27a, metalness: 1, roughness: 0.22, clearcoat: 0.4 }),
    knurled: new THREE.MeshStandardMaterial({ color: 0xbfc3c8, metalness: 1, roughness: 0.35, roughnessMap: knurl, bumpMap: knurl, bumpScale: 1.5 }),
    satinBlack: new THREE.MeshPhysicalMaterial({ color: 0x0e0f11, metalness: 0.3, roughness: 0.45, clearcoat: 0.3, clearcoatRoughness: 0.4 }),
    rubber: new THREE.MeshStandardMaterial({ color: 0x0b0b0c, roughness: 0.92 }),
    mat: new THREE.MeshStandardMaterial({ color: 0x101012, roughness: 0.85 }),
    ledAmber: new THREE.MeshStandardMaterial({ color: 0x3a2208, emissive: 0xffa53a, emissiveIntensity: 2.2 }),
    ledOff: new THREE.MeshStandardMaterial({ color: 0x1b1612, emissive: 0x000000, roughness: 0.4 }),
  };
}

// ── helpers ──────────────────────────────────────────────────────────────────

function mesh(geometry, material, parent, { x = 0, y = 0, z = 0, cast = true, receive = true } = {}) {
  const m = new THREE.Mesh(geometry, material);
  m.position.set(x, y, z);
  m.castShadow = cast;
  m.receiveShadow = receive;
  parent?.add(m);
  return m;
}

function roundedRectShape(w, d, r) {
  const s = new THREE.Shape();
  s.moveTo(-w / 2 + r, -d / 2);
  s.lineTo(w / 2 - r, -d / 2);
  s.absarc(w / 2 - r, -d / 2 + r, r, -Math.PI / 2, 0);
  s.lineTo(w / 2, d / 2 - r);
  s.absarc(w / 2 - r, d / 2 - r, r, 0, Math.PI / 2);
  s.lineTo(-w / 2 + r, d / 2);
  s.absarc(-w / 2 + r, d / 2 - r, r, Math.PI / 2, Math.PI);
  s.lineTo(-w / 2, -d / 2 + r);
  s.absarc(-w / 2 + r, -d / 2 + r, r, Math.PI, Math.PI * 1.5);
  return s;
}

/** Rounded slab occupying y0 … y0+h, with a soft bevel on both edges. */
function slab(w, d, h, r, bevel = 0.15) {
  const g = new THREE.ExtrudeGeometry(roundedRectShape(w - bevel * 2, d - bevel * 2, Math.max(0.01, r - bevel)), {
    depth: h - bevel * 2, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel,
    bevelSegments: 4, curveSegments: 24,
  });
  g.rotateX(-Math.PI / 2);
  g.translate(0, bevel, 0);
  return g;
}

/** Lathe from a list of [radius, y] pairs. */
function lathe(points, segments = 128) {
  return new THREE.LatheGeometry(points.map(([r, y]) => new THREE.Vector2(r, y)), segments);
}

function cylinder(r, h, segments = 48, rTop = r) {
  return new THREE.CylinderGeometry(rTop, r, h, segments);
}

// ── plinth ───────────────────────────────────────────────────────────────────

function buildPlinth(mat) {
  const g = new THREE.Group();
  const { w, d, h, radius } = LAYOUT.plinth;
  const bottom = -h;

  // Two shells around a darker, inset core create a fine shadow line around the body.
  mesh(slab(w - 0.5, d - 0.5, h - 0.4, radius - 0.25, 0.05), mat.shadowGap, g, { y: bottom });
  mesh(slab(w, d, 2.7, radius, 0.25), mat.body, g, { y: bottom });
  mesh(slab(w, d, 3.2, radius, 0.2), mat.body, g, { y: bottom + 2.9 });
  // Machined top plate.
  mesh(slab(w - 0.3, d - 0.3, 0.42, radius - 0.15, 0.12), mat.topPlate, g, { y: -0.42 });

  // Isolation feet with a gold trim ring.
  for (const x of [-19.5, 19.5]) for (const z of [-13.5, 13.5]) {
    mesh(lathe([[0, 0], [2.6, 0], [2.6, 0.5], [2.2, 0.9], [2.2, 1.8], [0, 1.8]], 48), mat.satinBlack, g, { x, y: bottom - 1.8, z });
    mesh(cylinder(2.25, 0.14, 48), mat.gold, g, { x, y: bottom - 0.2, z });
  }

  // Shadowed well the platter sits in.
  const well = mesh(new THREE.CircleGeometry(15.9, 96), mat.shadowGap, g, { y: 0.004, cast: false });
  well.position.x = LAYOUT.spindle.x;
  well.rotation.x = -Math.PI / 2;
  return g;
}

function buildLegends() {
  const { w, d } = LAYOUT.plinth;
  const W = 2048, H = Math.round(W * d / w), k = W / w;
  const px = v => (v.x + w / 2) * k, pz = v => (v.z + d / 2) * k;
  const tex = legendTexture((ctx) => {
    ctx.textAlign = 'center';
    const font = (wgt, size) => `${wgt} ${size * k}px Helvetica Neue, Helvetica, Arial, sans-serif`;
    ctx.textAlign = 'center';
    // start / stop
    const sb = LAYOUT.startButton;
    ctx.font = font(600, 0.5); ctx.letterSpacing = `${0.12 * k}px`;
    ctx.fillText('START · STOP', px(sb), pz(sb) - 1.9 * k);
    // speed
    LAYOUT.speedButtons.forEach((p, i) => {
      ctx.font = font(700, 0.6);
      ctx.fillText(i ? '45' : '33', px(p), pz(p) - 1.5 * k);
    });
    // pitch scale
    const { x, z0, z1 } = LAYOUT.pitch;
    ctx.font = font(600, 0.45);
    ctx.fillText('PITCH', (x + w / 2) * k, (z0 - 1.2 + d / 2) * k);
    ctx.lineWidth = 0.05 * k;
    for (let i = 0; i <= 8; i++) {
      const zz = (z0 + (z1 - z0) * i / 8 + d / 2) * k, len = i % 4 ? 0.35 : 0.7;
      ctx.beginPath(); ctx.moveTo((x + 0.9 + w / 2) * k, zz); ctx.lineTo((x + 0.9 + len + w / 2) * k, zz); ctx.stroke();
    }
    ctx.font = font(600, 0.4);
    ctx.fillText('+8', (x + 2.3 + w / 2) * k, (z0 + d / 2) * k);
    ctx.fillText('0', (x + 2.3 + w / 2) * k, ((z0 + z1) / 2 + d / 2) * k);
    ctx.fillText('−8', (x + 2.3 + w / 2) * k, (z1 + d / 2) * k);
    // power
    const pk = LAYOUT.powerKnob;
    ctx.font = font(600, 0.45);
    ctx.fillText('POWER', px(pk), pz(pk) + 2.1 * k);
  }, W, H);
  const plane = new THREE.Mesh(
    new THREE.PlaneGeometry(w, d),
    new THREE.MeshStandardMaterial({ map: tex, transparent: true, roughness: 0.6, metalness: 0.2, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 }),
  );
  plane.rotation.x = -Math.PI / 2;
  plane.position.y = 0.006;
  plane.receiveShadow = true;
  return plane;
}

/** Brand lettering printed on the front face of the upper shell. */
function buildFrontBadge() {
  const { w, d } = LAYOUT.plinth;
  const W = 2048, H = 128, k = W / w;
  const tex = legendTexture((ctx) => {
    ctx.fillStyle = '#d9d4cb';
    ctx.font = `700 ${1.15 * k}px Helvetica Neue, Helvetica, Arial, sans-serif`;
    ctx.letterSpacing = `${0.5 * k}px`;
    ctx.fillText('VINYL', 2.2 * k, H / 2);
    ctx.font = `500 ${0.42 * k}px Helvetica Neue, Helvetica, Arial, sans-serif`;
    ctx.letterSpacing = `${0.2 * k}px`;
    ctx.globalAlpha = 0.65;
    ctx.textAlign = 'right';
    ctx.fillText('DIRECT DRIVE TURNTABLE SYSTEM', W - 2.2 * k, H / 2);
  }, W, H);
  const plane = new THREE.Mesh(
    new THREE.PlaneGeometry(w, H / k),
    new THREE.MeshStandardMaterial({ map: tex, transparent: true, roughness: 0.5, metalness: 0.3, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 }),
  );
  plane.position.set(0, -2.15, d / 2 + 0.002);
  return plane;
}

function buildControls(mat) {
  const g = new THREE.Group();
  const interactive = {};

  // Start/stop: wide, low, rounded aluminium key.
  const sb = LAYOUT.startButton;
  mesh(slab(4.6, 2.6, 0.2, 0.5, 0.05), mat.shadowGap, g, { x: sb.x, y: 0, z: sb.z, cast: false });
  const start = mesh(slab(4.3, 2.3, 0.55, 0.45, 0.14), mat.aluminium, g, { x: sb.x, y: 0.05, z: sb.z });
  start.userData.action = 'toggle';
  interactive.startButton = start;

  // Speed buttons with indicator LEDs.
  interactive.speedLeds = LAYOUT.speedButtons.map((p) => {
    mesh(cylinder(0.75, 0.45, 40), mat.aluminium, g, { x: p.x, y: 0.22, z: p.z });
    return mesh(new THREE.SphereGeometry(0.16, 16, 12), mat.ledOff, g, { x: p.x + 1.15, y: 0.06, z: p.z, cast: false });
  });

  // Strobe lamp: small pod whose amber lens lights the platter rim.
  const sl = LAYOUT.strobeLamp;
  mesh(lathe([[0, 0], [1.1, 0], [1.1, 1.2], [0.9, 1.7], [0, 1.7]], 40), mat.satinBlack, g, { x: sl.x, z: sl.z });
  const lens = mesh(new THREE.SphereGeometry(0.62, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), mat.ledOff, g, { x: sl.x, y: 1.55, z: sl.z, cast: false });
  const strobeLight = new THREE.PointLight(0xffa040, 0, 14, 2);
  strobeLight.position.set(sl.x + 1.4, 2.2, sl.z - 1.1);
  g.add(strobeLight);
  interactive.strobe = { lens, light: strobeLight };

  // Pitch fader: slot, tiny knob, centre-detent LED.
  const { x, z0, z1 } = LAYOUT.pitch;
  const slot = mesh(new THREE.BoxGeometry(0.35, 0.05, z1 - z0), mat.shadowGap, g, { x, y: 0.01, z: (z0 + z1) / 2, cast: false });
  slot.receiveShadow = false;
  const fader = new THREE.Group();
  fader.position.set(x, 0, (z0 + z1) / 2);
  mesh(new THREE.BoxGeometry(1.6, 0.9, 0.9), mat.satinBlack, fader, { y: 0.45 });
  mesh(new THREE.BoxGeometry(1.62, 0.06, 0.12), mat.gold, fader, { y: 0.92 });
  g.add(fader);
  interactive.pitchLed = mesh(new THREE.SphereGeometry(0.14, 16, 12), mat.ledOff, g, { x: x - 1.3, y: 0.06, z: (z0 + z1) / 2, cast: false });

  // Power knob: knurled, with a gold indicator line.
  const pk = LAYOUT.powerKnob;
  const knob = new THREE.Group();
  knob.position.copy(pk);
  mesh(cylinder(1.35, 0.25, 64), mat.satinBlack, knob, { y: 0.12 });
  mesh(cylinder(1.1, 1.3, 64), mat.knurled, knob, { y: 0.9 });
  mesh(cylinder(1.0, 0.06, 64), mat.chrome, knob, { y: 1.58 });
  mesh(new THREE.BoxGeometry(0.12, 0.05, 0.8), mat.gold, knob, { y: 1.62, z: -0.45 });
  knob.rotation.y = -0.6;
  g.add(knob);
  interactive.powerLed = mesh(new THREE.SphereGeometry(0.15, 16, 12), mat.ledAmber, g, { x: pk.x - 2.1, y: 0.06, z: pk.z - 0.9, cast: false });

  return { group: g, interactive };
}

// ── platter & record ─────────────────────────────────────────────────────────

function buildPlatter(mat) {
  const platter = new THREE.Group();
  platter.position.copy(LAYOUT.spindle);

  // Machined profile: chamfered underside, straight rim, small lip on top.
  mesh(lathe([[0, 0.3], [13.8, 0.3], [14.9, 0.5], [15.4, 1.0], [15.4, 2.55], [15.25, 2.9], [0, 2.9]], 192), mat.aluminium, platter);

  // Strobe dots in two rows on the rim. The 33⅓ row is kept on its own so it can
  // appear to stand still, exactly what the real strobe does at correct speed.
  const strobeRow = (count, y) => {
    const dots = new THREE.InstancedMesh(new THREE.BoxGeometry(0.2, 0.22, 0.08), mat.chrome, count);
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0);
    for (let i = 0; i < count; i++) {
      const a = (i / count) * Math.PI * 2;
      q.setFromAxisAngle(up, -a + Math.PI / 2);
      m.compose(new THREE.Vector3(Math.cos(a) * 15.43, y, Math.sin(a) * 15.43), q, new THREE.Vector3(1, 1, 1));
      dots.setMatrixAt(i, m);
    }
    const holder = new THREE.Group();
    holder.add(dots);
    platter.add(holder);
    return holder;
  };
  const row45 = strobeRow(133, 1.45);
  const row33 = strobeRow(180, 2.1);

  // Rubber mat, slightly smaller than the record.
  mesh(cylinder(14.95, 0.3, 160), mat.mat, platter, { y: 3.05 });

  // Spindle.
  mesh(lathe([[0, 3.2], [0.36, 3.2], [0.36, 4.3], [0.3, 4.5], [0.15, 4.62], [0, 4.65]], 32), mat.chrome, platter);
  return { platter, row33, row45 };
}

function buildRecord(stationName) {
  const record = new THREE.Group();
  const maps = recordMaps();
  const vinyl = new THREE.MeshPhysicalMaterial({
    color: 0xffffff, map: maps.map, metalness: 0, roughness: 1, roughnessMap: maps.roughnessMap,
    anisotropy: 0.9, anisotropyMap: maps.anisotropyMap,
    clearcoat: 0.1, clearcoatRoughness: 0.3, specularIntensity: 0.55, ior: 1.5, envMapIntensity: 0.65,
  });
  const top = mesh(new THREE.CircleGeometry(RECORD.radius, 192), vinyl, record, { y: 3.4 });
  top.rotation.x = -Math.PI / 2;

  // Rounded pressing edge.
  const edge = [];
  for (let i = 0; i <= 8; i++) {
    const a = -Math.PI / 2 + (i / 8) * Math.PI;
    edge.push([RECORD.radius - 0.1 + Math.cos(a) * 0.1, 3.3 + Math.sin(a) * 0.1]);
  }
  mesh(lathe([[RECORD.radius - 0.1, 3.2], ...edge, [RECORD.radius - 0.1, 3.4]], 192),
    new THREE.MeshPhysicalMaterial({ color: 0x0a0a0b, roughness: 0.25, clearcoat: 0.5 }), record);

  const label = labelTexture({ title: stationName });
  const labelMesh = mesh(new THREE.CircleGeometry(RECORD.label, 128),
    new THREE.MeshStandardMaterial({ map: label.texture, roughness: 0.72, metalness: 0.05 }), record, { y: 3.403 });
  labelMesh.rotation.x = -Math.PI / 2;
  return { record, label };
}

// ── tonearm ──────────────────────────────────────────────────────────────────

export function stylusLocal() {
  return new THREE.Vector3(0, LAYOUT.recordTop - LAYOUT.pivot.y, LAYOUT.armLength);
}

function buildTonearm(mat) {
  const P = LAYOUT.pivot, off = LAYOUT.headshellOffset;
  const base = new THREE.Group();
  base.position.set(P.x, 0, P.z);

  // Static base: plate with screws, black housing, knurled height collar, pillar.
  mesh(cylinder(3.4, 0.25, 96), mat.aluminium, base, { y: 0.125 });
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2 + 0.3;
    mesh(cylinder(0.22, 0.12, 16), mat.chrome, base, { x: Math.cos(a) * 2.9, y: 0.3, z: Math.sin(a) * 2.9 });
  }
  mesh(cylinder(2.0, 2.4, 96), mat.satinBlack, base, { y: 1.45 });
  mesh(cylinder(2.18, 0.7, 96), mat.knurled, base, { y: 2.0 });
  mesh(cylinder(0.7, 2.0, 48), mat.chrome, base, { y: 3.6 });
  // anti-skate dial on the side of the housing
  const dial = mesh(cylinder(0.65, 0.4, 32), mat.knurled, base, { x: 2.15, y: 1.6, z: 0.6 });
  dial.rotation.z = Math.PI / 2;

  // Yaw group rotates about the vertical bearing axis.
  const yaw = new THREE.Group();
  yaw.position.y = P.y;
  base.add(yaw);
  mesh(cylinder(1.25, 0.35, 64), mat.satinBlack, yaw, { y: -0.95 });
  mesh(cylinder(0.9, 0.6, 48), mat.aluminium, yaw, { y: -0.6 });
  // horizontal bearing housing with gimbal screws
  const housing = mesh(cylinder(0.85, 2.3, 48), mat.chrome, yaw);
  housing.rotation.z = Math.PI / 2;
  for (const sx of [-1.2, 1.2]) {
    const cap = mesh(cylinder(0.32, 0.25, 24), mat.gold, yaw, { x: sx });
    cap.rotation.z = Math.PI / 2;
  }

  // Lift group pitches about the horizontal axis (cueing).
  const lift = new THREE.Group();
  yaw.add(lift);

  const stylus = stylusLocal();
  const dir = new THREE.Vector3(-Math.sin(off), 0, Math.cos(off));
  const joint = new THREE.Vector3(stylus.x, 0, stylus.z).addScaledVector(dir, -2.6);
  // Gently bowed J-arm: leaves the bearing straight, bends to meet the offset headshell.
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, 0, 0.4),
    new THREE.Vector3(0.65, 0, 8),
    new THREE.Vector3(1.25, 0, 14.5),
    new THREE.Vector3(joint.x + 0.4, 0, joint.z - 1.6),
    joint.clone(),
  ], false, 'centripetal');
  mesh(new THREE.TubeGeometry(curve, 160, 0.36, 24), mat.chrome, lift);
  // rear stub + counterweight
  const stub = mesh(cylinder(0.3, 6.6, 24), mat.chrome, lift, { z: -3.1 });
  stub.rotation.x = Math.PI / 2;
  const weight = mesh(lathe([[0, -1.7], [1.2, -1.7], [1.45, -1.45], [1.45, 1.45], [1.2, 1.7], [0, 1.7]], 64), mat.aluminium, lift, { z: -5 });
  weight.rotation.x = Math.PI / 2;
  const scale = mesh(cylinder(1.47, 0.35, 64), mat.satinBlack, lift, { z: -3.9 });
  scale.rotation.x = Math.PI / 2;

  // Headshell: aluminium plate with finger lift, cartridge with gold front, stylus.
  const head = new THREE.Group();
  head.position.copy(joint);
  head.rotation.y = Math.atan2(dir.x, dir.z);
  lift.add(head);
  mesh(cylinder(0.42, 0.9, 24), mat.satinBlack, head, { z: 0.1 }).rotation.x = Math.PI / 2;
  mesh(slab(1.9, 3.3, 0.18, 0.35, 0.05), mat.aluminium, head, { y: -0.42, z: 1.9 });
  const finger = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.8, -0.3, 2.6), new THREE.Vector3(1.9, -0.1, 2.8), new THREE.Vector3(2.6, 0.3, 2.7),
  ]);
  mesh(new THREE.TubeGeometry(finger, 24, 0.09, 12), mat.chrome, head);
  const cartridgeZ = 2.15;
  mesh(new THREE.BoxGeometry(1.5, 1.2, 2.0), mat.satinBlack, head, { y: -1.05, z: cartridgeZ });
  mesh(new THREE.BoxGeometry(1.52, 0.9, 0.08), mat.gold, head, { y: -1.0, z: cartridgeZ + 1.0 });
  // cantilever: from cartridge underside to the stylus point (head-local stylus is 2.6 forward)
  const tip = new THREE.Vector3(0, stylus.y, 2.6);
  const from = new THREE.Vector3(0, -1.6, 2.3);
  const cantilever = new THREE.Mesh(cylinder(0.035, from.distanceTo(tip), 8), mat.gold);
  cantilever.position.copy(from).add(tip).multiplyScalar(0.5);
  cantilever.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), tip.clone().sub(from).normalize());
  head.add(cantilever);
  mesh(new THREE.ConeGeometry(0.06, 0.12, 8), mat.chrome, head, { y: stylus.y + 0.06, z: 2.6 }).rotation.x = Math.PI;

  return { base, yaw, lift, curve };
}

/** Cue platform (an arc under the arm tube) and its lever, positioned around the pivot. */
function buildCue(mat, armAngles) {
  const P = LAYOUT.pivot;
  const group = new THREE.Group();
  group.position.set(P.x, 0, P.z);
  const R = 5.2;
  const a0 = armAngles.min - 0.08, postAngle = armAngles.park + 0.2;

  // the arc runs from beyond the run-out angle into the post, under the arm tube
  const platform = new THREE.Group();
  platform.position.y = LAYOUT.cueRest;
  const arcPoints = [];
  for (let i = 0; i <= 24; i++) {
    const a = a0 + (postAngle - a0) * (i / 24);
    arcPoints.push(new THREE.Vector3(Math.sin(a) * R, 0, Math.cos(a) * R));
  }
  mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(arcPoints), 48, 0.14, 10), mat.chrome, platform);
  group.add(platform);

  const post = new THREE.Vector3(Math.sin(postAngle) * R, 0, Math.cos(postAngle) * R);
  mesh(cylinder(0.75, 0.3, 32), mat.aluminium, group, { x: post.x, y: 0.15, z: post.z });
  mesh(cylinder(0.42, 4.6, 32), mat.satinBlack, group, { x: post.x, y: 2.6, z: post.z });

  const lever = new THREE.Group();
  lever.position.set(post.x, 4.95, post.z);
  mesh(cylinder(0.5, 0.3, 24), mat.chrome, lever);
  const handle = mesh(cylinder(0.11, 2.8, 12), mat.chrome, lever, { x: 1.3 });
  handle.rotation.z = Math.PI / 2;
  const grip = mesh(new THREE.SphereGeometry(0.28, 16, 12), mat.satinBlack, lever, { x: 2.7 });
  grip.userData.action = 'toggle';
  handle.userData.action = 'toggle';
  lever.rotation.y = -0.5;
  group.add(lever);

  return { group, platform, lever, radius: R };
}

/** Arm rest: a post with a padded cradle where the tube sits when parked. */
function buildArmRest(mat, curve, parkAngle) {
  // find where the bowed tube crosses z = 14 in arm space, rotate into world
  let local = curve.getPoint(0.6);
  for (let t = 0; t <= 1; t += 0.005) {
    const p = curve.getPoint(t);
    if (p.z >= 14) { local = p; break; }
  }
  const P = LAYOUT.pivot;
  const x = P.x + local.x * Math.cos(parkAngle) + local.z * Math.sin(parkAngle);
  const z = P.z - local.x * Math.sin(parkAngle) + local.z * Math.cos(parkAngle);
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  const top = P.y - 0.36;
  mesh(cylinder(0.9, 0.3, 32), mat.aluminium, g, { y: 0.15 });
  mesh(cylinder(0.32, top - 0.3, 24), mat.chrome, g, { y: (top - 0.3) / 2 + 0.3 });
  // U-shaped cradle, its plane perpendicular to the parked tube
  const cradle = mesh(new THREE.TorusGeometry(0.45, 0.12, 10, 24, Math.PI), mat.rubber, g, { y: P.y });
  cradle.rotation.set(Math.PI, parkAngle, 0, 'YXZ');
  return g;
}

// ── assembly ─────────────────────────────────────────────────────────────────

/** Arm yaw that puts the stylus at a given distance from the spindle. */
export function armAngleForRadius(radius) {
  const P = LAYOUT.pivot, S = LAYOUT.spindle, L = LAYOUT.armLength;
  const dist = a => Math.hypot(P.x + L * Math.sin(a) - S.x, P.z + L * Math.cos(a) - S.z);
  // distance shrinks monotonically while the arm swings from parked toward the spindle
  const closest = Math.atan2(S.x - P.x, S.z - P.z);
  let lo = closest, hi = 0;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (dist(mid) > radius) hi = mid; else lo = mid;
  }
  return (lo + hi) / 2;
}

export function buildTurntable({ stationName }) {
  const mat = createMaterials();
  const root = new THREE.Group();

  root.add(buildPlinth(mat));
  root.add(buildLegends());
  root.add(buildFrontBadge());
  const controls = buildControls(mat);
  root.add(controls.group);

  const { platter, row33, row45 } = buildPlatter(mat);
  root.add(platter);
  const { record, label } = buildRecord(stationName);
  // the platter group sits at y = 0, so the record keeps its absolute heights while spinning with it
  platter.add(record);

  const angles = {
    park: 0.03,
    leadIn: armAngleForRadius(RECORD.leadIn - 0.15),
    runOut: armAngleForRadius(RECORD.runOut + 0.1),
  };
  angles.min = angles.runOut;

  const arm = buildTonearm(mat);
  root.add(arm.base);
  const cue = buildCue(mat, angles);
  root.add(cue.group);
  root.add(buildArmRest(mat, arm.curve, angles.park));

  root.traverse(o => { if (o.isMesh && o.material === mat.ledOff) o.material = mat.ledOff.clone(); });

  return { root, mat, platter, record, label, arm, cue, angles, controls: controls.interactive, strobeRows: { row33, row45 } };
}
