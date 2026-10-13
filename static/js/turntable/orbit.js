// Damped orbit camera with limits that keep the turntable presentable from every angle.
import * as THREE from 'three';

const OVERVIEW = { target: new THREE.Vector3(0, -1, 1.5), azimuth: 0.32, polar: 0.92, zoom: 1 };
const CLOSEUP = { target: new THREE.Vector3(5, 3, 2), azimuth: 0.55, polar: 0.82, zoom: 0.5 };
const LIMITS = { azimuth: [-1.1, 1.1], polar: [0.35, 1.32] };

export function createOrbit(camera, element, { reducedMotion = false, radius = 31 } = {}) {
  const goal = { ...OVERVIEW, target: OVERVIEW.target.clone() };
  const now = { ...OVERVIEW, target: OVERVIEW.target.clone() };
  let dragging = null, lastInput = -Infinity, closeup = false;

  const clamp = THREE.MathUtils.clamp;
  const touched = () => { lastInput = performance.now(); };

  element.addEventListener('pointerdown', e => {
    if (e.target.closest('button')) return;   // overlay buttons keep their own clicks
    dragging = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: 0, touch: e.pointerType === 'touch' };
    element.setPointerCapture(e.pointerId);
    touched();
  });
  element.addEventListener('pointermove', e => {
    if (!dragging || dragging.id !== e.pointerId) return;
    const dx = e.clientX - dragging.x, dy = e.clientY - dragging.y;
    dragging.x = e.clientX; dragging.y = e.clientY;
    dragging.moved += Math.abs(dx) + Math.abs(dy);
    goal.azimuth = clamp(goal.azimuth - dx * 0.006, ...LIMITS.azimuth);
    // on touch, vertical swipes belong to page scrolling (touch-action: pan-y)
    if (!dragging.touch) goal.polar = clamp(goal.polar - dy * 0.005, ...LIMITS.polar);
    touched();
  });
  const release = () => { dragging = null; };
  element.addEventListener('pointerup', release);
  element.addEventListener('pointercancel', release);
  element.addEventListener('dblclick', () => api.toggleCloseup());
  element.addEventListener('keydown', e => {
    const step = { ArrowLeft: [0.12, 0], ArrowRight: [-0.12, 0], ArrowUp: [0, -0.08], ArrowDown: [0, 0.08] }[e.key];
    if (!step) return;
    e.preventDefault();
    goal.azimuth = clamp(goal.azimuth + step[0], ...LIMITS.azimuth);
    goal.polar = clamp(goal.polar + step[1], ...LIMITS.polar);
    touched();
  });

  const spherical = new THREE.Spherical();
  const api = {
    goal,
    /** distance travelled by the current drag, used to tell clicks from drags */
    get dragDistance() { return dragging?.moved ?? 0; },
    toggleCloseup() {
      closeup = !closeup;
      const view = closeup ? CLOSEUP : OVERVIEW;
      Object.assign(goal, { azimuth: view.azimuth, polar: view.polar, zoom: view.zoom });
      goal.target.copy(view.target);
      touched();
    },
    update(dt, time) {
      const k = reducedMotion ? 1 : 1 - Math.exp(-dt * 6);
      // gentle idle sway once the visitor has left the camera alone for a while
      const idle = !reducedMotion && time - lastInput > 8000 && !closeup;
      const sway = idle ? Math.sin(time / 9000) * 0.1 : 0;
      now.azimuth += (goal.azimuth + sway - now.azimuth) * k;
      now.polar += (goal.polar - now.polar) * k;
      now.zoom += (goal.zoom - now.zoom) * k;
      now.target.lerp(goal.target, k);

      // fit the whole deck regardless of aspect ratio
      const vFov = THREE.MathUtils.degToRad(camera.fov);
      const hFov = 2 * Math.atan(Math.tan(vFov / 2) * camera.aspect);
      // the deck is wider than deep, so portrait screens need more room than the sphere suggests
      const fit = clamp(1.45 - 0.45 * camera.aspect, 0.82, 1.15);
      const distance = (radius / Math.sin(Math.min(vFov, hFov) / 2)) * fit * now.zoom;
      spherical.set(distance, now.polar, now.azimuth);
      camera.position.setFromSpherical(spherical).add(now.target);
      camera.lookAt(now.target);
    },
  };
  return api;
}
