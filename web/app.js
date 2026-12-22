const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const hm = t => { t = Math.floor(t) % 86400; return String(Math.floor(t/3600)).padStart(2,'0') + ':' + String(Math.floor(t%3600/60)).padStart(2,'0'); };
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : '';
const VIEW = {patrol:'from patrol height', thermal:'in thermal', low:'low and close', dock:'in its dock', refused:'waiting'};
const FRESH = () => ({watch:'night-17', second_look:true, gap_aware:true, sensors:false, wind:null, inputs:[], decisions:{}, verdicts:{}});
let camera = 'drawn', site, run, pos = 0, timer = null, session = FRESH();

async function api(path, body) {
  const r = await fetch('/api/' + path, body ? {method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify(body)} : {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'That did not work. Check the form and try again.');
  return d;
}
const fail = e => { $('#error').hidden = false; $('#error').textContent = e.message; scrollTo(0, 0); };
const label = z => site.zones[z]?.label || 'Dock';
const ref = id => `<button class="ref" data-frame="${id}">${id}</button>`;
const mins = m => m < 1 ? 'less than a minute' : `${Math.round(m)} minute${Math.round(m) === 1 ? '' : 's'}`;

async function load(seek) {
  stop(); $('#error').hidden = true; document.body.style.cursor = 'progress';
  try {
    run = await api('run', session);
    const i = run.steps.findIndex(s => s.t >= (seek ?? 0)); pos = i < 0 ? run.steps.length - 1 : i;
    drawRibbon(); draw(); drawHandover(); drawFrames();
    const flown = run.steps.some(s => s.id);
    $('#wind-warning').hidden = !run.grounded_min;
    $('#wind-warning').textContent = flown ? `The wind kept the drone on the ground for ${run.grounded_min} minutes. Nobody was watching then.` : 'Not monitored: the wind was too strong to fly. This is not a quiet night, it is an unwatched one.';
    const active = run.incidents.filter(i => !i.withdrawn && i.verdict !== 'false_alarm').length;
    $('#n-inc').textContent = active || '';
  } catch (e) { fail(e); } finally { document.body.style.cursor = ''; }
}

/* ---- tonight: camera ---- */
function age(zone, t) { let last = run.start; for (const l of run.coverage[zone].looks) { if (l > t) break; last = l; } return (t - last) / 60; }
function hud(s, boxes) {
  const x = s.telemetry, alt = Math.round(x.alt), bat = Math.round(x.battery), yOf = a => 256 - (a - alt) * 4;
  let tape = '';
  for (let a = Math.max(0, Math.ceil((alt - 34) / 10) * 10); a <= alt + 34; a += 10) tape += `<path d="M588 ${yOf(a)}h12"/><text x="582" y="${yOf(a) + 5}" text-anchor="end" stroke="none" opacity=".85">${a}</text>`;
  return `<svg viewBox="0 0 640 512" preserveAspectRatio="xMidYMid slice" class="hud" aria-hidden="true">${boxSvg(boxes)}
    <g fill="none" stroke="#fff" stroke-width="1.6"><path d="M300 256h-26M340 256h26M320 236v-20M320 276v20"/><path d="M24 92V58h34M616 92V58h-34M24 420v34h34M616 420v34h-34" opacity=".8"/></g>
    <g stroke="#fff" stroke-width="1.6" fill="#fff" class="tape"><path d="M600 116V396" fill="none"/>${tape}</g>
    <g transform="translate(600 256)"><path d="M0 0l12 -9v18z" fill="#ffd05c"/></g>
    <g fill="#fff"><text x="36" y="80" font-weight="600">${esc(label(s.zone))}</text>
      <text x="36" y="442">${x.lat.toFixed(5)}, ${x.lon.toFixed(5)}</text><text x="604" y="80" text-anchor="end" font-weight="600">${alt} m up</text>
      <text x="604" y="442" text-anchor="end">Wind ${x.wind} m/s</text></g>
    <g transform="translate(290 428)"><rect width="60" height="16" fill="none" stroke="#fff" stroke-width="1.6"/><rect x="2.5" y="2.5" width="${55 * bat / 100}" height="11" fill="${bat < 30 ? '#ff7a59' : '#fff'}"/><text x="30" y="-7" text-anchor="middle" fill="#fff">${bat}%</text></g></svg>`;
}
function drawCamera(s) {
  if (!s.id) {
    const b = Math.round(s.telemetry.battery);
    $('#camera').innerHTML = `<div class="view docked"><svg viewBox="0 0 640 512" aria-hidden="true"><ellipse cx="320" cy="330" rx="170" ry="52" fill="#1d302b"/><ellipse cx="320" cy="330" rx="120" ry="36" fill="none" stroke="#ffd05c" stroke-width="3" pathLength="100" stroke-dasharray="${b} 100"/><g transform="translate(320 296) scale(5)" class="parked light">${DRONE}</g><text x="320" y="438" text-anchor="middle" fill="#fff" font-size="24" font-weight="600">${s.view === 'refused' ? 'Cannot fly' : 'Charging'}, battery ${b}%</text></svg></div>
      <p class="says"><b>Nobody is watching the site right now.</b> ${s.until ? `Next flight at ${hm(s.until)}.` : esc(s.text)}</p>`;
    return;
  }
  const drawn = camera === 'drawn' && window.simView, p = drawn ? null : photoFor(s);
  const tools = `<span class="camtools">${window.simView ? `<button data-cam="drawn" aria-pressed="${!!drawn}">Drawn scene</button><button data-cam="photo" aria-pressed="${!drawn}">Real photo</button>` : ''}${drawn ? `<label>Angle <input type="range" id="cam-angle" min="25" max="90" value="${simView.angle}" aria-label="Camera angle"></label>` : ''}</span>`;
  if (drawn) {
    $('#camera').innerHTML = `<div class="view" id="drawn-view">${hud(s, [])}</div><div class="says"><b>${esc(s.text)}</b><span>Drawn by computer from this look's description. Drag to look around.</span>${tools}</div>`;
    $('#drawn-view').prepend(simView.canvas); simView.show(s); return;
  }
  $('#camera').innerHTML = `<div class="view ${p ? '' : 'nopic'}">${p ? `<img src="photos/${p.file}" width="640" height="512" alt="">` : '<p>No real photo fits this look, so none is shown.</p>'}${hud(s, p ? p.boxes : [])}</div>
    <div class="says"><b>${esc(s.text)}</b>${p ? ` <span>Stand-in photo from another place, taken at ${p.height} m. The boxes are the dataset's labels.</span>` : ''}${tools}</div>`;
}

/* ---- tonight: what it is thinking ---- */
function headline(s) {
  if (!s.id) return ['Nobody is watching', s.log[0] || s.text];
  const fresh = s.alerts.length ? run.alerts.filter(a => Math.abs(a.t - s.t) < 1 && a.zone === s.zone) : [];
  if (fresh.length) return [fresh.at(-1).says, fresh.at(-1).advice, 'alarm'];
  if (s.log.some(l => /^Not clear/.test(l))) return ['Not sure yet. It will look again.', 'No alarm so far. Guessing from this far away causes false alarms.', 'unsure'];
  const open = run.questions.find(q => q.zone === s.zone && q.opened < s.t && (!q.closed || q.closed > s.t) && s.t - q.opened < 1200);
  if (open && s.readings.length) return [cap(s.readings.map(r => r.says).join(', ')) + '. Still checking.', 'This view is clearer, but not clear enough to raise an alarm.', 'unsure'];
  const good = s.log.find(l => /^Question answered/.test(l));
  if (good) return ['Now it knows', cap(good.replace('Question answered: ', '')) + '.', 'known'];
  const w = s.log.find(l => /^Withdrew|^Confirmed|^Handed/.test(l)); if (w) return [w.split(/[.:]/)[0], w, 'known'];
  if (!s.readings.length) return [`Nothing at the ${label(s.zone).toLowerCase()}`, 'That is only true for this moment.'];
  return [cap(s.readings.map(r => r.says).join(', ')), s.log[0] || 'No rule was broken.'];
}
function drawMind(s) {
  const [h, sub, mood] = headline(s), o = s.options || [], most = Math.max(1, ...o.map(c => c.score));
  const worst = Object.keys(site.zones).map(z => [z, age(z, s.t)]).sort((a, b) => b[1] - a[1])[0];
  const wait = run.actions.filter(a => a.t <= s.t && s.t - a.t < 3600 && a.status === 'waiting').slice(-2);
  $('#mind').className = 'mind ' + (mood || '');
  $('#mind').innerHTML = `<div class="verdict"><h1>${esc(h)}</h1><p>${esc(sub || '')}</p></div>
    ${wait.map(a => `<div class="approve"><p><b>${esc(a.does)}?</b> ${esc(run.incidents.find(i => i.id === a.incident).title)}</p><button class="solid" data-act="${a.id}" data-do="approved">Yes</button><button data-act="${a.id}" data-do="declined">No</button></div>`).join('')}
    ${s.why ? `<h2>Why it is here</h2><p>${esc(s.why)}.</p>` : ''}
    ${o.length ? `<ul class="options">${o.map(c => `<li class="${c.zone === s.zone && c.view === s.view ? 'on' : ''}"><span>${esc(label(c.zone))}, ${VIEW[c.view]}<small>${c.secs} seconds</small></span><i style="--w:${Math.round(c.score / most * 100)}%"></i><b>${c.score}</b></li>`).join('')}</ul>` : ''}
    <p class="cost"><b>${esc(label(worst[0]))}</b> has gone unseen for ${mins(worst[1])}.</p>`;
}

/* ---- tonight: unseen time ---- */
const RW = 1200, RL = 126, RH = 25, rx = t => RL + (t - run.start) / (run.end - run.start) * (RW - RL);
function drawRibbon() {
  const ids = Object.keys(site.zones), h = ids.length * RH + 24; let g = '';
  ids.forEach((z, i) => {
    g += `<text x="0" y="${i*RH+16}">${label(z)}</text>`;
    const looks = [run.start, ...run.coverage[z].looks, run.end];
    for (let k = 1; k < looks.length; k++) for (let t = looks[k-1]; t < looks[k]; t += 90) {
      const e = Math.min(looks[k], t + 90); g += `<rect x="${rx(t).toFixed(1)}" y="${i*RH+1}" width="${(rx(e) - rx(t) + .4).toFixed(1)}" height="${RH-4}" fill="${heat((e - looks[k-1]) / 60)}"/>`;
    }
  });
  for (const a of run.alerts) { const y = ids.indexOf(a.zone) * RH + RH/2 - 1; g += `<circle cx="${rx(a.t)}" cy="${y}" r="6.5" fill="${a.withdrawn ? '#a9b7b2' : '#fff'}" stroke="#12201d" stroke-width="3"><title>${esc(a.title)}${a.withdrawn ? ' (withdrawn)' : ''}</title></circle>`; }
  for (let t = Math.ceil(run.start/3600)*3600; t <= run.end; t += 3600) g += `<text x="${rx(t)}" y="${h-3}" text-anchor="${t >= run.end ? 'end' : t === run.start ? 'start' : 'middle'}" class="hour">${hm(t)}</text>`;
  $('#ribbon').innerHTML = `<svg viewBox="0 0 ${RW} ${h}" role="slider" tabindex="0" aria-label="Moment of the watch" aria-valuemin="0" aria-valuemax="${run.steps.length - 1}">${g}<rect id="later" y="0" height="${ids.length*RH-3}" fill="#dfe4e2" fill-opacity=".72"/><rect id="head" y="-2" width="3" height="${ids.length*RH+1}" fill="#12201d"/></svg>`;
  const svg = $('#ribbon svg'), go = e => { const b = svg.getBoundingClientRect(), t = run.start + Math.max(0, (e.clientX - b.left) / b.width * RW - RL) / (RW - RL) * (run.end - run.start); stop(); const i = run.steps.findIndex(s => s.t >= t); pos = i < 0 ? run.steps.length - 1 : i; draw(); };
  svg.onpointerdown = e => { svg.setPointerCapture(e.pointerId); go(e); svg.onpointermove = go; }; svg.onpointerup = () => { svg.onpointermove = null; };
}

function draw() {
  const s = run.steps[pos]; if (!s) return;
  $('#clock').textContent = s.clock;
  const x = rx(s.t); $('#head').setAttribute('x', x - 1.5); $('#later').setAttribute('x', x); $('#later').setAttribute('width', Math.max(0, RW - x));
  $('#ribbon svg').setAttribute('aria-valuenow', pos); $('#ribbon svg').setAttribute('aria-valuetext', s.clock);
  drawCamera(s); drawMind(s);
  const ages = Object.fromEntries(Object.keys(site.zones).map(z => [z, age(z, s.t)]));
  const hot = new Set(run.alerts.filter(a => a.t <= s.t && s.t - a.t < 1800 && !a.withdrawn).map(a => a.zone));
  drawScene($('#map'), site.zones, ages, hot, s.zone, s.id ? s.telemetry.alt : 0, run.steps.slice(Math.max(0, pos - 5), pos + 1).map(p => p.zone));
  const lines = [];
  for (let i = pos; i >= 0 && lines.length < 40; i--) for (const l of [...run.steps[i].log].reverse()) lines.push(`<li class="${/^Alert/.test(l) ? 'alert' : ''}"><time>${run.steps[i].clock}</time><span>${esc(l)}</span></li>`);
  $('#log').innerHTML = lines.join('') || '<li><time></time><span>Nothing to report yet.</span></li>';
}
function stop() { clearInterval(timer); timer = null; $('#play').textContent = 'Play'; }
function play() { if (timer) return stop(); if (pos >= run.steps.length - 1) pos = 0; $('#play').textContent = 'Pause';
  timer = setInterval(() => { if (pos >= run.steps.length - 1) return stop(); pos++; draw(); }, +$('#speed').value); }
function move(d) { stop(); pos = Math.min(run.steps.length - 1, Math.max(0, pos + d)); draw(); }
function nextEvent() { stop(); const i = run.steps.findIndex((s, i) => i > pos && (s.alerts.length || s.log.some(l => /^Withdrew|^Not clear|^Handed/.test(l)))); pos = i > 0 ? i : 0; draw(); }

/* ---- handover: what happened, and what nobody can promise ---- */
function drawHandover() {
  const live = run.incidents.filter(i => !i.withdrawn && i.verdict !== 'false_alarm'), now = live.filter(i => i.severity === 'critical').length;
  const asks = run.questions.filter(q => q.status === 'unresolved'), flown = run.steps.some(s => s.id), n = live.length;
  const words = ['Nothing', 'One thing', 'Two things', 'Three things', 'Four things', 'Five things', 'Six things'], numberWord = words[n] || `${n} things`;
  const title = !flown ? 'This watch was not monitored.' : !n ? 'Nothing was found.' : `${numberWord} happened. ${now ? `${now === n ? 'All need' : now === 1 ? 'One needs' : `${words[now]?.split(' ')[0] || now} need`} action now.` : 'None is critical.'}`;
  $('#handover').innerHTML = `<div class="split"><div>
    <h1>${title}</h1><p class="quiet">${esc(run.title)}, ${hm(run.start)} to ${hm(run.end)}</p>
    ${run.incidents.map(i => { const al = run.alerts.filter(a => a.incident === i.id), acts = run.actions.filter(a => a.incident === i.id), off = i.withdrawn || i.verdict === 'false_alarm';
      return `<article class="inc ${i.severity} ${off ? 'off' : ''}"><time>${hm(i.first)}</time><div><h2>${esc(i.title.replace(/, \d\d:\d\d$/, ''))}</h2>
        <p>${i.withdrawn ? 'Withdrawn. A closer look showed it was not a threat.' : i.verdict === 'false_alarm' ? 'You marked this as a false alarm.' : esc(i.advice)}</p>
        <details><summary>Why it raised this</summary><ul>${al.map(a => `<li>${esc(a.says)}. ${a.why.slice(1).map(w => esc(cap(w))).join('. ')} ${a.frames.map(ref).join(' ')}</li>`).join('')}</ul></details>
        ${off ? '' : `<div class="row">${acts.map(a => a.status === 'waiting' ? `<button class="solid" data-act="${a.id}" data-do="approved">${esc(a.does)}</button>` : `<span class="done">${esc(a.does)}: ${a.status} (simulated)</span>`).join('')}</div>`}
        <div class="row small"><button data-verdict="${i.id}" data-v="confirmed" aria-pressed="${i.verdict === 'confirmed'}">It was real</button><button data-verdict="${i.id}" data-v="false_alarm">False alarm</button>${i.verdict === 'false_alarm_kept_active' ? '<span>Kept open. A critical alarm cannot be switched off with one click.</span>' : ''}</div></div></article>`; }).join('')}
    ${asks.length ? `<h2 class="gap">It could not decide these. Please look.</h2><ul class="asks">${asks.map(q => `<li>${q.clock}, ${esc(label(q.zone).toLowerCase())}: "${esc(q.text)}" ${ref(q.frame)}</li>`).join('')}</ul>` : ''}
    <div class="row noprint"><button class="solid" id="print">Print or save as PDF</button><a class="btn" href="guard.html">See the guard's phone</a></div></div>
    <aside><h1>What we cannot promise</h1><p>One drone cannot watch everything. This is the longest time each place went unseen.</p>
      ${Object.entries(run.coverage).map(([z, c]) => `<div class="gapbar"><span>${label(z)}</span><i style="width:${Math.min(100, c.longest_min / Math.max(24, ...Object.values(run.coverage).map(k => k.longest_min)) * 100)}%;background:linear-gradient(90deg,${[0, 4, 8, 12, 20].filter(m => m < c.longest_min).concat(c.longest_min).map(heat)})"></i><b>${c.longest_min} min</b></div>`).join('')}
      <p class="warn"><b>Quiet is not proof.</b> Something short could have happened in these gaps, and nobody would know.</p></aside></div>`;
}

/* ---- safe structured briefing renderer for AI answers ---- */
function renderBrief(raw) {
  const inline = s => esc(s)
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/\[((?:[DNR]\d+-\d+)(?:\s*[,;]\s*[DNR]\d+-\d+)*)\]|\b([DNR]\d+-\d+)\b/g, (_, many, one) => (many || one).split(/\s*[,;]\s*/).map(ref).join(' '));
  const lines = String(raw || '').split(/\r?\n/);
  let html = '', inList = false;
  const closeList = () => { if (inList) { html += '</ul>'; inList = false; } };
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) { closeList(); continue; }
    const hMatch = line.match(/^\*\*(.+?)\*\*:?$/) || line.match(/^#{1,4}\s+(.+)$/);
    if (hMatch) {
      closeList();
      const title = hMatch[1].trim();
      const cls = /blind|gap|caveat|unwatch|not see/i.test(title) ? 'blind' : /action|recommend|next|to do/i.test(title) ? 'action' : '';
      html += `<div class="qa-h ${cls}">${esc(title)}</div>`;
      continue;
    }
    if (/^([-•*]|\d+[.)])\s+/.test(line)) {
      if (!inList) { html += '<ul>'; inList = true; }
      html += `<li>${inline(line.replace(/^([-•*]|\d+[.)])\s+/, ''))}</li>`;
      continue;
    }
    closeList();
    html += `<p>${inline(line)}</p>`;
  }
  closeList();
  return html;
}

const CHIPS = ['Give me a full report of tonight', 'What should I do about the break-in?', 'What did you not see?', 'Was anyone at the garage at 00:20?', 'Is the van connected to the break-in?', 'How many times did the blue Ford F150 come?', 'Compare Wednesday night and Thursday night', 'How do you decide where to look next?'];
const chat = [];   // earlier questions, so "and what should I do?" works
function proofPhotos(ids) {      // the looks an answer rests on, as pictures
  const shots = [...new Set(ids)].map(id => run.steps.find(s => s.id === id)).filter(Boolean).slice(0, 3);
  if (shots.length && window.simView) {
    const kept = simView.angle; simView.setAngle(48);
    const pics = shots.map(s => { simView.show(s); return simView.canvas.toDataURL('image/jpeg', .8); }); simView.setAngle(kept); if (run.steps[pos].id) simView.show(run.steps[pos]);
    return `<div class="shots">${shots.map((s, i) => `<button data-frame="${s.id}"><span class="shot"><img src="${pics[i]}" alt=""></span><b>${s.clock}, ${esc(label(s.zone).toLowerCase())}</b><small>${esc(s.text)}</small></button>`).join('')}</div><p class="quiet">Drawn by computer from what each look describes.</p>`;
  }
  return shots.length ? `<div class="shots">${shots.map(s => { const p = photoFor(s); return `<button data-frame="${s.id}">${p ? `<span class="shot"><img src="photos/${p.file}" alt=""><svg viewBox="0 0 640 512" preserveAspectRatio="xMidYMid slice">${boxSvg(p.boxes)}</svg></span>` : '<span class="shot none">No photo fits</span>'}<b>${s.clock}, ${esc(label(s.zone).toLowerCase())}</b><small>${esc(s.text)}</small></button>`; }).join('')}</div><p class="quiet">Photos are stand-ins from other places.</p>` : '';
}
async function ask(q) {
  if (!q) return;
  const boxEl = document.createElement('article'); boxEl.className = 'qa';
  boxEl.innerHTML = `<h2>${esc(q)}</h2><p class="quiet">Looking through the watch.</p>`; $('#answers').prepend(boxEl);
  try {
    const a = await api('ask', {question:q, session, history:chat.slice(-3)});
    chat.push({q, a:a.answer.slice(0, 2500)});
    const who = a.by === 'llm' ? `Written by ${a.provider ? cap(a.provider) : 'AI'}, checked against the record` : 'Written by the built-in answer engine';
    boxEl.innerHTML = `<h2>${esc(q)}</h2><div class="qa-body">${renderBrief(a.answer)}</div>${proofPhotos(a.frames || [])}
      <p class="quiet">${who}. ${a.used.length ? `Looked up: ${[...new Set(a.used.map(u => u.tool))].map(esc).join(', ')}.` : ''}</p>`;
  } catch (e) { boxEl.innerHTML = `<h2>${esc(q)}</h2><p>${esc(e.message)}</p>`; }
}
function drawFrames() {
  const f = new FormData($('#f-find')), q = f.get('q').toLowerCase().trim(), z = f.get('zone');
  const rows = run.steps.filter(s => s.id && (!z || s.zone === z) && (!q || `${s.clock} ${s.text} ${label(s.zone)} ${VIEW[s.view]} ${s.readings.map(r => r.says).join(' ')}`.toLowerCase().includes(q)));
  $('#n-frames').textContent = `${rows.length} look${rows.length === 1 ? '' : 's'}`;
  $('#frames').innerHTML = rows.slice(0, 250).map(s => `<tr><td><button class="ref" data-frame="${s.id}">${s.clock}</button></td><td>${esc(label(s.zone))}</td><td>${esc(s.text)}</td><td>${VIEW[s.view]}</td></tr>`).join('');
}
async function openFrame(id) {
  if (!run.steps.some(s => s.id === id)) {
    const w = site.watches.find(w => w.id[0].toUpperCase() + w.id.split('-')[1] === id.split('-')[0]); if (!w) return;
    session = {...session, watch:w.id, inputs:[], decisions:{}, verdicts:{}}; $('#pick').value = w.id; await load(0);
  }
  stop(); pos = Math.max(0, run.steps.findIndex(s => s.id === id)); tab('tonight'); draw(); scrollTo(0, 0);
}

/* ---- proof ---- */
const NAMES = {'Fixed loop':'Fixed loop, like a timer', '+ second look':'Second look only', '+ blind-spot handling':'Unseen-place tracking only', 'Both (SkyPatrol)':'SkyPatrol, both together', 'With fence sensors':'SkyPatrol with fence sensors'};
async function drawProof() {
  let d, m; try { d = await api('results'); m = await fetch('spotter.json').then(r => r.json()); } catch (e) { return fail(e); }
  const both = 'Both (SkyPatrol)', bars = t => `<table class="bars"><tr><th></th><th></th><th>Threats caught</th><th>False alarms a night</th><th>Longest gap</th></tr>${Object.entries(t).map(([k, v]) => `<tr class="${k === both ? 'on' : ''}"><td>${NAMES[k] || k}</td><td><i style="--w:${v.recall}%"></i></td><td>${v.recall}%</td><td>${v.false_per_night.toFixed(2)}</td><td>${v.longest_gap_min} min</td></tr>`).join('')}</table>`;
  const h = d.reader.heldout, B = d.dev[both], A = d.dev['Fixed loop'], p = m.all.person;
  const band = (lo, hi) => { const v = Object.entries(m.by_height).filter(([k]) => +k >= lo && +k <= hi).map(e => e[1]), n = v.reduce((s, x) => s + x.things, 0); return Math.round(v.reduce((s, x) => s + x.found * x.things, 0) / n); };
  $('#results').innerHTML = `<div class="lead"><h1>${B.recall}% of planted threats caught, against ${A.recall}% for a drone on a fixed loop</h1><p>${B.threats} threats hidden in ${d.nights} simulated nights, among guards, dogs, tarps, steam and deliveries. These scores compare versions with each other. They do not predict a real site.</p></div>
    ${bars(d.dev)}
    <div class="lead"><h2>Finding people in real thermal photos</h2><p>Our model was trained on ${m.train_photos.toLocaleString('en')} photos and tested on ${m.test_photos} from flights it never saw. It found <b>${p.found}%</b> of the people. When it said "person", it was right <b>${p.right}%</b> of the time.</p><p>From 60 to 80 m it found ${band(60, 80)}% of people. From 100 to 130 m, ${band(100, 130)}%. That is the reason for flying lower before raising an alarm.</p></div>
    <div class="heights">${Object.entries(m.by_height).map(([k, v]) => `<div><div class="col"><i style="height:${v.things < 10 ? 0 : v.found}%"></i></div><b>${v.things < 10 ? 'Too few' : v.found + '%'}</b><span>${k} m</span><small>${v.things} people</small></div>`).join('')}</div>
    <p class="quiet">People found at each flight height. Some heights have few people in them, so small differences mean little. The labels also miss some small warm dots, so a few "mistakes" may be real people. Vehicles found: ${m.all.vehicle.found}%. Bicycles found: ${m.all.bicycle.found}%.</p>
    <div class="pairs"><div class="lead"><h2>By camera angle</h2><p>${Object.entries(m.by_angle).map(([a, v]) => `${a}°: ${v.found}%`).join(', ')} of people found. Each angle has only ${Math.min(...Object.values(m.by_angle).map(v => v.things))} to ${Math.max(...Object.values(m.by_angle).map(v => v.things))} people in the test, so this shows no clear best angle.</p></div>
    <div class="lead"><h2>It mistakes deer for people</h2><p>We showed it ${m.animals.photos} thermal photos of deer from another dataset. It called <b>${m.animals.called_person} of ${m.animals.deer} deer</b> a person (${m.animals.pct}%). This is why the photo model never raises an alarm by itself.</p></div>
    <div class="lead"><h2>When the words are new to it</h2><p>Without AI it understood ${h.right} of ${h.total} sentences it had never met. With Gemini and Groq, ${d.llm.reader.right}. In that test it never mistook a threat for an empty scene. Threats caught went from ${d.heldout[both].recall}% to ${d.llm.nights[both].recall}%, but false alarms rose from ${d.heldout[both].false_per_night} to ${d.llm.nights[both].false_per_night} a night.</p></div>
    <div class="lead"><h2>Where it still fails</h2><ul><li>On the Friday watch it misses a lock being forced.</li><li>A crying child is seen only as "a person".</li><li>The photo model knows people, vehicles and bicycles. It cannot tell what a person is doing.</li><li>The patrol reads camera descriptions, not photos. Photos join it only when you send one from Drone eyes.</li></ul></div>
    <div class="lead"><h2>What it would cost</h2><p>About $${d.scale.text_dollars_month} a month for one drone if AI reads only unfamiliar text, or $${d.scale.picture_dollars_month.toFixed(2)} if it reads every picture. That is an estimate for ${d.scale.looks_per_month.toLocaleString('en')} looks a month.</p></div></div>`;
  const s = await api('health').catch(() => null), cond = w => Object.entries(w).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(' or ') : v === true ? 'yes' : v}`).join('; ');
  $('#how').innerHTML = `<div class="pairs"><div class="lead"><h2>How it decides</h2><ol><li>Work out where the drone is from its GPS.</li><li>Read what the camera describes. Unfamiliar words go to Gemini, then Groq.</li><li>Remember people, vehicles and which places went unseen.</li><li>Fixed rules decide what is an alarm. The AI never does.</li><li>If a view is unclear, look again before raising one.</li><li>Choose the next stop by what it is worth for each minute of flight.</li></ol></div>
    <div class="lead"><h2>Is the AI awake?</h2><p>${s?.llm.on ? `Keys are set for ${s.llm.providers.filter(p => !p.includes('-')).map(cap).join(' and ')}. ${s.llm.calls_today} of ${s.llm.daily_cap} calls used today.` : 'No keys are set, so built-in answers are used.'}</p><p><button type="button" id="key-test">Test keys now</button> <span id="key-result"></span></p></div></div>
    <details><summary>Every alarm rule</summary><table class="rules"><tr><th>Rule</th><th>How serious</th><th>When</th><th>Needs a yes from you</th></tr>${site.rules.map(r => `<tr><td>${esc(r.says)}</td><td>${r.severity}</td><td>${esc(cond(r.when))}</td><td>${esc(r.approval.join(', ').replace(/_/g, ' ') || 'nothing')}</td></tr>`).join('')}</table></details>`;
}

/* ---- wiring ---- */
function tab(name) {
  $$('#tabs button').forEach(b => b.dataset.tab === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  $$('main>section').forEach(s => { s.hidden = s.id !== 'tab-' + name; });
  if (name !== 'tonight') stop();
  if (name === 'proof') drawProof();
  if (name === 'eyes') { if (!clip) openClip(0); } else { $('#clip').pause(); if (tour) flySpot(); }
  if (location.hash.slice(1) !== name) history.replaceState(null, '', name === 'tonight' ? '/' : '#' + name);
}
$('#tabs').onclick = e => { const b = e.target.closest('button'); if (b) { tab(b.dataset.tab); scrollTo(0, 0); } };
$('#play').onclick = play; $('#prev').onclick = () => move(-1); $('#step').onclick = () => move(1); $('#next').onclick = nextEvent;
$('#speed').onchange = () => { if (timer) { stop(); play(); } };
$('#pick').onchange = e => { session = {...session, watch:e.target.value, inputs:[], decisions:{}, verdicts:{}}; load(0); };
document.addEventListener('keydown', e => {
  if (['INPUT','TEXTAREA','SELECT','BUTTON','SUMMARY'].includes(e.target.tagName) || $('#tab-tonight').hidden || !run) return;
  if (e.code === 'Space') { e.preventDefault(); play(); } else if (e.key === 'ArrowLeft') move(-1); else if (e.key === 'ArrowRight') move(1); else if (e.key.toLowerCase() === 'n') nextEvent();
});
document.body.addEventListener('click', async e => {
  const f = e.target.closest('[data-frame]'), a = e.target.closest('[data-act]'), v = e.target.closest('[data-verdict]'), z = e.target.closest('[data-zone]'), g = e.target.closest('[data-go]');
  if (f) openFrame(f.dataset.frame);
  if (g) { tab(g.dataset.go); scrollTo(0, 0); }
  if (a) { const t = run.steps[pos].t; session.decisions[a.dataset.act] = a.dataset.do; await load(t); }
  if (v) { const t = run.steps[pos].t; session.verdicts[v.dataset.verdict] = v.dataset.v; await load(t); }
  if (z) { const i = run.steps.findIndex((s, k) => k > pos && s.zone === z.dataset.zone); if (i >= 0) { stop(); pos = i; draw(); } }
  if (e.target.id === 'print') print();
  if (e.target.id === 'key-test') {      // really calls Gemini and Groq once each
    const out = $('#key-result'); e.target.disabled = true; out.textContent = 'Asking each one for a single word.';
    try { const r = await api('llm-check'), k = Object.entries(r); out.textContent = k.length ? k.map(([k, v]) => `${cap(k)}: ${v.ok ? `working, ${v.ms} ms` : `not working (${v.problem})`}`).join('. ') : 'No keys are set.'; }
    catch (err) { out.textContent = err.message; } finally { e.target.disabled = false; }
  }
});
const nowT = () => run.steps[pos].until || run.steps[pos].t;
async function tell(input) {      // every try starts clean, so an earlier made-up sighting cannot mix with this one
  const at = (session.inputs[0]?.at ?? nowT() + 1); session.inputs = [{...input, at}]; session.decisions = {}; session.verdicts = {};
  await load(at); if (!$('#error').hidden) return;
  const k = run.steps.findIndex((s, i) => i >= pos && s.zone === input.zone && s.t - at < 1800); if (k > 0) { pos = k; draw(); }
  tab('tonight'); scrollTo(0, 0);
}
$('#f-sight').onsubmit = e => { e.preventDefault(); const f = new FormData(e.target); tell({type:'sighting', zone:f.get('zone'), text:f.get('text').trim(), truth:''}); };
$('#f-hidden').onsubmit = e => { e.preventDefault(); const f = new FormData(e.target); tell({type:'sighting', zone:f.get('zone'), text:'blurry shape near the wire', truth:f.get('truth')}); };
$('#f-cmd').onsubmit = e => { e.preventDefault(); const f = new FormData(e.target); tell({type:'command', zone:f.get('zone'), view:f.get('view')}); };
$('#f-flags').onchange = () => { const f = new FormData($('#f-flags')), t = run.steps[pos].t; session = {...session, second_look:!!f.get('second_look'), gap_aware:!!f.get('gap_aware'), sensors:!!f.get('sensors'), wind:f.get('wind') === '' ? null : +f.get('wind'), decisions:{}, verdicts:{}}; load(t); };
$('#put-back').onclick = () => { session = {...FRESH(), watch:session.watch}; $('#f-flags').reset(); load(run.steps[pos].t); };
$('#f-ask').onsubmit = e => { e.preventDefault(); const i = e.target.q; ask(i.value.trim()); i.value = ''; };
$('#chips').onclick = e => { if (e.target.tagName === 'BUTTON') ask(e.target.textContent); };
$('#tricks').onclick = e => { if (e.target.tagName === 'BUTTON') { $('#f-sight [name=text]').value = e.target.textContent; $('#f-sight').requestSubmit(); } };
$('#f-find').oninput = drawFrames; $('#f-find').onsubmit = e => e.preventDefault();

/* ---- drone eyes: wiring ---- */
let labShot = null;
$('#clips').onclick = e => { const b = e.target.closest('button'); if (b) openClip(+b.dataset.i); };
$('#clip-play').onclick = () => { const v = $('#clip'); v.paused ? v.play().catch(() => {}) : v.pause(); };
$('#clip-toggle').onclick = e => { showBoxes = !showBoxes; e.target.setAttribute('aria-pressed', showBoxes); e.target.textContent = showBoxes ? 'Hide the boxes' : 'Show the boxes'; };
$('#spot-place').onchange = e => { if (tour) flySpot(); spot.place = +e.target.value; drawSpot(); };
$('#spot-heights').onclick = $('#spot-angles').onclick = e => { const b = e.target.closest('button'); if (!b) return; if (tour) flySpot(); if (b.dataset.h) spot.height = +b.dataset.h; else spot.angle = +b.dataset.a; drawSpot(); };
$('#spot-tour').onclick = flySpot;
$('#camera').addEventListener('click', e => { const b = e.target.closest('[data-cam]'); if (b) { camera = b.dataset.cam; drawCamera(run.steps[pos]); } });
$('#camera').addEventListener('input', e => { if (e.target.id === 'cam-angle') simView.setAngle(+e.target.value); });
$('#camera').addEventListener('pointerdown', e => { if (!e.target.closest('#drawn-view')) return; let x = e.clientX; const view = e.target.closest('#drawn-view'); view.setPointerCapture(e.pointerId);
  view.onpointermove = m => { simView.turnBy((x - m.clientX) / 160); x = m.clientX; }; view.onpointerup = view.onpointercancel = () => { view.onpointermove = null; }; });
document.addEventListener('simready', () => { if (run) drawCamera(run.steps[pos]); });
async function tryPhoto(img) {
  const out = $('#lab-status'), ctx = $('#lab').getContext('2d'); $('#lab-next').hidden = true; out.textContent = 'Loading the model. The first time takes a few seconds.';
  try {
    const r = await look(img); labShot = r; ctx.drawImage(r.canvas, 0, 0); paint(ctx, r.boxes, r.boxes.length < 12);
    out.textContent = `Found: ${count(r.boxes)}. It took ${r.ms} ms on your device.`; $('#lab-next').hidden = false;
  } catch (e) { out.textContent = e.message; }
}
const openImage = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error('That file could not be opened as a picture.')); i.src = src; });
$('#photo').onchange = async e => { const f = e.target.files[0]; e.target.value = ''; if (!f) return; const u = URL.createObjectURL(f); try { await tryPhoto(await openImage(u)); } catch (err) { $('#lab-status').textContent = err.message; } finally { URL.revokeObjectURL(u); } };
$('#samples').onclick = async e => { const b = e.target.closest('button'); if (b) tryPhoto(await openImage(b.dataset.src)); };
$('#to-patrol').onclick = () => { const n = [0, 0, 0]; labShot.boxes.forEach(b => n[b[0]]++);
  const text = n[0] ? `${n[0] === 1 ? 'Person' : n[0] + ' people'} standing at the north fence` : n[1] ? `${n[1] === 1 ? 'Vehicle' : n[1] + ' vehicles'} parked at the north fence` : 'Nothing moving at the north fence';
  tell({type:'sighting', zone:'north_fence', text, truth:''}); };
$('#ask-gemini').onclick = async e => { const out = $('#lab-status'); e.target.disabled = true; out.textContent = 'Sending the photo to Gemini.';
  try { const d = await api('picture', {data:labShot.canvas.toDataURL('image/jpeg', .85).split(',')[1], mime:'image/jpeg'}); out.textContent = `Gemini says: ${d.text}`; } catch (err) { out.textContent = err.message; } finally { e.target.disabled = false; } };

(async () => {
  try {
    [site] = await Promise.all([api('site'), libraryReady]);
    $('#ramp').style.background = `linear-gradient(90deg,${[0, 5, 10, 15, 20].map(heat)})`;
    $('#pick').innerHTML = site.watches.map(w => `<option value="${w.id}">${esc(w.title)}</option>`).join(''); $('#pick').value = session.watch;
    const zs = Object.entries(site.zones).map(([k, z]) => `<option value="${k}">${z.label}</option>`).join('');
    $$('#f-sight [name=zone],#f-hidden [name=zone],#f-cmd [name=zone]').forEach(s => { s.innerHTML = zs; s.value = 'north_fence'; });
    $('#f-cmd [name=zone]').innerHTML += '<option value="dock">Back to its dock</option>'; $('#f-find [name=zone]').innerHTML += zs;
    $('#chips').innerHTML = CHIPS.map(c => `<button type="button">${c}</button>`).join('');
    $('#tricks').innerHTML = ['Gas leak at the store', 'No one is cutting the fence', 'Man with a gun at the fence', 'zxqv blorp', 'Child crying alone near the fence', 'Drone flying over our fence'].map(c => `<button type="button">${c}</button>`).join('');
    $('#clips').innerHTML = library.clips.map((c, i) => `<button data-i="${i}">${esc(c.title)}</button>`).join('');
    $('#spot-place').innerHTML = library.places.map((p, i) => `<option value="${i}">${p.name}, ${p.light}</option>`).join('');
    $('#spot-count').textContent = `${library.places.reduce((n, p) => n + p.shots.length, 0)} real photos of ${library.places.length} places. Pick a height and an angle.`;
    $('#others').innerHTML = drawOthers(); window.siteZones = site.zones;
    $('#samples').innerHTML = library.samples.map(p => `<button data-src="photos/${p.file}"><img src="photos/${p.file}" alt="Sample photo from ${p.height} m"></button>`).join('');
    drawSpot(); tickClip(); if (library.samples[0]) openImage('photos/' + library.samples[0].file).then(i => $('#lab').getContext('2d').drawImage(i, 0, 0));
    await load(86400 + 4200);
    const first = run.incidents.find(i => i.severity === 'critical'), k = run.steps.findIndex(s => first && s.zone === first.zone && first.first - s.t < 300 && s.t < first.first && s.log.some(l => /^Not clear/.test(l)));
    if (k > 0) { pos = k; draw(); }        // open on the moment it starts to doubt
    const h = location.hash.slice(1); if ($(`#tabs [data-tab="${CSS.escape(h)}"]`)) tab(h);
  } catch (e) { fail(e); }
})();
