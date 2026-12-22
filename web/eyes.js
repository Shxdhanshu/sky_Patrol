/* Real drone footage: the photo library behind the camera view, the video player, the height slider and the in-browser photo model. */
let library = {photos:[], samples:[], clips:[], ladder:[], places:[], others:[], cuts:{}};
const COLOURS = {0:'#ffd05c', 1:'#8fe3d0', 2:'#ff9d6b'}, THING = ['person', 'vehicle', 'bicycle'];
const libraryReady = fetch('photos/library.json').then(r => r.json()).then(d => { library = d; }).catch(() => {});

const boxSvg = boxes => boxes.map(([c, , x, y, w, h]) => `<rect x="${x-4}" y="${y-4}" width="${w+8}" height="${h+8}" fill="none" stroke="${COLOURS[c]}" stroke-width="2.4"/>`).join('');
function hash(s) { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
/* A real photo that fits what this look says: same light, high up or close, and the same sort of thing in it. */
function photoFor(step) {
  const kinds = step.readings.map(r => r.kind), h = step.t % 86400 / 3600;
  const kind = kinds.includes('person') || kinds.includes('unclear') ? 'person' : kinds.includes('vehicle') ? 'vehicle' : kinds.every(k => k === 'object' || k === 'gate') ? 'empty' : null;
  if (!kind) return null;                 // no fires, animals or gas leaks in the dataset: say so instead of showing something else
  const pool = library.photos.filter(p => p.night === (h >= 18 || h < 6) && p.far === (step.view === 'patrol') && p.kind === kind);
  return pool.length ? pool[hash(step.zone + kind) % pool.length] : null;
}

function count(boxes) {
  const n = [0, 0, 0]; boxes.forEach(b => n[b[0]]++);
  const many = ['people', 'vehicles', 'bicycles'];
  return n.map((k, i) => k ? `${k} ${k === 1 ? THING[i] : many[i]}` : '').filter(Boolean).join(', ') || 'nothing found';
}
function paint(ctx, boxes, names) {
  ctx.lineWidth = 2.4; ctx.font = '600 15px Barlow, sans-serif';
  for (const [c, s, x, y, w, h] of boxes) {
    ctx.strokeStyle = ctx.fillStyle = COLOURS[c]; ctx.strokeRect(x - 4, y - 4, w + 8, h + 8);
    if (names) ctx.fillText(`${THING[c]} ${Math.round(s * 100)}%`, x - 4, y > 24 ? y - 9 : y + h + 20);
  }
}

/* ---- footage ---- */
let clip = null, showBoxes = true;
function openClip(i) {
  clip = library.clips[i]; const v = document.querySelector('#clip'); if (!clip) return;
  v.src = 'photos/' + clip.file; v.play().catch(() => {});
  document.querySelector('#clip-title').textContent = clip.title; document.querySelector('#clip-note').textContent = clip.note;
  document.querySelectorAll('#clips button').forEach((b, k) => b.setAttribute('aria-pressed', k === i));
}
function tickClip() {
  const v = document.querySelector('#clip');
  if (clip && !document.querySelector('#tab-eyes').hidden) {
    const boxes = clip.frames[Math.min(clip.frames.length - 1, Math.floor(v.currentTime * clip.fps))] || [], ctx = document.querySelector('#clip-boxes').getContext('2d');
    ctx.clearRect(0, 0, 640, 512); if (showBoxes) paint(ctx, boxes, false);
    document.querySelector('#clip-now').textContent = `In this frame: ${count(boxes)}`;
    document.querySelector('#clip-play').textContent = v.paused ? 'Play' : 'Pause';
  }
  requestAnimationFrame(tickClip);
}
/* ---- every place, height and angle ---- */
const spot = {place:0, height:80, angle:60}; let tour = null;
function drawSpot() {
  const p = library.places[spot.place], $ = q => document.querySelector(q); if (!p) return;
  const heights = [...new Set(p.shots.map(s => s[0]))], nearest = (list, v) => list.reduce((a, b) => Math.abs(b - v) < Math.abs(a - v) ? b : a);
  spot.height = nearest(heights, spot.height); const angles = p.shots.filter(s => s[0] === spot.height).map(s => s[1]); spot.angle = nearest(angles, spot.angle);
  const [h, a, file, boxes] = p.shots.find(s => s[0] === spot.height && s[1] === spot.angle);
  $('#spot-pic').innerHTML = `<img src="photos/places/${file}.jpg" width="640" height="512" alt="${p.name} by ${p.light}, from ${h} metres at ${a} degrees"><svg viewBox="0 0 640 512">${boxSvg(boxes)}</svg>`;
  $('#spot-heights').innerHTML = heights.map(v => `<button data-h="${v}" aria-pressed="${v === h}">${v} m</button>`).join('');
  $('#spot-angles').innerHTML = [30, 40, 50, 60, 70, 80, 90].map(v => `<button data-a="${v}" aria-pressed="${v === a}" ${angles.includes(v) ? '' : 'disabled'}>${v}°</button>`).join('');
  const size = boxes.filter(b => b[0] === 0).map(b => Math.max(b[4], b[5])).sort((x, y) => x - y);
  $('#spot-text').innerHTML = `${a === 90 ? 'Looking straight down.' : a <= 40 ? 'Looking far across the ground.' : 'Looking down at a slant.'} The people who made the dataset marked <b>${count(boxes)}</b>.${size.length ? ` A person here is about <b>${Math.round(size[size.length >> 1])} pixels</b> long.` : ''}`;
}
function flySpot() {
  const b = document.querySelector('#spot-tour');
  if (tour) { clearInterval(tour); tour = null; b.textContent = 'Fly through this place'; return; }
  const shots = library.places[spot.place].shots; let i = shots.findIndex(s => s[0] === spot.height && s[1] === spot.angle); b.textContent = 'Stop';
  tour = setInterval(() => { i = (i + 1) % shots.length; [spot.height, spot.angle] = shots[i]; drawSpot(); }, 900);
}
const drawOthers = () => library.others.map(o => `<figure><div class="screen" style="aspect-ratio:${o.w}/${o.h}"><img src="photos/${o.file}" alt="${o.title}" loading="lazy"><svg viewBox="0 0 ${o.w} ${o.h}">${boxSvg(o.boxes)}</svg></div><figcaption><b>${o.title}</b><span>${o.text}</span><small><a href="${o.url}">${o.source}</a>, ${o.licence}</small></figcaption></figure>`).join('');

/* ---- the model, running in the visitor's browser ---- */
const ORT = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/';
let modelReady = null;
function model() {
  return modelReady ||= (async () => {
    if (!window.ort) await new Promise((ok, no) => { const s = document.createElement('script'); s.src = ORT + 'ort.wasm.min.js'; s.onload = ok; s.onerror = () => no(new Error('The model runner could not be downloaded. Check your connection and try again.')); document.head.append(s); });
    ort.env.wasm.numThreads = 1; ort.env.wasm.wasmPaths = ORT;
    return ort.InferenceSession.create('spotter.onnx', {executionProviders:['wasm']});
  })().catch(e => { modelReady = null; throw e; });
}
const overlap = (a, b) => { const w = Math.min(a[2]+a[4], b[2]+b[4]) - Math.max(a[2], b[2]), h = Math.min(a[3]+a[5], b[3]+b[5]) - Math.max(a[3], b[3]); return w <= 0 || h <= 0 ? 0 : w*h / (a[4]*a[5] + b[4]*b[5] - w*h); };
/* Peaks of the heat map become boxes. Same steps as boxes_of() in scripts/train_spotter.py. */
function peaks(heatmap, size, cuts) {
  const W = 160, H = 128, out = [];
  for (let c = 0; c < 3; c++) for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const v = heatmap[(c*H + y)*W + x]; if (v < cuts[THING[c]]) continue;
    let top = true;
    for (let j = Math.max(0, y-1); top && j <= Math.min(H-1, y+1); j++) for (let i = Math.max(0, x-1); i <= Math.min(W-1, x+1); i++) if (heatmap[(c*H + j)*W + i] > v) { top = false; break; }
    if (!top) continue;
    const at = k => size[(k*H + y)*W + x], w = Math.exp(at(0)), h = Math.exp(at(1));
    out.push([c, v, (x + at(2))*4 - w/2, (y + at(3))*4 - h/2, w, h]);
  }
  out.sort((a, b) => b[1] - a[1]); const keep = [];
  for (const b of out) if (keep.every(k => k[0] !== b[0] || overlap(k, b) < .5)) keep.push(b);
  return keep;
}
async function look(source) {             // source: an image. Returns boxes in 640x512 pixels and the grey picture
  const c = document.createElement('canvas'); c.width = 640; c.height = 512; const x = c.getContext('2d', {willReadFrequently:true});
  const w = source.naturalWidth || source.width, h = source.naturalHeight || source.height, k = Math.min(640 / w, 512 / h);
  x.fillStyle = '#777'; x.fillRect(0, 0, 640, 512); x.drawImage(source, (640 - w*k)/2, (512 - h*k)/2, w*k, h*k);
  const px = x.getImageData(0, 0, 640, 512).data, grey = new Float32Array(640*512);
  for (let i = 0; i < grey.length; i++) grey[i] = (px[i*4]*.299 + px[i*4+1]*.587 + px[i*4+2]*.114) / 255;
  const net = await model(), t = performance.now(), r = await net.run({photo:new ort.Tensor('float32', grey, [1, 1, 512, 640])});
  return {canvas:c, boxes:peaks(r.heat.data, r.size.data, library.cuts), ms:Math.round(performance.now() - t)};
}
