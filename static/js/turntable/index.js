// Public entry point: builds the scene and drives the turntable's mechanics.
import * as THREE from 'three';
import { createRenderer, createStudio } from './studio.js';
import { buildTurntable, armAngleForRadius, LAYOUT } from './parts.js';
import { RECORD } from './textures.js';
import { createOrbit } from './orbit.js';

const RPM33 = (33 + 1 / 3) / 60 * Math.PI * 2;   // rad/s
const SIDE_SECONDS = 22 * 60;                     // how long the arm takes to cross one side
const LIFT_PITCH = 0.055;                         // arm pitch when fully cued up (rad)
const STROBE_SPACING = Math.PI * 2 / 180;

const ease = {
  inOut: t => t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2,
  out: t => 1 - (1 - t) ** 3,
  in: t => t * t,
};

/**
 * Runs a list of steps one after another. Each step tweens one numeric field
 * of `state` from wherever it currently is, so a new command can interrupt an
 * old one mid-motion without the arm jumping.
 */
function sequence(state, steps, done) {
  let index = -1, step, from, elapsed;
  const next = () => {
    index++;
    step = steps[index];
    if (!step) { done?.(); return false; }
    from = state[step.key]; elapsed = 0;
    return true;
  };
  next();
  return dt => {
    if (!step) return false;
    elapsed += dt;
    const t = Math.min(1, elapsed / step.duration);
    state[step.key] = from + (step.to() - from) * (step.ease ?? ease.inOut)(t);
    return t < 1 || next();
  };
}

export function createTurntable(host, { stationName = 'VINYL', onToggle } = {}) {
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const renderer = createRenderer(host);
  const { scene } = createStudio(renderer);
  const camera = new THREE.PerspectiveCamera(28, 1, 1, 400);
  const deck = buildTurntable({ stationName });
  scene.add(deck.root);
  deck.record.rotation.x = 0.0015;   // a hint of warp: the record rocks gently as it turns

  const orbit = createOrbit(camera, host, { reducedMotion });

  // Mechanical state.
  const state = {
    motorOn: false,
    omega: 0,             // platter angular velocity, rad/s
    angle: 0,             // platter rotation
    yaw: deck.angles.park,
    lift: 0,              // 0 = resting (on record or arm rest), 1 = cued up
    mode: 'parked',       // parked | cueing | tracking | returning
    trackTime: 0,
    press: 0,             // start button travel, 0..1
  };
  let motion = null;

  const speed = reducedMotion ? 0.25 : 1;
  const cueTo = (yawTarget, onArrive) => {
    motion = sequence(state, [
      { key: 'lift', to: () => 1, duration: 0.5 * speed, ease: ease.out },
      { key: 'yaw', to: yawTarget, duration: 1.7 * speed },
      { key: 'lift', to: () => 0, duration: 1.1 * speed, ease: ease.out },
    ], onArrive);
  };

  function play() {
    if (state.mode === 'cueing' || state.mode === 'tracking') return;
    state.motorOn = true;
    state.mode = 'cueing';
    state.trackTime = 0;
    cueTo(() => deck.angles.leadIn, () => { state.mode = 'tracking'; });
  }

  function stop() {
    if (state.mode === 'parked' || state.mode === 'returning') return;
    state.mode = 'returning';
    motion = sequence(state, [
      { key: 'lift', to: () => 1, duration: 0.45 * speed, ease: ease.out },
      { key: 'yaw', to: () => deck.angles.park, duration: 1.6 * speed },
      { key: 'lift', to: () => 0, duration: 0.6 * speed, ease: ease.out },
    ], () => { state.mode = 'parked'; });
    state.motorOn = false;
  }

  // ── picking: start button and cue lever toggle playback ────────────────────
  const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2();
  const pick = e => {
    const rect = host.getBoundingClientRect();
    pointer.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObject(deck.root, true)[0];
    return hit?.object.userData.action;
  };
  host.addEventListener('pointerup', e => {
    if (orbit.dragDistance > 6) return;
    if (pick(e) === 'toggle') {
      state.press = 1;
      onToggle?.();
    }
  });
  let hoverQueued = false;
  host.addEventListener('pointermove', e => {
    if (hoverQueued || e.pointerType !== 'mouse') return;
    hoverQueued = true;
    requestAnimationFrame(() => {
      hoverQueued = false;
      host.style.cursor = pick(e) === 'toggle' ? 'pointer' : '';
    });
  });

  // ── per-frame update ───────────────────────────────────────────────────────
  const { arm, cue, controls, strobeRows } = deck;
  const startButtonY = controls.startButton.position.y;
  const setLed = (m, on) => {
    m.material.emissive.setHex(on ? 0xffa53a : 0x000000);
    m.material.emissiveIntensity = on ? 2.2 : 0;
  };

  function update(dt) {
    // Direct drive: quick spin-up, slower electronic brake.
    const targetOmega = state.motorOn ? RPM33 : 0;
    const tau = state.motorOn ? 0.45 : 1.3;
    state.omega += (targetOmega - state.omega) * (1 - Math.exp(-dt / tau));
    if (!state.motorOn && state.omega < 0.01) state.omega = 0;
    state.angle = (state.angle - state.omega * dt) % (Math.PI * 2);
    deck.platter.rotation.y = state.angle;

    // The 33⅓ strobe row appears frozen once the platter is at speed.
    const locked = Math.abs(state.omega - RPM33) < RPM33 * 0.004;
    strobeRows.row33.rotation.y = locked ? -(state.angle % STROBE_SPACING) : 0;

    if (motion && !motion(dt)) motion = null;

    if (state.mode === 'tracking') {
      state.trackTime += dt;
      const progress = state.trackTime / SIDE_SECONDS;
      if (progress >= 1) {
        // end of the side: lift and drop back on the lead-in, like a repeat function
        state.mode = 'cueing';
        state.trackTime = 0;
        cueTo(() => deck.angles.leadIn, () => { state.mode = 'tracking'; });
      } else {
        const radius = THREE.MathUtils.lerp(RECORD.leadIn - 0.15, RECORD.runOut + 0.1, progress);
        state.yaw = armAngleForRadius(radius);
      }
    }

    // Arm: yaw plus a tiny lateral wobble from record eccentricity while in the groove.
    const inGroove = state.mode === 'tracking' ? 1 : 0;
    arm.yaw.rotation.y = state.yaw + inGroove * Math.sin(state.angle) * 0.0012;
    const warp = inGroove * Math.sin(state.angle + 1.1) * 0.0015 * 10 / 23;
    arm.lift.rotation.x = -state.lift * LIFT_PITCH - warp;

    // Cue platform rises with the arm; lever tilts up when cued.
    cue.platform.position.y = LAYOUT.cueRest + state.lift * (0.25 + cue.radius * Math.sin(LIFT_PITCH));
    cue.lever.rotation.z = state.lift * 0.45;

    state.press = Math.max(0, state.press - dt * 6);
    controls.startButton.position.y = startButtonY - Math.sin(state.press * Math.PI) * 0.12;

    setLed(controls.speedLeds[0], state.motorOn);
    setLed(controls.pitchLed, state.motorOn);
    setLed(controls.strobe.lens, state.motorOn);
    controls.strobe.light.intensity = state.motorOn ? 18 : 0;
  }

  // ── render loop, paused while off-screen or in a background tab ───────────
  let visible = true, last = performance.now(), frameId = 0;
  const resize = () => {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  };
  new ResizeObserver(resize).observe(host);
  resize();

  const frame = now => {
    frameId = 0;
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    update(dt);
    orbit.update(dt, now);
    renderer.render(scene, camera);
    schedule();
  };
  const schedule = () => {
    if (!frameId && visible && !document.hidden) frameId = requestAnimationFrame(frame);
  };
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; last = performance.now(); schedule(); }).observe(host);
  document.addEventListener('visibilitychange', () => { last = performance.now(); schedule(); });
  schedule();

  // handle for debugging from the console: document.querySelector('#stage').vinyl
  host.vinyl = { scene, camera, renderer, state, deck, orbit };

  return {
    setPlaying(on) { on ? play() : stop(); },
    /** subtitle: station name; image: a loaded cover, which turns the label into a picture label */
    setLabel({ subtitle, image } = {}) {
      deck.label.update({ title: stationName, subtitle: subtitle ?? undefined, image: image ?? undefined });
    },
    toggleCloseup: () => orbit.toggleCloseup(),
  };
}
