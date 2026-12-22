/* Cubicle Wars: the live floor plan.
 * One engine, three ways to drive it:
 *   live     EventSource('/stream') from the server
 *   replay   ?ep=<url> plays a recorded episode in real time
 *   render   window.__cw.load(episode) + advance(dt), used by the Reel recorder (frame by frame)
 */
(() => {
'use strict';
const Q = new URLSearchParams(location.search);
const REEL = Q.get('mode') === 'reel';
const RENDER = Q.get('render') === '1';
const EP_URL = Q.get('ep') || '';
const WATCH = Q.get('watch') || '';
if (REEL) document.body.classList.add('reel');

const W = 1000, H = 760;
const C = { bg: '#0b1226', floor: '#101a38', floorNight: '#0a1128', line: '#25305a', text: '#dfe6ff', dim: '#7b88b8',
  green: '#3ddc97', amber: '#ffb020', red: '#ff4d6d', blue: '#4da3ff', teal: '#2ee6d6', purple: '#b388ff', yellow: '#ffe066' };
const ROLE = { eng: '#4da3ff', finance: '#3ddc97', sales: '#ffb020', hr: '#ff8fd1', ops: '#ffe066' };
const BOT = { Gatekeeper: C.blue, Sentinel: C.teal, Coordinator: C.purple };
const KNOWN = { 'cdn.updates.example': { x: 790, y: 52 }, 'cloudsync.example': { x: 640, y: 84 }, 'mail-relay.example': { x: 890, y: 88 } };
const SERVERS = ['fs-01', 'web-01', 'mail-01', 'dc-01', 'backup-01'];
const LABEL = { spray: 'PASSWORD SPRAY', dist_spray: 'SPRAY, MANY IPs', cred_success: 'STOLEN PASSWORD?', failed_burst: 'BRUTE FORCE?',
  off_hours: 'ODD HOURS', geo_anomaly: 'NEW COUNTRY', new_host: 'NEW HOST', new_src: 'NEW SOURCE', new_dest: 'NEW DESTINATION',
  exfil_volume: 'BIG UPLOAD', staging: 'DATA PULL', beacon: 'BEACON' };
const FONT = 'ui-monospace, "SF Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace';
const K = REEL ? 1.7 : 1;                         // text scale inside the canvas (reels are read on a phone)

const $ = (id) => document.getElementById(id);
const cv = $('floor'), ctx = cv.getContext('2d');

const S = {
  ep: null, users: [], uby: {}, wsToUser: {}, pos: {}, bots: {}, atk: { x: 62, y: 64 }, ext: {},
  view: 'flat', fpos: {}, fbots: {}, ipos: {}, ibots: {},
  locked: new Set(), isolated: new Set(), blocked: new Set(), comp: { user: new Set(), host: new Set(), ext: new Set() },
  active: {}, tickAt: {}, clock: 0, exfil: 0, goal: 600, mps: 90, time: 0,
  parts: [], rings: [], bubbles: [], ticker: [], botFlash: {}, atkFlash: 0, wallFlash: 0,
  xray: Q.get('xray') !== '0', ended: false, scale: 1, dpr: 1, bubbleAt: {}
};

/* ---------- small helpers ---------- */
function hash(s) { let h = 2166136261 >>> 0; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; } return h; }
const rnd = (s, k) => (hash(s + k) % 10000) / 10000;
const clockText = (m) => { m = Math.max(0, Math.floor(m)) % 1440; return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); };
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const trunc = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s);

/* ---------- layout ---------- */
function layout(users) {
  S.users = users; S.uby = {}; S.wsToUser = {}; S.fpos = {}; S.ext = {};
  const sorted = [...users].sort((a, b) => a.ws.localeCompare(b.ws));
  const cols = 6, rows = Math.max(1, Math.ceil(sorted.length / cols));
  const x0 = 20, x1 = 980, y0 = 172, y1 = 548, cw = (x1 - x0) / cols, ch = (y1 - y0) / rows;
  sorted.forEach((u, i) => {
    S.uby[u.name] = u; S.wsToUser[u.ws] = u;
    S.fpos[u.ws] = { x: x0 + cw * ((i % cols) + .5), y: y0 + ch * (Math.floor(i / cols) + .5), w: Math.min(126, cw - 22), h: Math.min(54, ch - 14) };
  });
  S.fpos['vpn-gw'] = { x: 500, y: 148, w: 96, h: 24 };
  SERVERS.forEach((h, i) => { S.fpos[h] = { x: 120 + i * 190, y: 672, w: 70, h: 92 }; });
  S.fbots = { Gatekeeper: { x: 395, y: 150 }, Sentinel: { x: 605, y: 150 }, Coordinator: { x: 500, y: 584 } };
  if (ISO) { const r = ISO.layout(users); S.ipos = r.pos; S.ibots = r.bots; }
  applyView();
}
const isExt = (n) => !S.pos[n];
function extPos(n) {
  let e = S.ext[n];
  if (!e) {
    let p;
    if (n.startsWith('203.0.113.')) p = { x: 120 + rnd(n, 'x') * 215, y: 22 + rnd(n, 'y') * 88 };
    else if (n.startsWith('198.51.100.') || n.includes('personal-cloud')) p = { x: 740 + rnd(n, 'x') * 230, y: 22 + rnd(n, 'y') * 62 };
    else if (KNOWN[n]) p = KNOWN[n];
    else p = { x: 380 + rnd(n, 'x') * 330, y: 26 + rnd(n, 'y') * 84 };
    e = S.ext[n] = { x: p.x, y: p.y, seen: S.time };
  }
  return e;
}
const nodePos = (n) => S.pos[n] || extPos(n);
const userPos = (name) => { const u = S.uby[name]; return u ? S.pos[u.ws] : null; };
function route(a, b) {
  const A = nodePos(a), B = nodePos(b), gw = S.pos['vpn-gw'];
  if (!A || !B) return null;
  const ae = isExt(a), be = isExt(b);
  if ((ae && !be && b !== 'vpn-gw') || (!ae && be && a !== 'vpn-gw')) return [A, gw, B];
  return [A, B];
}

/* ---------- particles, rings, bubbles ---------- */
function spawn(pts, col, size, speed, shape, bad) {
  if (!pts) return;
  if (S.parts.length > 240 && !bad) return;
  let len = 0; for (let i = 1; i < pts.length; i++) len += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
  if (len < 1) return;
  S.parts.push({ pts, len, d: 0, spd: speed * (0.85 + Math.random() * 0.3), col, size, shape, bad });
}
function ring(x, y, col, max) { S.rings.push({ x, y, r: 4, max: max || 34, col, a: 1 }); }
function bubble(x, y, text, col) { S.bubbles.push({ x, y, text, col, ttl: 3.2 }); }
function pathAt(p) {
  let d = p.d;
  for (let i = 1; i < p.pts.length; i++) {
    const a = p.pts[i - 1], b = p.pts[i], l = Math.hypot(b.x - a.x, b.y - a.y);
    if (d <= l) { const f = l ? d / l : 0; return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f }; }
    d -= l;
  }
  const e = p.pts[p.pts.length - 1]; return { x: e.x, y: e.y };
}

/* ---------- ticker + HUD ---------- */
function addTicker(tag, who, text, t) {
  S.ticker.push({ tag, who, text, t });
  while (S.ticker.length > (REEL ? 4 : 8)) S.ticker.shift();
  renderTicker(true);
}
function renderTicker(fresh) {
  const box = $('ticker'); box.textContent = '';
  const list = S.ticker.slice(-(REEL ? 4 : 8));
  list.forEach((l, i) => {
    const d = document.createElement('div'); d.className = 'line ' + l.tag + (fresh && i === list.length - 1 ? ' fresh' : '');
    const at = document.createElement('span'); at.className = 'at'; at.textContent = clockText(l.t);
    const who = document.createElement('span'); who.className = 'who'; who.textContent = l.who;
    d.append(at, who, document.createTextNode(trunc(l.text, REEL ? 96 : 150)));
    box.appendChild(d);
  });
}
function hudExfil() {
  const pct = S.goal ? Math.min(100, (100 * S.exfil) / S.goal) : 0;
  $('barFill').style.width = pct + '%';
  $('barFill').style.backgroundSize = (pct > 0 ? 10000 / pct : 300) + '% 100%';
  $('stolen').textContent = S.exfil + ' / ' + S.goal + ' MB';
}
function setBanner(ep) {
  $('redName').textContent = ep.red.name; $('blueName').textContent = ep.blue.name;
  $('blurb').textContent = ep.red.blurb;
  document.title = 'Cubicle Wars: ' + ep.red.name + ' vs ' + ep.blue.name;
}

/* ---------- message handling ---------- */
function applyStart(m) {
  S.ep = m; S.ended = false; layout(m.users);
  S.goal = m.goal; S.exfil = m.snap.exfil; S.clock = m.snap.t; S.mps = m.snap.mps;
  S.locked = new Set(m.snap.locked); S.isolated = new Set(m.snap.isolated); S.blocked = new Set(m.snap.blocked);
  S.comp = { user: new Set(m.snap.comp.user), host: new Set(m.snap.comp.host), ext: new Set(m.snap.comp.ext) };
  S.parts = []; S.rings = []; S.bubbles = []; S.active = {}; S.tickAt = {};
  S.ticker = []; (m.snap.ticker || []).forEach((l) => S.ticker.push(l)); renderTicker();
  $('endcard').classList.add('hidden'); $('ffchip').classList.add('hidden');
  setBanner(m); hudExfil(); $('clock').textContent = clockText(S.clock);
}
function handleEvent(ev) {
  const k = ev[0];
  if (k === 'a') {
    const [, user, src, dst, st, , bad] = ev;
    const col = bad && S.xray ? C.red : st === 1 ? C.green : st === 2 ? C.red : C.amber;
    spawn(route(src, dst), col, bad ? 5 : 4, bad ? 330 : 260, 'ring', bad);
    if (st === 1) S.active[user] = S.clock;
    if (isExt(src)) extPos(src).seen = S.time;
    if (bad) S.atkFlash = 0.6;
  } else if (k === 'f') {
    const [, src, dst, nb, bad] = ev;
    const big = nb >= 20e6;
    spawn(route(src, dst), bad && S.xray ? C.red : big ? C.yellow : '#6f86c9', big ? 5.5 : 3, big ? 220 : 280, 'dot', bad);
    if (isExt(dst)) extPos(dst).seen = S.time; if (isExt(src)) extPos(src).seen = S.time;
    if (bad) S.atkFlash = 0.6;
  } else if (k === 'al') {
    const [, src, kind, sev, detail, ents] = ev;
    const bot = S.bots[src];
    if (bot && sev >= 0.3) { spawn([bot, S.bots.Coordinator], BOT[src], 4.5, 330, 'env'); S.botFlash[src] = 0.7; }
    for (const [ek, ev2] of ents) {
      const p = ek === 'user' ? userPos(ev2) : ek === 'host' ? S.pos[ev2] : isExt(ev2) ? extPos(ev2) : null;
      if (p) ring(p.x, p.y, sev >= 0.5 ? C.amber : '#8a96c8', sev >= 0.5 ? 42 : 26);
    }
    if (bot && sev >= 0.45 && (S.time - (S.bubbleAt[src] || -9)) > 1.6) {
      S.bubbleAt[src] = S.time; bubble(bot.x, bot.y - 30, LABEL[kind] || kind.toUpperCase(), BOT[src]);
    }
    if (sev >= 0.5 && S.clock - (S.tickAt[src + kind] ?? -999) >= 25) { S.tickAt[src + kind] = S.clock; addTicker('alert', src, detail, S.clock); }
  } else if (k === 'ac') {
    const [, kind, target] = ev;
    const p = kind === 'lock_account' ? userPos(target) : kind === 'isolate_host' ? S.pos[target] : S.pos['vpn-gw'];
    if (p) { spawn([S.bots.Coordinator, p], C.purple, 6, 420, 'dart'); ring(p.x, p.y, C.purple, 56); }
    if (kind === 'block_ip') S.wallFlash = 0.8;
  } else if (k === 'lk') S.locked.add(ev[1]);
  else if (k === 'ul') S.locked.delete(ev[1]);
  else if (k === 'is') S.isolated.add(ev[1]);
  else if (k === 'ui') S.isolated.delete(ev[1]);
  else if (k === 'bk') S.blocked.add(ev[1]);
  else if (k === 'x') S.comp[ev[1]].add(ev[2]);
  else if (k === 'r') addTicker('red', 'ATTACKER', ev[1], S.clock);
  else if (k === 'c') addTicker('blue', 'Coordinator', ev[1], S.clock);
  else if (k === 's') { S.exfil = ev[1]; hudExfil(); }
  else if (k === 'ff') { $('ffchip').textContent = 'PLAYING OUT THE REST OF THE DAY'; $('ffchip').classList.remove('hidden'); }
  if (ISO && S.view === 'iso') ISO.onEvent(ev);
}
function applyFrame(m) {
  S.clock = m.t; S.mps = m.mps;
  $('clock').textContent = clockText(S.clock);
  const fast = m.mps >= 40;
  if (!m.skipped) { $('ffchip').textContent = 'TIME-LAPSE'; $('ffchip').classList.toggle('hidden', !fast); }
  for (const ev of m.ev) handleEvent(ev);
}
function fmtMin(m) { return m == null ? 'never' : m < 120 ? m + ' min' : (m / 60).toFixed(1) + ' h'; }
function applyEnd(m) {
  S.ended = true; $('ffchip').classList.add('hidden');
  const card = $('endcard'); card.textContent = '';
  const head = document.createElement('div');
  head.className = 'head ' + (m.head === 'RED WINS' ? 'red' : m.head === 'BLUE WINS' ? 'blue' : 'mid'); head.textContent = m.head;
  const tail = document.createElement('div'); tail.className = 'tail'; tail.textContent = m.tail;
  const stats = document.createElement('div'); stats.className = 'stats';
  const stat = (v, l) => { const d = document.createElement('div'); d.className = 'stat'; const b = document.createElement('b'); b.textContent = v; const s = document.createElement('span'); s.textContent = l; d.append(b, s); return d; };
  const opt = stat(fmtMin(m.mttc), 'ATTACKER STOPPED'); opt.classList.add('opt');
  stats.append(stat(Math.round(m.stolen) + ' MB', 'STOLEN'), stat(fmtMin(m.mttd), 'FIRST ALERT'), opt, stat(Math.round(m.score), 'BLUE SCORE'));
  card.append(head, tail, stats);
  if (m.moments && m.moments.length) {
    const ul = document.createElement('ul');
    for (const [t, txt] of m.moments) { const li = document.createElement('li'); const b = document.createElement('b'); b.textContent = t; li.append(b, document.createTextNode(trunc(txt, 80))); ul.appendChild(li); }
    card.appendChild(ul);
  }
  card.classList.remove('hidden');
}
function handle(m) {
  if ((m.k === 'f' || m.k === 'end') && !S.ep) return;      // joined mid-stream: wait for the first 'start'
  if (m.k === 'start') applyStart(m);
  else if (m.k === 'f') applyFrame(m);
  else if (m.k === 'end') applyEnd(m);
  else if (m.k === 'hud') applyHud(m);
}

/* ---------- drawing ---------- */
function txt(s, x, y, size, col, align, bold) {
  ctx.font = (bold ? '700 ' : '') + size + 'px ' + FONT; ctx.fillStyle = col; ctx.textAlign = align || 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(s, x, y);
}
function rrect(x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
const isNight = () => S.clock < 360 || S.clock > 1230;
function present(u) {
  const j = (hash(u.name) % 21) - 10;
  if (S.clock >= u.start + j - 10 && S.clock <= u.end + j) return true;
  return S.active[u.name] != null && S.clock - S.active[u.name] < 45 && S.clock >= S.active[u.name];
}
function drawDesk(u) {
  const p = S.pos[u.ws], x = p.x - p.w / 2, y = p.y - p.h / 2, here = present(u), night = isNight();
  const lock = S.locked.has(u.name), iso = S.isolated.has(u.ws);
  const hot = S.xray && (S.comp.user.has(u.name) || S.comp.host.has(u.ws));
  if (here && night) { const g = ctx.createRadialGradient(p.x, p.y, 4, p.x, p.y, 58); g.addColorStop(0, 'rgba(255,224,102,.35)'); g.addColorStop(1, 'rgba(255,224,102,0)'); ctx.fillStyle = g; ctx.fillRect(p.x - 60, p.y - 60, 120, 120); }
  if (hot) { const a = 0.25 + 0.2 * Math.sin(S.time * 6); const g = ctx.createRadialGradient(p.x, p.y, 6, p.x, p.y, 62); g.addColorStop(0, 'rgba(255,77,109,' + (a + .2) + ')'); g.addColorStop(1, 'rgba(255,77,109,0)'); ctx.fillStyle = g; ctx.fillRect(p.x - 66, p.y - 66, 132, 132); }
  ctx.fillStyle = lock ? '#2a1424' : '#18224a'; ctx.strokeStyle = hot ? C.red : '#2c3a70'; ctx.lineWidth = hot ? 2.5 : 1.2;
  rrect(x, y, p.w, p.h, 6); ctx.fill(); ctx.stroke();
  ctx.fillStyle = here ? '#7fc4ff' : '#27335f'; ctx.fillRect(p.x + 10, y + 7, 26, 15);      // monitor
  ctx.fillStyle = '#0d1430'; ctx.fillRect(p.x + 12, y + 9, 22, 11);
  if (here) { ctx.fillStyle = 'rgba(127,196,255,.55)'; ctx.fillRect(p.x + 12, y + 9, 22, 11); }
  if (here) {                                                                                  // person
    ctx.fillStyle = ROLE[u.role] || '#aab'; ctx.beginPath(); ctx.arc(p.x - 22, y + p.h * .42, 7, 0, 7); ctx.fill();
    ctx.beginPath(); ctx.arc(p.x - 22, y + p.h * .42 + 16, 11, Math.PI, 0); ctx.fill();
  }
  if (u.remote) txt('VPN', x + 18, y + 9, 8 * K, '#6d7fb8', 'center', true);
  if (lock) { ctx.fillStyle = C.red; ctx.fillRect(x + p.w - 20, y + 8, 12, 9); ctx.strokeStyle = C.red; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x + p.w - 14, y + 8, 4, Math.PI, 0); ctx.stroke(); }
  if (iso) { ctx.setLineDash([5, 4]); ctx.strokeStyle = C.red; ctx.lineWidth = 2; rrect(x - 4, y - 4, p.w + 8, p.h + 8, 8); ctx.stroke(); ctx.setLineDash([]); }
  if (!REEL || hot || lock || iso) txt(cap(u.name), p.x, y + p.h + 7 * K, (REEL ? 17 : 10.5), hot ? C.red : lock ? C.red : '#8e9bd0', 'center', hot || lock);
  if (hot) txt('!', x + p.w - 9, y + p.h - 9, 15, C.red, 'center', true);
}
function drawRack(h) {
  const p = S.pos[h], x = p.x - p.w / 2, y = p.y - p.h / 2, hot = S.xray && S.comp.host.has(h);
  ctx.fillStyle = '#18224a'; ctx.strokeStyle = '#2c3a70'; ctx.lineWidth = 1.2; rrect(x, y, p.w, p.h, 5); ctx.fill(); ctx.stroke();
  for (let i = 0; i < 4; i++) { ctx.fillStyle = '#0d1430'; ctx.fillRect(x + 6, y + 8 + i * 19, p.w - 12, 13); ctx.fillStyle = (Math.floor(S.time * 3 + i + hash(h)) % 5 === 0) ? C.green : '#1f6b4d'; ctx.fillRect(x + p.w - 15, y + 12 + i * 19, 4, 4); }
  txt(h, p.x, y + p.h + 10 * K, 11 * K, C.text, 'center', true);
}
function drawBot(name, p, col) {
  const f = S.botFlash[name] || 0, s = 1 + f * 0.25;
  ctx.save(); ctx.translate(p.x, p.y); ctx.scale(s, s);
  if (f > 0) { ctx.shadowColor = col; ctx.shadowBlur = 18 * f; }
  ctx.fillStyle = '#0d1430'; ctx.strokeStyle = col; ctx.lineWidth = 2.2; rrect(-15, -12, 30, 25, 7); ctx.fill(); ctx.stroke();
  ctx.fillStyle = col; ctx.fillRect(-8, -4, 5, 6); ctx.fillRect(3, -4, 5, 6);
  ctx.beginPath(); ctx.moveTo(0, -12); ctx.lineTo(0, -19); ctx.stroke(); ctx.beginPath(); ctx.arc(0, -20, 2.5, 0, 7); ctx.fillStyle = col; ctx.fill();
  ctx.restore(); ctx.shadowBlur = 0;
  txt(name, p.x, p.y + 24 * K, 10 * K, col, 'center', true);
}
function drawAttacker() {
  const p = S.atk, f = S.atkFlash;
  if (f > 0 || S.xray) {
    ctx.save(); ctx.translate(p.x, p.y);
    if (f > 0) { ctx.shadowColor = C.red; ctx.shadowBlur = 22 * f; }
    ctx.fillStyle = '#1a0b16'; ctx.strokeStyle = C.red; ctx.lineWidth = 2.4;
    ctx.beginPath(); ctx.moveTo(-17, 20); ctx.lineTo(-13, -8); ctx.quadraticCurveTo(0, -30, 13, -8); ctx.lineTo(17, 20); ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.fillStyle = C.red; ctx.fillRect(-9, -5, 6, 4); ctx.fillRect(3, -5, 6, 4);
    ctx.restore(); ctx.shadowBlur = 0;
    txt('ATTACKER', p.x, p.y + 33 * K, 10 * K, C.red, 'center', true);
  }
}
/* ---------- the two views share everything except the office itself ---------- */
const CW = window.CW = { S, ctx, C, ROLE, BOT, K, REEL, FONT, LABEL, hash, txt, rrect, present, cap, bubble, ring };
const ISO = typeof window.CWIsoFactory === 'function' ? window.CWIsoFactory(CW) : null;
function initialView() {
  const q = (Q.get('view') || '').toLowerCase();
  if (q === 'flat' || q === 'data') return 'flat';
  if (q === 'iso' || q === 'story') return 'iso';
  if (!RENDER) { try { const v = localStorage.getItem('cw_view'); if (v === 'flat' || v === 'iso') return v; } catch (e) { /* storage blocked */ } }
  return 'iso';
}
S.view = ISO ? initialView() : 'flat';
function applyView() {
  const iso = S.view === 'iso' && ISO;
  S.pos = iso ? S.ipos : S.fpos; S.bots = iso ? S.ibots : S.fbots;
}
function setView(v, save) {
  if (!ISO) v = 'flat';
  S.view = v; applyView(); S.parts = []; S.rings = []; S.bubbles = [];
  document.querySelectorAll('#viewBtn button').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
  if (save) { try { localStorage.setItem('cw_view', v); } catch (e) { /* ignore */ } }
  draw();
}
function wireView() {
  const box = $('viewBtn'); if (!box) return;
  if (!ISO) { box.classList.add('hidden'); return; }
  box.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.v, true)));
  box.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.view));
}

function drawBand() {
  ctx.fillStyle = C.bg; ctx.fillRect(0, 0, W, H);
  // internet band
  const g = ctx.createLinearGradient(0, 0, 0, 124); g.addColorStop(0, '#12204a'); g.addColorStop(1, '#0d1738');
  ctx.fillStyle = g; rrect(8, 8, W - 16, 114, 14); ctx.fill();
  txt('THE INTERNET', W - 24, 20, 11 * K, '#4a5b94', 'right', true);
  // firewall
  const flash = S.wallFlash;
  ctx.setLineDash([8, 6]); ctx.strokeStyle = flash > 0 ? C.red : '#394a86'; ctx.lineWidth = flash > 0 ? 3.5 : 2;
  ctx.beginPath(); ctx.moveTo(14, 136); ctx.lineTo(W - 14, 136); ctx.stroke(); ctx.setLineDash([]);
  txt('FIREWALL', W - 24, 147, 9 * K, flash > 0 ? C.red : '#4a5b94', 'right', true);
}
function drawFlatOffice() {
  const night = isNight();
  // office floor + server room
  ctx.fillStyle = night ? C.floorNight : C.floor; rrect(8, 158, W - 16, 410, 14); ctx.fill();
  ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.stroke();
  txt('OFFICE', 28, 174, 11 * K, '#4a5b94', 'left', true);
  ctx.fillStyle = night ? '#09102a' : '#0e1735'; rrect(8, 600, W - 16, 150, 14); ctx.fill(); ctx.stroke();
  txt('SERVER ROOM', 28, 616, 11 * K, '#4a5b94', 'left', true);
  // gateway
  const gw = S.pos['vpn-gw'];
  ctx.fillStyle = '#18224a'; ctx.strokeStyle = '#4a5b94'; ctx.lineWidth = 1.6; rrect(gw.x - 48, gw.y - 12, 96, 24, 6); ctx.fill(); ctx.stroke();
  txt('vpn-gw', gw.x, gw.y, 11 * K, C.text, 'center', true);
  for (const u of S.users) drawDesk(u);
  SERVERS.forEach(drawRack);
  Object.entries(S.bots).forEach(([n, p]) => drawBot(n, p, BOT[n]));
}
function drawExt() {
  for (const [n, e] of Object.entries(S.ext)) {
    const bad = S.xray && S.comp.ext.has(n), blocked = S.blocked.has(n), age = S.time - e.seen;
    if (!bad && age > 18) continue;
    const a = bad ? 1 : Math.max(0, 1 - age / 18);
    ctx.globalAlpha = a; ctx.fillStyle = bad ? C.red : '#7f92d4'; ctx.beginPath(); ctx.arc(e.x, e.y, bad ? 4.5 : 3.2, 0, 7); ctx.fill();
    if (blocked) { ctx.strokeStyle = C.red; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(e.x - 7, e.y - 7); ctx.lineTo(e.x + 7, e.y + 7); ctx.moveTo(e.x + 7, e.y - 7); ctx.lineTo(e.x - 7, e.y + 7); ctx.stroke(); }
    ctx.globalAlpha = 1;
  }
}
function drawFx() {
  // rings
  for (const r of S.rings) { ctx.globalAlpha = r.a; ctx.strokeStyle = r.col; ctx.lineWidth = 2.2; ctx.beginPath(); ctx.arc(r.x, r.y, r.r, 0, 7); ctx.stroke(); }
  ctx.globalAlpha = 1;
  // particles
  for (const p of S.parts) {
    const q = pathAt(p); ctx.fillStyle = ctx.strokeStyle = p.col;
    if (p.shape === 'ring') { ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(q.x, q.y, p.size, 0, 7); ctx.stroke(); }
    else if (p.shape === 'env') { ctx.fillRect(q.x - 5, q.y - 3.5, 10, 7); }
    else if (p.shape === 'dart') { ctx.shadowColor = p.col; ctx.shadowBlur = 12; ctx.beginPath(); ctx.arc(q.x, q.y, p.size, 0, 7); ctx.fill(); ctx.shadowBlur = 0; }
    else { ctx.beginPath(); ctx.arc(q.x, q.y, p.size, 0, 7); ctx.fill(); }
  }
  // bubbles
  for (const b of S.bubbles) {
    const a = Math.min(1, b.ttl), fs = 11 * K; ctx.font = '700 ' + fs + 'px ' + FONT;
    const w = ctx.measureText(b.text).width + 14 * K; ctx.globalAlpha = a;
    let bx = Math.max(w / 2 + 6, Math.min(W - w / 2 - 6, b.x)), by = b.y - (3.2 - b.ttl) * 4;
    ctx.fillStyle = '#0b1226'; ctx.strokeStyle = b.col; ctx.lineWidth = 1.6; rrect(bx - w / 2, by - fs, w, fs * 1.9, 7); ctx.fill(); ctx.stroke();
    txt(b.text, bx, by, fs, b.col, 'center', true); ctx.globalAlpha = 1;
  }
}
function drawScene() {
  drawBand();
  if (S.view === 'iso' && ISO) ISO.draw(); else drawFlatOffice();
  drawExt(); drawAttacker(); drawFx();
}
function step(dt) {
  S.time += dt;
  if (ISO && S.users.length) ISO.step(dt);
  for (const p of S.parts) p.d += p.spd * dt;
  S.parts = S.parts.filter((p) => p.d < p.len);
  for (const r of S.rings) { r.r += (r.max - 4) * dt * 1.6; r.a = Math.max(0, 1 - (r.r - 4) / (r.max - 4)); }
  S.rings = S.rings.filter((r) => r.a > 0.02);
  for (const b of S.bubbles) b.ttl -= dt;
  S.bubbles = S.bubbles.filter((b) => b.ttl > 0);
  for (const k of Object.keys(S.botFlash)) S.botFlash[k] = Math.max(0, S.botFlash[k] - dt * 1.4);
  S.atkFlash = Math.max(0, S.atkFlash - dt); S.wallFlash = Math.max(0, S.wallFlash - dt * 1.2);
}
function resize() {
  const r = cv.getBoundingClientRect(); S.dpr = RENDER ? 1 : Math.min(2, window.devicePixelRatio || 1);
  cv.width = Math.max(2, Math.round(r.width * S.dpr)); cv.height = Math.max(2, Math.round(cv.width * H / W)); S.scale = cv.width / W;
}
function draw() {
  if (!S.users.length) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = C.bg; ctx.fillRect(0, 0, cv.width, cv.height); return; }
  ctx.setTransform(S.scale, 0, 0, S.scale, 0, 0); drawScene();
}

/* ---------- HUD, community, suggestions (live page only) ---------- */
function applyHud(m) {
  const v = $('viewers'); v.textContent = m.viewers + ' watching'; v.classList.remove('hidden');
  const s = m.season;
  if (s && s.episodes) {
    const rows = ['Fights: ' + s.episodes + '   Red ' + s.red + '  -  Blue ' + s.blue + (s.draw ? '  -  Draw ' + s.draw : '')];
    for (const [id, t] of Object.entries(s.teams || {})) rows.push(t.name + ': ' + t.w + 'W ' + t.l + 'L');
    $('season').textContent = ''; rows.forEach((r) => { const d = document.createElement('div'); d.textContent = r; $('season').appendChild(d); });
  }
}
async function loadIdeas() {
  try {
    const r = await fetch('/api/community'); const j = await r.json(); const ul = $('ideas'); ul.textContent = '';
    if (!j.items.length) { const li = document.createElement('li'); li.className = 'dim'; li.textContent = 'Nothing yet. Be the first.'; ul.appendChild(li); return; }
    for (const it of j.items) {
      const li = document.createElement('li'); const st = document.createElement('span'); st.className = 'st ' + it.status; st.textContent = it.status.toUpperCase();
      const t = document.createElement('span'); t.textContent = it.text + (it.by ? ' (' + it.by + ')' : ''); li.append(st, t); ul.appendChild(li);
    }
  } catch (e) { /* offline */ }
}
function wireForm() {
  const f = $('suggest');
  f.addEventListener('submit', async (e) => {
    e.preventDefault(); const msg = $('sMsg'), btn = $('sBtn'); btn.disabled = true; msg.textContent = '';
    try {
      const r = await fetch('/api/suggest', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: $('sText').value, name: $('sName').value, website: $('sWeb').value }) });
      const j = await r.json(); msg.textContent = j.ok ? 'Thanks! Ideas are reviewed before they appear.' : (j.error || 'Could not send.');
      if (j.ok) $('sText').value = '';
    } catch (err) { msg.textContent = 'Could not send.'; }
    setTimeout(() => { btn.disabled = false; }, 4000);
  });
  $('xray').addEventListener('change', (e) => { S.xray = e.target.checked; });
  $('xray').checked = S.xray;
}

/* ---------- drivers ---------- */
function connectLive() {
  const chip = $('liveChip');
  const es = new EventSource('/stream');
  es.onmessage = (e) => { chip.textContent = 'LIVE'; chip.className = 'chip live'; handle(JSON.parse(e.data)); };
  es.onerror = () => { chip.textContent = 'RECONNECTING'; chip.className = 'chip warn'; };
}
let rt = 0, ep = null, fi = 0, endDone = false, intro = 0, hookOn = false;
function setHook(on, text, epn) {
  const h = $('hook'); hookOn = on;
  if (on) { h.textContent = ''; const t = document.createElement('div'); t.className = 'tag'; t.textContent = 'CUBICLE WARS' + (epn ? '  ·  EPISODE ' + epn : ''); const x = document.createElement('div'); x.className = 'txt'; x.textContent = text; h.append(t, x); }
  h.classList.toggle('hidden', !on);
}
function load(episode, opts) {
  opts = opts || {}; ep = episode; fi = 0; endDone = false; rt = -(opts.intro || 0); intro = opts.intro || 0;
  if (opts.watch || WATCH) $('foot').textContent = opts.watch || WATCH;
  const chip = $('liveChip'); chip.textContent = REEL ? 'EPISODE ' + ep.start.ep : 'REPLAY'; chip.className = 'chip replay';
  applyStart(ep.start); S.time = 0; resize();
  setHook(intro > 0 && !!opts.hook, opts.hook || '', ep.start.ep);
  draw();
}
function advance(dt) {
  if (!ep) return;
  rt += dt;
  if (hookOn && rt >= 0) setHook(false);
  while (fi < ep.frames.length && ep.frames[fi].rt <= rt) handle(ep.frames[fi++]);
  if (!endDone && fi >= ep.frames.length && rt >= ep.end.rt) { handle(ep.end); endDone = true; }
  step(dt); draw();
}
window.__cw = { load, advance, total: () => (ep ? intro + ep.duration : 0) };

let last = performance.now();
function loop(now) {
  const dt = Math.min(0.1, (now - last) / 1000); last = now;
  if (!RENDER) { if (ep) advance(dt); else { step(dt); draw(); } }
  requestAnimationFrame(loop);
}
window.addEventListener('resize', () => { resize(); draw(); });
resize(); wireView();
if (RENDER) { /* the recorder drives everything */ }
else {
  requestAnimationFrame(loop);
  if (EP_URL) fetch(EP_URL).then((r) => r.json()).then((j) => load(j, { intro: 0 }));
  else { wireForm(); loadIdeas(); setInterval(loadIdeas, 60000); connectLive(); }
}
})();
