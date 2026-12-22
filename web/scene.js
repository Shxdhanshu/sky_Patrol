/* The site drawn from above at an angle: buildings, fence, the places it watches, and the drone with its view cone. */
const HEAT = [[0,[38,30,84]],[4,[92,34,122]],[8,[176,48,104]],[12,[232,104,52]],[20,[252,206,92]]];
function heat(min) {      // thermal colours: cold = just seen, hot = long unseen
  for (let i = 1; i < HEAT.length; i++) {
    const [a, c] = HEAT[i-1], [b, d] = HEAT[i];
    if (min <= b) { const k = Math.max(0, (min - a) / (b - a)); return `rgb(${c.map((v, j) => Math.round(v + (d[j] - v) * k))})`; }
  }
  return `rgb(${HEAT.at(-1)[1]})`;
}
const ANG = 24 * Math.PI / 180, K = 1.72;
const iso = (x, y, z = 0) => [380 + (x * Math.cos(ANG) - y * Math.sin(ANG)) * K, 250 - (x * Math.sin(ANG) + y * Math.cos(ANG)) * K * .52 - z * K * .8];
const pts = list => list.map(p => iso(...p).map(v => v.toFixed(1)).join()).join(' ');
const flat = (x0, y0, x1, y1, fill, extra = '') => `<polygon points="${pts([[x0,y0],[x1,y0],[x1,y1],[x0,y1]])}" fill="${fill}" ${extra}/>`;
const box = (x0, y0, x1, y1, h, top = '#7f938c', south = '#4f615b', west = '#61746d') =>
  `<polygon points="${pts([[x0,y0],[x1,y0],[x1,y0,h],[x0,y0,h]])}" fill="${south}"/><polygon points="${pts([[x0,y0],[x0,y1],[x0,y1,h],[x0,y0,h]])}" fill="${west}"/><polygon points="${pts([[x0,y0,h],[x1,y0,h],[x1,y1,h],[x0,y1,h]])}" fill="${top}"/>`;
const ring = (x, y, r, n = 40) => pts(Array.from({length:n}, (_, i) => [x + r * Math.cos(i / n * 6.283), y + r * Math.sin(i / n * 6.283)]));
const tank = (x, y, r, h) => { const [cx, cy] = iso(x, y), [, ty] = iso(x, y, h), rx = r * K, ry = r * K * .52;
  return `<path d="M${cx-rx} ${ty}V${cy}A${rx} ${ry} 0 0 0 ${cx+rx} ${cy}V${ty}Z" fill="#5a6d66"/><ellipse cx="${cx}" cy="${ty}" rx="${rx}" ry="${ry}" fill="#8b9f98"/>`; };
function fence() {
  const c = [[-172,-176],[226,-176],[226,176],[-172,176],[-172,-176]]; let posts = '';
  for (let i = 0; i < 4; i++) for (let k = 0; k <= 1; k += .1) { const x = c[i][0] + (c[i+1][0] - c[i][0]) * k, y = c[i][1] + (c[i+1][1] - c[i][1]) * k; const a = iso(x, y), b = iso(x, y, 9); posts += `M${a}L${b}`; }
  return `<path d="${posts}" stroke="#93a69f" stroke-width="1.4"/><polyline points="${pts(c.map(p => [...p, 9]))}" fill="none" stroke="#93a69f" stroke-width="1.2"/><polyline points="${pts(c.map(p => [...p, 5]))}" fill="none" stroke="#93a69f" stroke-width=".7"/>`;
}
const DRONE = `<g class="drone-body"><path d="M-17 -8L17 8M17 -8L-17 8" stroke="#12201d" stroke-width="3.4" stroke-linecap="round"/><rect x="-8" y="-5" width="16" height="11" rx="4" fill="#12201d"/><circle cy="4" r="2.6" fill="#ffd05c"/>${[[-17,-8],[17,-8],[-17,8],[17,8]].map(([x, y]) => `<g transform="translate(${x} ${y})"><ellipse rx="12" ry="5" fill="#12201d" fill-opacity=".13"/><ellipse class="rotor" rx="12" ry="1.3" fill="#12201d"/></g>`).join('')}</g>`;
/* zones: {id:{x,y,r,label}}, ages: {id: minutes unseen}, hot: Set of ids with a fresh alert, at: zone id or 'dock', alt: metres */
function drawScene(el, zones, ages, hot, at, alt, trail) {
  const z = zones[at] || {x:0, y:0, r:14}, [gx, gy] = iso(z.x, z.y), [dx, dy] = iso(z.x, z.y, alt * .62 + 6), rx = z.r * K, ry = rx * .52;
  if (!el.firstChild) el.innerHTML = `<svg viewBox="-22 0 890 470" role="img"><title></title><g>
      ${flat(-172,-176,226,176,'#c5cfcb')}${flat(-32,-176,-8,20,'#aeb9b5')}${flat(-172,-30,226,-8,'#aeb9b5')}${flat(-160,20,-8,34,'#aeb9b5')}${flat(100,20,118,176,'#aeb9b5')}
      ${Array.from({length:6}, (_, i) => `<polyline points="${pts([[60 + i*13,-150],[60 + i*13,-118]])}" fill="none" stroke="#eef2f0" stroke-width="1.6"/>`).join('')}</g>
      <g class="places"></g><g class="solid-things">${fence()}
      ${box(-60,95,-10,130,20)}${tank(-140,96,13,17)}${tank(-108,104,13,17)}${box(-165,60,-140,78,10)}
      ${box(130,8,205,42,20)}${box(-165,-62,-110,-34,16)}${box(16,40,62,78,14)}${box(-52,-168,-38,-150,10)}
      ${box(68,-146,76,-126,4,'#dfe7e4','#94a59f','#b1bfba')}${box(94,-146,102,-126,4,'#dfe7e4','#94a59f','#b1bfba')}
      ${flat(-13,-13,13,13,'#12201d')}<polygon points="${ring(0,0,9)}" fill="none" stroke="#ffd05c" stroke-width="2"/></g>
      <polyline class="trail" fill="none"/><path class="cone"/><g class="drone">${DRONE}</g><g class="labels"></g></svg>`;
  el.querySelector('title').textContent = `Site from above. The drone is at ${zones[at] ? zones[at].label : 'its dock'}.`;
  el.querySelector('.places').innerHTML = Object.entries(zones).map(([id, p]) => `<g data-zone="${id}" tabindex="0" role="button" aria-label="${p.label}, unseen for ${Math.round(ages[id])} minutes"><polygon points="${ring(p.x, p.y, p.r)}" fill="${heat(ages[id])}" fill-opacity=".72" stroke="${hot.has(id) ? '#c22a4f' : '#12201d'}" stroke-width="${hot.has(id) ? 5 : 1}"/></g>`).join('');
  el.querySelector('.labels').innerHTML = Object.entries(zones).map(([id, p]) => { const [x, y] = iso(p.x, p.y), m = Math.round(ages[id]), by = p.y > 90 ? y - p.r * K * .52 - 9 : y + p.r * K * .52 + 15;
    return `<g data-zone="${id}"><text x="${x}" y="${by}" text-anchor="middle" class="zl">${p.label}<tspan class="zm" dx="6">${m < 1 ? 'now' : m + ' min'}</tspan></text></g>`; }).join('');
  el.querySelector('.trail').setAttribute('points', trail.map(id => zones[id] ? iso(zones[id].x, zones[id].y, 30) : iso(0, 0, 6)).map(p => p.join()).join(' '));
  el.querySelector('.cone').setAttribute('d', alt > 0 ? `M${dx} ${dy}L${gx - rx} ${gy}A${rx} ${ry} 0 0 0 ${gx + rx} ${gy}Z` : '');
  const d = el.querySelector('.drone'); d.style.transform = `translate(${dx}px,${dy}px)`; d.classList.toggle('parked', !(alt > 0));
}
