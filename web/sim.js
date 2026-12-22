/* A computer-drawn thermal view of the simulated site. Unlike the real stand-in photos it shows what this look describes, from any angle.
   Brightness stands for warmth: people, engines and fire are bright, metal and trees are dark. */
import * as T from './vendor/three.module.min.js';

const W = 480, H = 322, G = v => new T.Color(v, v, v);
let renderer, scene, camera, things, step = null, angle = 50, turn = 0, spot = new T.Vector3(), raf = 0, fires = [];
const canvas = Object.assign(document.createElement('canvas'), {width:W, height:H, className:'drawn'});
const at = (x, y, h = 0) => new T.Vector3(x, h, -y);                   // site metres: x east, y north, h up
const mat = v => new T.MeshLambertMaterial({color:G(v)}), glow = v => new T.MeshBasicMaterial({color:G(v)});
const rnd = seed => { let s = seed; return () => (s = (s * 16807) % 2147483647) / 2147483647; };
const code = s => { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 2147483647; return h || 1; };

function mesh(geo, material, p, parent = scene) { const m = new T.Mesh(geo, material); m.position.copy(p); parent.add(m); return m; }
const block = (x0, y0, x1, y1, h, v, parent) => mesh(new T.BoxGeometry(x1 - x0, h, y1 - y0), mat(v), at((x0 + x1) / 2, (y0 + y1) / 2, h / 2), parent);

function groundTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 1024; const g = c.getContext('2d'), r = rnd(11);
  g.fillStyle = '#6c6c6c'; g.fillRect(0, 0, 1024, 1024);
  for (let i = 0; i < 900; i++) { const v = 60 + r() * 95 | 0; g.fillStyle = `rgba(${v},${v},${v},.16)`; g.beginPath(); g.ellipse(r() * 1024, r() * 1024, 8 + r() * 46, 6 + r() * 30, r() * 3, 0, 7); g.fill(); }
  const px = x => (x + 260) / 520 * 1024, py = y => (260 - y) / 520 * 1024;
  const road = (a, b, c2, d) => { g.fillStyle = '#9a9a9a'; g.fillRect(px(a), py(d), px(c2) - px(a), py(b) - py(d)); g.fillStyle = 'rgba(190,190,190,.35)'; g.fillRect(px(a), py(d), px(c2) - px(a), 3); };
  road(-32, -260, -8, 20); road(-172, -30, 226, -8); road(-160, 20, -8, 34); road(100, 20, 118, 176); road(52, -152, 132, -96);
  g.strokeStyle = 'rgba(215,215,215,.7)'; g.lineWidth = 2; for (let x = 56; x <= 128; x += 6) { g.beginPath(); g.moveTo(px(x), py(-150)); g.lineTo(px(x), py(-136)); g.stroke(); }
  for (let i = 0; i < 14000; i++) { const v = r() * 255 | 0; g.fillStyle = `rgba(${v},${v},${v},.07)`; g.fillRect(r() * 1024, r() * 1024, 2, 2); }
  const t = new T.CanvasTexture(c); t.anisotropy = 4; return t;
}
function build() {
  renderer = new T.WebGLRenderer({canvas, antialias:true, preserveDrawingBuffer:true}); renderer.setSize(W, H, false);
  scene = new T.Scene(); scene.background = G(.12); scene.fog = new T.Fog(G(.2), 120, 420);
  camera = new T.PerspectiveCamera(38, W / H, .5, 700);
  scene.add(new T.HemisphereLight(0xffffff, 0x777777, 1.25)); const sun = new T.DirectionalLight(0xffffff, .9); sun.position.set(-80, 120, 60); scene.add(sun);
  const floor = new T.Mesh(new T.PlaneGeometry(520, 520), new T.MeshBasicMaterial({map:groundTexture(), color:G(.36)})); floor.rotation.x = -Math.PI / 2; scene.add(floor);
  [[-60,95,-10,130,9,.2],[-165,60,-140,78,5,.22],[150,-2,205,34,9,.2],[-165,-62,-118,-34,7,.24],[16,40,62,78,6,.22],[-52,-168,-38,-150,4,.3]].forEach(([a, b, c, d, h, v]) => {
    block(a, b, c, d, h, v); const n = Math.floor((c - a) / 7);
    for (let i = 0; i < n; i++) mesh(new T.PlaneGeometry(2.6, 2), glow(.55 + (i * 37 % 10) / 40), at(a + 4 + i * 7, b - .06, h * .55)); });
  [[-140,96],[-108,104]].forEach(([x, y]) => mesh(new T.CylinderGeometry(9, 9, 11, 28), mat(.3), at(x, y, 5.5)));
  block(-7, -7, 7, 7, .5, .5);
  const r = rnd(5);
  for (let i = 0; i < 120; i++) { const side = i % 4, k = r() * 380 - 180, off = 192 + r() * 45, x = side === 0 ? k : side === 1 ? 236 + r() * 40 : side === 2 ? k : -186 - r() * 50, y = side === 0 ? off : side === 1 ? k : side === 2 ? -off : k;
    if (Math.abs(x + 20) < 18 && y < 0) continue; mesh(new T.IcosahedronGeometry(2.4 + r() * 2.8, 1), mat(.1 + r() * .09), at(x, y, 3 + r() * 2)).scale.set(1, .7 + r() * .4, 1); for (let j = 0; j < 3; j++) mesh(new T.IcosahedronGeometry(1.2 + r() * 1.7, 1), mat(.1 + r() * .12), at(x + (r() - .5) * 6, y + (r() - .5) * 6, 2 + r() * 3)); }
  [[70,-140],[88,-140],[112,-140],[122,-108]].forEach(([x, y]) => car(scene, x, y, 0, .09, false));
  fence(-172, 176, 226, 176); fence(226, -176, 226, 176); fence(-172, -176, -40, -176); fence(0, -176, 226, -176); fence(-172, -176, -172, 176);
  things = new T.Group(); scene.add(things);
}
function fence(x0, y0, x1, y1) {
  const n = Math.round(Math.hypot(x1 - x0, y1 - y0) / 3), pts = [], line = (a, b) => pts.push(a, b);
  for (let i = 0; i <= n; i++) { const k = i / n, x = x0 + (x1 - x0) * k, y = y0 + (y1 - y0) * k; line(at(x, y), at(x, y, 2.6)); }
  for (let h = .3; h <= 2.6; h += .46) line(at(x0, y0, h), at(x1, y1, h));
  scene.add(new T.LineSegments(new T.BufferGeometry().setFromPoints(pts), new T.LineBasicMaterial({color:G(.42)})));
}

/* ---- the things a look can describe ---- */
function limb(g, a, b, r, v) { const d = b.clone().sub(a), m = mesh(new T.CapsuleGeometry(r, Math.max(.01, d.length()), 3, 8), glow(v), a.clone().add(b).multiplyScalar(.5), g); m.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d.normalize()); }
function person(parent, x, y, pose, face = 0) {
  const g = new T.Group(), P = (a, b, c) => new T.Vector3(a, b, c), body = .96, cloth = .8;
  const low = ['cutting','crouching','kneeling','forcing'].includes(pose), reach = low || pose === 'climbing', hip = low ? .55 : .92, neck = low ? 1.08 : 1.45, lean = low ? .3 : 0;
  limb(g, P(0, hip, 0), P(lean, neck, 0), .2, cloth); mesh(new T.SphereGeometry(.16, 12, 10), glow(1), P(lean * 1.2, neck + .27, 0), g);
  const stride = pose === 'walking' || pose === 'running' ? .28 : .06;
  limb(g, P(0, hip, .12), P(low ? .38 : stride, .1, .14), .1, cloth); limb(g, P(0, hip, -.12), P(low ? -.3 : -stride, .1, -.14), .1, cloth);
  limb(g, P(lean, neck - .08, .22), reach ? P(lean + .6, neck + (pose === 'climbing' ? .5 : -.15), .1) : P(.05, hip + .05, .3), .075, body); limb(g, P(lean, neck - .08, -.22), reach ? P(lean + .6, neck + (pose === 'climbing' ? .35 : -.25), -.1) : P(-.05, hip + .05, -.3), .075, body);
  g.position.copy(at(x, y, pose === 'climbing' ? 1.1 : pose === 'lying' ? .22 : 0)); g.rotation.y = face; if (pose === 'lying') { g.rotation.z = Math.PI / 2; g.rotation.order = 'YXZ'; }
  g.scale.setScalar(1.12); parent.add(g); return g;
}
function car(parent, x, y, face, v = .1, warm = true, van = false) {
  const g = new T.Group(), L = van ? 5.6 : 4.4, h = van ? 2.3 : 1.45;
  mesh(new T.BoxGeometry(L, h * .55, 1.9), mat(v), new T.Vector3(0, h * .4, 0), g); mesh(new T.BoxGeometry(L * (van ? .8 : .52), h * .5, 1.7), mat(v * 1.9), new T.Vector3(van ? -.5 : -.2, h * .85, 0), g);
  if (warm) { mesh(new T.BoxGeometry(L * .2, h * .3, 1.6), glow(.97), new T.Vector3(L * .41, h * .53, 0), g); mesh(new T.PlaneGeometry(L * .5, 1.7), glow(.8), new T.Vector3(L * .25, .06, 0), g).rotation.x = -Math.PI / 2; }
  for (const a of [-1, 1]) for (const b of [-1, 1]) { const w = mesh(new T.CylinderGeometry(.34, .34, .22, 14), glow(warm ? .75 : .3), new T.Vector3(a * L * .32, .34, b * .92), g); w.rotation.x = Math.PI / 2; }
  g.position.copy(at(x, y)); g.rotation.y = face; parent.add(g); return g;
}
function animal(x, y) { const g = new T.Group(), P = (a, b, c) => new T.Vector3(a, b, c); limb(g, P(-.35, .5, 0), P(.35, .52, 0), .17, .95); mesh(new T.SphereGeometry(.15, 10, 8), glow(1), P(.62, .72, 0), g);
  for (const a of [-.32, .32]) for (const b of [-.1, .1]) limb(g, P(a, .42, b), P(a, .06, b), .05, .85); g.position.copy(at(x, y)); g.scale.setScalar(1.2); things.add(g); }
function plume(x, y, bright, n, rise, size) { const r = rnd(n * 7 + 3), list = [];
  for (let i = 0; i < n; i++) { const k = i / n, m = mesh(new T.SphereGeometry(size * (.4 + k * 1.5), 12, 10), new T.MeshBasicMaterial({color:G(bright(k)), transparent:true, opacity:.5 * (1 - k * .75), depthWrite:false}), at(x + (r() - .5) * 2 + k * rise * .5, y + (r() - .5) * 2, .4 + k * rise), things); list.push(m); } return list; }

function place(s) {
  things.clear(); fires = [];
  const z = window.siteZones?.[s.zone]; if (!z) return;
  const edge = {east_fence:[222, z.y], north_fence:[z.x, 172], chemical_store:[-150, 57.5], garage:[-140, -64.5], loading_bay:[172, -4.5], main_gate:[-20, -160]}[s.zone] || [z.x + 4, z.y - 4];
  const [cx, cy] = edge, r = rnd(code(s.zone)), out = s.zone === 'east_fence' ? 0 : Math.PI / 2; spot = at(cx, cy, 1);
  let n = 0;
  for (const d of s.readings) {
    const k = n++, dx = k ? (k % 2 ? -1 : 1) * (2.4 + k * 1.3) : 0, dy = k ? (r() - .5) * 5 : 0, act = d.activity || 'standing', touching = ['cutting','climbing','forcing'].includes(act);
    const [x, y] = s.zone === 'east_fence' ? [cx + (touching ? 3 : -3), cy + dx] : s.zone === 'north_fence' ? [cx + dx, cy + (touching ? 3 : -3)] : [cx + dx, touching ? cy + 1.7 : cy + dy];
    if (d.kind === 'person') person(things, x, y, act, touching ? out : r() * 6);
    else if (d.kind === 'vehicle') car(things, x - (s.zone === 'east_fence' ? 5 : 0), y - (s.zone === 'north_fence' ? 5 : 0) + 4, s.zone === 'east_fence' ? Math.PI / 2 :   .3, .07, true, /van|truck/.test(d.label || d.says || ''));
    else if (d.kind === 'animal') animal(x, y);
    else if (d.kind === 'fire') fires = plume(x, y, d.label === 'smoke' ? c => .75 - c * .3 : c => 1 - c * .45, 16, 9, 1.1);
    else if (d.kind === 'hazard' && /drone/.test(d.label || '')) { const g = new T.Group(); for (const a of [.78, -.78]) mesh(new T.BoxGeometry(2, .1, .14), glow(.85), new T.Vector3(), g).rotation.y = a; mesh(new T.BoxGeometry(.6, .28, .6), glow(1), new T.Vector3(), g); g.position.copy(at(x, y, 7)); things.add(g); }
    else if (d.kind === 'hazard' && /flood/.test(d.label || '')) mesh(new T.CircleGeometry(9, 40), glow(.16), at(x, y, .08), things).rotation.x = -Math.PI / 2;
    else if (d.kind === 'hazard') fires = plume(x, y, /explo/.test(d.label || '') ? c => 1 - c * .5 : () => .1, 18, 8, 1.4);
    else if (d.kind === 'gate') { const m = block(-6, -.1, 0, .1, 2.4, .6, things); m.position.copy(at(cx + 6, cy, 1.2)); m.rotation.y = 1.1; }
    else if (d.kind === 'object') { const m = mesh(new T.SphereGeometry(1.3, 9, 6), mat(.42), at(x, y, .3), things); m.scale.set(1.5, .35, 1); }
    else mesh(new T.SphereGeometry(.75, 10, 8), glow(.7), at(x, y, .8), things).scale.set(.8, 1.2, .8);
  }
  const seen = things.children.filter(m => m.isGroup); if (seen.length) { spot.set(0, 0, 0); seen.forEach(m => spot.add(m.position)); spot.divideScalar(seen.length).setY(1); }      // keep everything in view
}
function aim() {
  camera.fov = {low:27, thermal:32}[step.view] || 38; camera.updateProjectionMatrix();
  const h = Math.max(6, step.telemetry.alt), a = Math.min(89.5, angle) * Math.PI / 180, back = h / Math.tan(a), base = Math.atan2(spot.z, spot.x) + Math.PI + turn;
  camera.position.set(spot.x + Math.cos(base) * back, h, spot.z + Math.sin(base) * back); camera.up.set(0, 1, 0);
  if (angle > 88) camera.up.set(Math.cos(base + Math.PI), 0, Math.sin(base + Math.PI));
  camera.lookAt(spot); renderer.render(scene, camera);
}
function flicker() { cancelAnimationFrame(raf); if (!fires.length || !canvas.isConnected || matchMedia('(prefers-reduced-motion:reduce)').matches) return;
  const t = performance.now() / 300; fires.forEach((m, i) => m.scale.setScalar(1 + Math.sin(t + i * 1.7) * .13)); renderer.render(scene, camera); raf = requestAnimationFrame(flicker); }

window.simView = {
  canvas,
  show(s) { step = s; place(s); turn = 0; aim(); canvas.style.filter = s.view === 'patrol' ? 'blur(1.1px)' : s.view === 'thermal' ? 'blur(.6px)' : ''; flicker(); },
  setAngle(a) { angle = a; if (step) aim(); }, turnBy(d) { turn += d; if (step) aim(); }, get angle() { return angle; },
};
try { build(); } catch { window.simView = null; }      // no WebGL: the page keeps showing real photos
document.dispatchEvent(new Event('simready'));
