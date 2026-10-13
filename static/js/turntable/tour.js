// "Kamerafahrt": an endless, music-video style camera tour around the deck.
// Each shot is a slow dolly between two poses; between shots the camera flies
// on an arc above the deck so it never passes through the turntable.
import * as THREE from 'three';

const V = (x, y, z) => new THREE.Vector3(x, y, z);
const UP = V(0, 1, 0);
const smooth = t => t * t * (3 - 2 * t);
const inOut = t => t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;

/**
 * Shot list. Poses are functions so shots can follow moving parts (the stylus
 * creeps inward while playing). Units are centimetres, the plinth top is y = 0.
 * `up` tilts the horizon; for the top-down shot it turns the frame slowly.
 */
function shots(anchors) {
  const spindle = V(-5, 3.4, 0);
  return [
    { // establishing: slow half orbit at mid height
      duration: 11, fov: [30, 28],
      pose: t => {
        const a = -0.9 + 1.5 * t;
        return { pos: V(Math.sin(a) * 72, 34 - 6 * t, Math.cos(a) * 72), target: V(0, -1, 1) };
      },
    },
    { // macro: right next to the stylus riding the groove
      duration: 8, fov: [24, 20],
      pose: t => {
        const s = anchors.stylus();
        return { pos: s.clone().add(V(-7 + 3 * t, 2.6 - 0.6 * t, 10 - 3 * t)), target: s.clone().add(V(0, 0.4, 0)) };
      },
    },
    { // grazing pass over the grooves: the anisotropic sheen comes alive at this angle
      duration: 8, fov: [32, 30],
      pose: t => ({ pos: V(-30 + 14 * t, 5.2 - 0.5 * t, 19 - 2 * t), target: V(-4 + 2 * t, 3.4, -2) }),
    },
    { // straight down onto the spinning label, the frame turning slowly
      duration: 8, fov: [30, 24],
      pose: t => {
        const roll = 0.4 + 0.9 * t;
        return { pos: spindle.clone().add(V(0, 46 - 16 * t, 0)), target: spindle, up: V(Math.sin(roll), 0, -Math.cos(roll)) };
      },
    },
    { // profile along the tonearm, from bearing to headshell
      duration: 8, fov: [26, 24],
      pose: t => ({ pos: V(34 - 4 * t, 9.5 - 1.5 * t, -4 + 10 * t), target: anchors.stylus().lerp(V(14, 5.5, -9.5), 0.55 - 0.3 * t) }),
    },
    { // strobe dots glowing in the lamp light
      duration: 7, fov: [26, 24],
      pose: t => ({ pos: V(-38 + 5 * t, 7 - 1.2 * t, 31 - 4 * t), target: V(-13, 2, 8) }),
    },
    { // low dolly along the front, past the badge
      duration: 9, fov: [30, 30],
      pose: t => ({ pos: V(-26 + 52 * t, -1 + 2 * t, 40 - 3 * Math.sin(Math.PI * t)), target: V(-12 + 24 * t, -1.5, 0) }),
    },
  ];
}

export function createTour(camera, anchors, { reducedMotion = false } = {}) {
  const list = shots(anchors);
  const TRANSITION = reducedMotion ? 0.01 : 2.8;
  let active = false, index = 0, phase = 'transition', t = 0, time = 0;
  const from = { pos: V(0, 0, 0), target: V(0, 0, 0), up: UP.clone(), fov: camera.fov };
  const look = V(0, 0, 0), tmp = V(0, 0, 0);

  const poseOf = (shot, u) => {
    const p = shot.pose(u);
    return { pos: p.pos, target: p.target, up: p.up ?? UP, fov: THREE.MathUtils.lerp(shot.fov[0], shot.fov[1], u) };
  };

  function capture() {
    from.pos.copy(camera.position);
    camera.getWorldDirection(tmp);
    from.target.copy(camera.position).addScaledVector(tmp, 40);
    from.up.copy(camera.up);
    from.fov = camera.fov;
  }

  function apply(pose) {
    camera.position.copy(pose.pos);
    camera.up.copy(pose.up).normalize();
    if (camera.fov !== pose.fov) {
      camera.fov = pose.fov;
      camera.updateProjectionMatrix();
    }
    look.copy(pose.target);
    camera.lookAt(look);
  }

  return {
    get active() { return active; },
    start() {
      active = true;
      index = 0;
      phase = 'transition';
      t = 0;
      capture();
    },
    stop() {
      active = false;   // the orbit eases the horizon and field of view back
    },
    /** Jump straight into a shot (debugging, README screenshots). */
    jump(shotIndex, progress = 0.5) {
      index = ((shotIndex % list.length) + list.length) % list.length;
      phase = 'shot';
      t = progress;
    },
    update(dt) {
      if (!active) return false;
      time += dt;
      const shot = list[index];
      if (phase === 'transition') {
        t = Math.min(1, t + dt / TRANSITION);
        const e = inOut(t), end = poseOf(shot, 0);
        // fly on an arc: the control point sits above and outside the midpoint
        const mid = from.pos.clone().lerp(end.pos, 0.5);
        const out = V(mid.x, 0, mid.z).normalize().multiplyScalar(18);
        const ctrl = mid.add(out).add(V(0, 26, 0));
        const a = from.pos.clone().lerp(ctrl, e), b = ctrl.clone().lerp(end.pos, e);
        apply({
          pos: a.lerp(b, e),
          target: from.target.clone().lerp(end.target, e),
          up: from.up.clone().lerp(end.up, e),
          fov: THREE.MathUtils.lerp(from.fov, end.fov, e),
        });
        if (t >= 1) { phase = 'shot'; t = 0; }
      } else {
        t = Math.min(1, t + dt / shot.duration);
        const pose = poseOf(shot, smooth(t));
        if (!reducedMotion) {
          // a little steadicam float so shots don't feel computer-perfect
          pose.pos = pose.pos.clone().add(V(Math.sin(time * 0.9) * 0.12, Math.sin(time * 1.3) * 0.08, Math.cos(time * 0.7) * 0.12));
        }
        apply(pose);
        if (t >= 1) {
          capture();
          index = (index + 1) % list.length;
          phase = 'transition';
          t = 0;
        }
      }
      return true;
    },
  };
}
