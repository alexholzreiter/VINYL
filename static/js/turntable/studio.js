// Renderer, image-based lighting and the shadow catcher the turntable stands on.
import * as THREE from 'three';

export function createRenderer(host) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  host.appendChild(renderer.domElement);
  return renderer;
}

/**
 * A small virtual photo studio rendered into a PMREM environment map:
 * a dark room with a large warm softbox overhead, a cool strip light on the
 * right and a low bounce card in front. This is what the metal parts and the
 * vinyl reflect, so it matters more than the direct lights.
 */
function studioEnvironment(renderer) {
  const env = new THREE.Scene();
  const room = new THREE.Mesh(
    new THREE.BoxGeometry(100, 60, 100),
    new THREE.MeshBasicMaterial({ color: 0x15161a, side: THREE.BackSide }),
  );
  room.position.y = 20;
  env.add(room);

  const panel = (w, h, color, intensity, pos, lookAt = [0, 0, 0]) => {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(intensity), side: THREE.DoubleSide }),
    );
    m.position.set(...pos);
    m.lookAt(...lookAt);
    env.add(m);
  };
  panel(46, 30, 0xfff1dc, 6, [-6, 46, 6]);            // overhead softbox
  panel(6, 40, 0xcfdcff, 4, [46, 18, -10]);           // cool strip, right
  panel(4, 34, 0xffe2bc, 3, [-46, 14, -18]);          // warm kicker, left rear
  panel(60, 8, 0xffffff, 0.8, [0, 4, 48]);            // low bounce card, front
  panel(18, 18, 0xffd9a8, 2.2, [20, 30, 34]);         // small warm key, front right

  const pmrem = new THREE.PMREMGenerator(renderer);
  const target = pmrem.fromScene(env, 0.02);
  pmrem.dispose();
  env.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); });
  return target.texture;
}

export function createStudio(renderer) {
  const scene = new THREE.Scene();
  scene.environment = studioEnvironment(renderer);
  scene.environmentIntensity = 0.9;

  // Key light: soft, warm, from front-left above. Casts the main shadows.
  const key = new THREE.DirectionalLight(0xffe6c4, 2.2);
  key.position.set(-28, 60, 30);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.radius = 6;
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.02;
  Object.assign(key.shadow.camera, { left: -40, right: 40, top: 40, bottom: -40, near: 10, far: 160 });
  scene.add(key);

  // Cool rim from the back right separates the silhouette from the background.
  const rim = new THREE.DirectionalLight(0xbcd0ff, 1.4);
  rim.position.set(40, 30, -45);
  scene.add(rim);

  scene.add(new THREE.HemisphereLight(0xdfe6ff, 0x2a1d14, 0.35));

  // Invisible floor that only shows the shadow, so the deck sits on the page.
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(240, 240), new THREE.ShadowMaterial({ opacity: 0.45 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -8.4;
  floor.receiveShadow = true;
  scene.add(floor);

  // Soft ambient-occlusion blob directly under the plinth (shadow maps alone look too crisp).
  const blobCanvas = document.createElement('canvas');
  blobCanvas.width = blobCanvas.height = 256;
  const bctx = blobCanvas.getContext('2d');
  const g = bctx.createRadialGradient(128, 128, 20, 128, 128, 128);
  g.addColorStop(0, 'rgba(0,0,0,.75)'); g.addColorStop(0.6, 'rgba(0,0,0,.35)'); g.addColorStop(1, 'rgba(0,0,0,0)');
  bctx.fillStyle = g; bctx.fillRect(0, 0, 256, 256);
  const blob = new THREE.Mesh(
    new THREE.PlaneGeometry(70, 56),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(blobCanvas), transparent: true, depthWrite: false }),
  );
  blob.rotation.x = -Math.PI / 2;
  blob.position.y = -8.39;
  scene.add(blob);

  return { scene, key };
}
