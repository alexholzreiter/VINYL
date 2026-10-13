// Public entry point: builds the scene and drives the turntable's mechanics.
import * as THREE from 'three';
import { createRenderer, createStudio } from './studio.js';
import { buildTurntable, armAngleForRadius, stylusLocal, LAYOUT } from './parts.js';
import { RECORD } from './textures.js';
import { createOrbit } from './orbit.js';
import { createTour } from './tour.js';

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
    step.before?.();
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

export function createTurntable(host, { stationName = 'VINYL', onToggle, onTourChange } = {}) {
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const renderer = createRenderer(host);
  const { scene } = createStudio(renderer);
  const camera = new THREE.PerspectiveCamera(28, 1, 1, 400);
  const deck = buildTurntable({ stationName });
  scene.add(deck.root);
  deck.record.rotation.x = 0.0015;   // a hint of warp: the record rocks gently as it turns

  // the tour follows the stylus, wherever the arm currently is
  const stylusWorld = new THREE.Vector3();
  const tour = createTour(camera, {
    stylus: () => deck.arm.lift.localToWorld(stylusWorld.copy(stylusLocal())),
  }, { reducedMotion });
  const orbit = createOrbit(camera, host, { reducedMotion, tour, onTourChange });

  // Mechanical state.
  const state = {
    motorOn: false,
    omega: 0,             // platter angular velocity, rad/s
    angle: 0,             // platter rotation
    yaw: deck.angles.park,
    lift: 0,              // 0 = resting (on record or arm rest), 1 = cued up
    mode: 'parked',       // parked | cueing | tracking | runout | returning
    trackTime: 0,         // how far into the side the arm has travelled
    newSide: true,        // after a side ends, the next play starts at the lead-in
    press: 0,             // start button travel, 0..1
    recordLift: 0,        // record raised off the platter while it is turned over, 0..1
    flip: 0,              // record rotation about its diameter, in half turns
  };
  let motion = null;
  let target = 'stop';   // the last requested mode; repeated requests are ignored
  let flipping = false;  // while the record is turned over, mode changes wait
  let side = 'A';
  const label = { subtitle: undefined, image: undefined };
  const drawLabel = () => deck.label.update({ title: stationName, ...label, side });

  const speed = reducedMotion ? 0.25 : 1;
  const cueTo = (yawTarget, onArrive) => {
    motion = sequence(state, [
      { key: 'lift', to: () => 1, duration: 0.5 * speed, ease: ease.out },
      { key: 'yaw', to: yawTarget, duration: 1.7 * speed },
      { key: 'lift', to: () => 0, duration: 1.1 * speed, ease: ease.out },
    ], onArrive);
  };

  const radiusAt = progress => THREE.MathUtils.lerp(RECORD.leadIn - 0.15, RECORD.runOut + 0.1, progress);
  const progressNow = () => Math.min(0.97, state.trackTime / SIDE_SECONDS);

  // Each command takes over from whatever motion is running (sequence() starts from current values).
  function play() {
    if (state.newSide) state.trackTime = 0;
    state.newSide = false;
    state.motorOn = true;
    state.mode = 'cueing';
    // resume where the arm left the record, like lowering the cue lever again
    cueTo(() => armAngleForRadius(radiusAt(progressNow())), () => { state.mode = 'tracking'; });
  }

  function stop() {
    if (state.mode === 'parked') return;
    state.mode = 'returning';
    motion = sequence(state, [
      { key: 'lift', to: () => 1, duration: 0.45 * speed, ease: ease.out },
      { key: 'yaw', to: () => deck.angles.park, duration: 1.6 * speed },
      { key: 'lift', to: () => 0, duration: 0.6 * speed, ease: ease.out },
    ], () => { state.mode = 'parked'; });
    state.motorOn = false;
  }

  /** The side has run out: the stylus rides the locked groove until someone lifts it. */
  function sideEnd() {
    state.motorOn = true;
    state.newSide = true;
    const arrive = () => { state.mode = 'runout'; };
    if (state.mode === 'tracking') {
      state.mode = 'cueing';
      motion = sequence(state, [{ key: 'yaw', to: () => deck.angles.runOut, duration: 2.5 * speed }], arrive);
    } else {
      state.mode = 'cueing';
      cueTo(() => deck.angles.runOut, arrive);
    }
  }

  /**
   * Turn the record over: arm back to its rest, platter brakes, the record lifts,
   * turns over and settles with the other side's label. Then whatever mode was
   * requested in the meantime is applied (usually: play from the lead-in).
   */
  function flipRecord() {
    if (flipping) return;
    flipping = true;
    state.motorOn = false;
    state.newSide = true;
    state.trackTime = 0;
    const armSteps = state.mode === 'parked' ? [] : [
      { key: 'lift', to: () => 1, duration: 0.45 * speed, ease: ease.out },
      { key: 'yaw', to: () => deck.angles.park, duration: 1.4 * speed },
      { key: 'lift', to: () => 0, duration: 0.5 * speed, ease: ease.out },
    ];
    state.mode = 'returning';
    motion = sequence(state, [
      ...armSteps,
      { key: 'recordLift', to: () => 1, duration: 0.8 * speed, ease: ease.out },
      { key: 'flip', to: () => 0.5, duration: 0.8 * speed, ease: ease.in },
      // edge-on, both faces are invisible: swap to the other side and keep turning
      { key: 'flip', to: () => 0, duration: 0.8 * speed, ease: ease.out,
        before: () => { state.flip = -0.5; side = side === 'A' ? 'B' : 'A'; drawLabel(); } },
      { key: 'recordLift', to: () => 0, duration: 0.7 * speed },
    ], () => {
      state.mode = 'parked';
      flipping = false;
      const next = target;
      target = null;          // force the pending mode to be applied
      api.setMode(next);
    });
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
    const tau = state.motorOn ? 0.45 : flipping ? 0.5 : 1.3;
    state.omega += (targetOmega - state.omega) * (1 - Math.exp(-dt / tau));
    if (!state.motorOn && state.omega < 0.01) state.omega = 0;
    state.angle = (state.angle - state.omega * dt) % (Math.PI * 2);
    deck.platter.rotation.y = state.angle;

    // The 33⅓ strobe row appears frozen once the platter is at speed.
    const locked = Math.abs(state.omega - RPM33) < RPM33 * 0.004;
    strobeRows.row33.rotation.y = locked ? -(state.angle % STROBE_SPACING) : 0;

    if (motion) {
      // a finishing motion may start the next one from its done-callback; keep that one
      const running = motion;
      if (!running(dt) && motion === running) motion = null;
    }

    // Turning the record over: rotate about its own diameter, raised above the spindle.
    const theta = state.flip * Math.PI, pivot = 3.3;
    deck.record.rotation.x = 0.0015 + theta;
    deck.record.position.set(0, state.recordLift * 7 + pivot - pivot * Math.cos(theta), -pivot * Math.sin(theta));

    if (state.mode === 'tracking') {
      state.trackTime += dt;
      state.yaw = armAngleForRadius(radiusAt(progressNow()));
    }

    // Arm: yaw plus a tiny lateral wobble from record eccentricity while in the groove.
    // The run-out groove is eccentric, so there the arm swings visibly once per turn.
    const inGroove = state.mode === 'tracking' || state.mode === 'runout' ? 1 : 0;
    const swing = state.mode === 'runout' ? 0.012 : 0.0012;
    arm.yaw.rotation.y = state.yaw + inGroove * Math.sin(state.angle) * swing;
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
  host.vinyl = { scene, camera, renderer, state, deck, orbit, tour };

  const api = {
    /** 'play' | 'stop' | 'side_end' */
    setMode(mode) {
      if (mode === target) return;
      target = mode;
      if (flipping) return;     // applied when the record is back on the platter
      ({ play, stop, side_end: sideEnd })[mode]?.();
    },
    /** The listener turned the record over: animate it, then continue on the new side. */
    flipRecord,
    /** subtitle: station name; image: a loaded cover, which turns the label into a picture label */
    setLabel({ subtitle, image } = {}) {
      label.subtitle = subtitle ?? undefined;
      label.image = image ?? undefined;
      drawLabel();
    },
    toggleCloseup: () => orbit.toggleCloseup(),
    toggleTour: () => (orbit.touring ? orbit.stopTour() : orbit.startTour()),
  };
  return api;
}
