/* Cubicle Wars: the angled "story view".
 * The same show as the flat plan, drawn as a little isometric office: people walk in through the door,
 * sit at laptops, wander over to chat, and the blue bots float around the room. Everything that happens in the
 * simulation (packets, alerts, locks) still comes from app.js; this file only draws the room and the people.
 *
 * app.js calls  CWIsoFactory(CW)  and gets back { layout, step, draw, onEvent }.
 * Coordinates: the room is a grid of tiles (gx to the right-down, gy to the left-down) and z is height in pixels.
 */
(function () {
'use strict';
window.CWIsoFactory = function (CW) {
  const S = CW.S, ctx = CW.ctx, C = CW.C, ROLE = CW.ROLE, BOT = CW.BOT, K = CW.K, REEL = CW.REEL, hash = CW.hash;
  const HX = 38, HY = 19, OX = 443, OY = 225, GX = 14, GY = 11, WH = 66;
  const proj = (gx, gy, z) => ({ x: OX + (gx - gy) * HX, y: OY + (gx + gy) * HY - (z || 0) });

  /* ---------- colour helpers ---------- */
  const hex = (h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
  const toHex = (a) => '#' + a.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
  const mix = (a, b, t) => { const A = hex(a), B = hex(b); return toHex(A.map((v, i) => v + (B[i] - v) * t)); };
  const shade = (c, f) => toHex(hex(c).map((v) => v * f));
  function keyed(frames, t) {
    for (let i = 1; i < frames.length; i++) {
      if (t <= frames[i][0]) { const a = frames[i - 1], b = frames[i]; return [a[1], b[1], (t - a[0]) / ((b[0] - a[0]) || 1)]; }
    }
    const l = frames[frames.length - 1]; return [l[1], l[1], 0];
  }
  const NIGHT = [[0, 1], [5.5, 1], [7.5, 0], [17.5, 0], [20, 1], [24, 1]];
  const NSKY = ['#060a1f', '#101b45'], DAWN = ['#5b4a8a', '#ff9a62'], DAY = ['#4f9bff', '#bfe3ff'], DUSK = ['#3a3a7a', '#ff8a5c'];
  const SKY = [[0, NSKY], [5.5, NSKY], [6.7, DAWN], [8.5, DAY], [16.5, DAY], [18.5, DUSK], [20.5, NSKY], [24, NSKY]];
  function nightAt(t) { const [a, b, f] = keyed(NIGHT, t); return a + (b - a) * f; }
  function skyAt(t) { const [a, b, f] = keyed(SKY, t); return [mix(a[0], b[0], f), mix(a[1], b[1], f)]; }
  function palette(nf) {
    const m = (d, n) => mix(d, n, nf);
    return { floorA: m('#2a3a72', '#161f45'), floorB: m('#25346a', '#121a3b'), server: m('#1d2858', '#0d1331'),
      wallL: m('#364687', '#1c2652'), wallR: m('#3f5092', '#222d5c'), trim: m('#6174b0', '#2f3d75'),
      desk: m('#5a6cae', '#2d3a6e'), chair: m('#2f3f80', '#1c2650'), rack: m('#2d3a72', '#1a2250') };
  }
  const SKIN = ['#f1c9a5', '#e0ac82', '#c68a62', '#8d5a3b', '#f6d7b8'];
  const HAIR = ['#2b1d14', '#5a3a22', '#a8752f', '#1b1b24', '#7a7a86', '#c0392b'];
  const WORDS = ['coffee?', 'did you see that?', 'lunch?', 'meeting at 3', 'ok!', 'hmm', 'my VPN is slow', 'happy Friday', 'brb'];

  function mulberry32(a) {
    return function () { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }

  /* ---------- drawing primitives ---------- */
  function poly(pts, fill, stroke, lw) {
    ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y))); ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1; ctx.stroke(); }
  }
  function box(gx, gy, w, d, h, z0, col, edge) {
    const z1 = z0 + h;
    poly([proj(gx, gy + d, z0), proj(gx + w, gy + d, z0), proj(gx + w, gy + d, z1), proj(gx, gy + d, z1)], shade(col, 0.72), edge);
    poly([proj(gx + w, gy, z0), proj(gx + w, gy + d, z0), proj(gx + w, gy + d, z1), proj(gx + w, gy, z1)], shade(col, 0.95), edge);
    poly([proj(gx, gy, z1), proj(gx + w, gy, z1), proj(gx + w, gy + d, z1), proj(gx, gy + d, z1)], shade(col, 1.22), edge);
  }
  function wall(u, z, fn) {                               // draw in "wall pixels" on the right-back wall (gy = 0)
    const p = proj(u, 0, z); ctx.save(); ctx.translate(p.x, p.y); ctx.transform(1, 0.5, 0, 1, 0, 0); fn(); ctx.restore();
  }
  function wallLeft(v, z, fn) {                           // same, on the left-back wall (gx = 0), reading left to right
    const p = proj(0, v, z); ctx.save(); ctx.translate(p.x, p.y); ctx.transform(1, -0.5, 0, 1, 0, 0); fn(); ctx.restore();
  }

  /* ---------- state ---------- */
  const RACKS = ['fs-01', 'web-01', 'mail-01', 'dc-01', 'backup-01'];
  const BOTSPOT = { Gatekeeper: [7.0, 1.3], Sentinel: [1.9, 9.6], Coordinator: [7.0, 10.3] };
  const DOOR = [12.75, 0.35];
  let slots = [], P = {}, POS = {}, grid = {}, rng = Math.random, lastAlert = null, bubbleAt = {};

  function layout(users) {
    const sorted = [...users].sort((a, b) => a.ws.localeCompare(b.ws));
    const rows = Math.max(1, Math.ceil(sorted.length / 6)), rowStep = rows <= 5 ? 1.5 : 6 / (rows - 1);
    const ep = S.ep || {};
    rng = mulberry32(hash(String(ep.ep) + ((ep.red && ep.red.name) || '') + ((ep.blue && ep.blue.name) || '')));
    slots = []; P = {}; POS = {}; grid = {}; lastAlert = null; bubbleAt = {};
    sorted.forEach((u, i) => {
      const c = i % 6, r = Math.floor(i / 6), gx = 3.4 + c * 1.85, gy = 2.9 + r * rowStep;
      const s = { u, c, r, gx, gy, sx: gx, sy: gy + 0.7, lane: gx + 0.925, skin: SKIN[hash(u.name) % SKIN.length], hair: HAIR[hash(u.name + 'h') % HAIR.length] };
      slots.push(s); grid[r + ',' + c] = s;
      const m = proj(gx, gy - 0.3, 28); POS[u.ws] = { x: m.x, y: m.y, w: 60, h: 34 };
      P[u.name] = { s, st: 'unset', x: s.sx, y: s.sy, a: 1, path: [], pi: 0, phase: rng() * 6, tl: 0, purpose: '', face: 1, sayAt: -9, buddy: null };
    });
    RACKS.forEach((h, i) => { const m = proj(0.9, 1.35 + i * 1.65, 26); POS[h] = { x: m.x, y: m.y, w: 50, h: 60 }; });
    const g = proj(7.0, 0, 26); POS['vpn-gw'] = { x: g.x, y: g.y, w: 70, h: 30 };
    const bots = {};
    for (const [n, [bx, by]] of Object.entries(BOTSPOT)) { const m = proj(bx, by, 26); bots[n] = { x: m.x, y: m.y }; }
    return { pos: POS, bots };
  }

  /* ---------- people ---------- */
  function seatPath(s) { return [[DOOR[0], DOOR[1]], [DOOR[0], 1.4], [s.lane, 1.4], [s.lane, s.sy], [s.sx, s.sy]]; }
  function startWalk(p, path, purpose) { p.path = path; p.pi = 1; p.x = path[0][0]; p.y = path[0][1]; p.purpose = purpose; p.st = 'walk'; }
  function ensure() {
    for (const k in P) {
      const p = P[k];
      if (p.st === 'unset') { p.st = CW.present(p.s.u) ? 'seated' : 'away'; p.x = p.s.sx; p.y = p.s.sy; p.a = 1; }
    }
  }
  function finish(p) {
    const s = p.s;
    if (p.purpose === 'arrive' || p.purpose === 'back') { p.st = 'seated'; p.x = s.sx; p.y = s.sy; p.a = 1; }
    else if (p.purpose === 'leave') { p.st = 'away'; }
    else if (p.purpose === 'visit') { p.st = 'linger'; p.tl = 2.4 + rng() * 1.6; p.said = 0; chat(p, p.s.u.name); }
  }
  function walkStep(p, dt, speed) {
    let left = speed * dt;
    while (left > 0 && p.pi < p.path.length) {
      const t = p.path[p.pi], dx = t[0] - p.x, dy = t[1] - p.y, d = Math.hypot(dx, dy);
      if (d <= left) { p.x = t[0]; p.y = t[1]; p.pi++; left -= d; }
      else { p.x += (dx / d) * left; p.y += (dy / d) * left; p.face = dx + dy > 0 ? 1 : -1; left = 0; }
    }
    p.phase += dt * speed * 4.5;
    return p.pi >= p.path.length;
  }
  function chat(p, who) {
    const pos = personXY(p), w = WORDS[Math.floor(rng() * WORDS.length)];
    if (S.bubbles.length < 7) CW.bubble(pos.x, pos.y - 46, w, '#aab6e6');
  }
  function personXY(p) { return p.st === 'seated' || p.st === 'fadein' || p.st === 'fadeout' ? proj(p.s.sx, p.s.sy, 10) : proj(p.x, p.y, 0); }
  function tryVisit(p, dt) {
    if (S.mps >= 12 || p.s.u.remote || rng() > dt * 0.012) return;
    let busy = 0; for (const k in P) if (P[k].st === 'walk' || P[k].st === 'linger') busy++;
    if (busy >= 4) return;
    const A = p.s, cands = [];
    for (const dc of [0, 1]) for (let dr = -2; dr <= 2; dr++) {
      const t = grid[(A.r + dr) + ',' + (A.c + dc)];
      if (t && t !== A && !t.u.remote && P[t.u.name].st === 'seated') cands.push(t);
    }
    if (!cands.length) return;
    const t = cands[Math.floor(rng() * cands.length)], standX = t.c === A.c ? A.lane - 0.38 : A.lane + 0.15;
    p.back = [[A.lane, t.sy], [A.lane, A.sy], [A.sx, A.sy]];
    p.buddy = t;
    startWalk(p, [[A.sx, A.sy], [A.lane, A.sy], [A.lane, t.sy], [standX, t.sy]], 'visit');
  }
  function step(dt) {
    if (!slots.length) return;
    ensure();
    const fast = S.mps >= 60, speed = 1.8 * Math.max(1, Math.min(4, S.mps / 8));
    for (const k in P) {
      const p = P[k], pres = CW.present(p.s.u), remote = !!p.s.u.remote;
      if (p.st === 'away') {
        if (pres) {
          if (remote || fast) { p.st = 'fadein'; p.a = 0; p.x = p.s.sx; p.y = p.s.sy; }
          else { p.a = 1; startWalk(p, seatPath(p.s), 'arrive'); }
        }
      } else if (p.st === 'seated') {
        if (!pres) {
          if (remote || fast) p.st = 'fadeout';
          else startWalk(p, seatPath(p.s).slice().reverse(), 'leave');
        } else tryVisit(p, dt);
      } else if (p.st === 'fadein') { p.a += dt * 2.5; if (p.a >= 1) { p.a = 1; p.st = 'seated'; } }
      else if (p.st === 'fadeout') { p.a -= dt * 2.5; if (p.a <= 0) { p.a = 0; p.st = 'away'; } }
      else if (p.st === 'walk') { if (fast || walkStep(p, dt, speed)) finish(p); }
      else if (p.st === 'linger') {
        p.tl -= dt * (fast ? 20 : 1);
        if (!p.said && p.tl < 1.2 && p.buddy && S.bubbles.length < 7) { p.said = 1; const b = P[p.buddy.u.name]; if (b) chat(b); }
        if (p.tl <= 0) { startWalk(p, [[p.x, p.y]].concat(p.back), 'back'); }
      }
      p.phase += dt * 6;
    }
  }

  /* ---------- scenery ---------- */
  function drawFloor(pal) {
    for (let i = 0; i < GX; i++) for (let j = 0; j < GY; j++) {
      const c = i === 0 ? pal.server : (i + j) % 2 ? pal.floorA : pal.floorB;
      poly([proj(i, j, 0), proj(i + 1, j, 0), proj(i + 1, j + 1, 0), proj(i, j + 1, 0)], c, c, 0.8);
    }
    poly([proj(0, GY, 0), proj(GX, GY, 0), proj(GX, GY, -9), proj(0, GY, -9)], '#0a1030');
    poly([proj(GX, 0, 0), proj(GX, GY, 0), proj(GX, GY, -9), proj(GX, 0, -9)], '#0d1538');
  }
  function drawWalls(pal, t, nf) {
    poly([proj(0, 0, 0), proj(0, GY, 0), proj(0, GY, WH), proj(0, 0, WH)], pal.wallL);
    poly([proj(0, 0, 0), proj(GX, 0, 0), proj(GX, 0, WH), proj(0, 0, WH)], pal.wallR);
    poly([proj(0, 0, 0), proj(0, GY, 0), proj(0, GY, 4), proj(0, 0, 4)], shade(pal.wallL, 0.7));
    poly([proj(0, 0, 0), proj(GX, 0, 0), proj(GX, 0, 4), proj(0, 0, 4)], shade(pal.wallR, 0.7));
    ctx.strokeStyle = pal.trim; ctx.lineWidth = 3; ctx.beginPath();
    const a = proj(0, GY, WH), b = proj(0, 0, WH), c = proj(GX, 0, WH); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.lineTo(c.x, c.y); ctx.stroke();
    const k = proj(0, 0, 0); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(k.x, k.y); ctx.lineTo(b.x, b.y); ctx.stroke();

    // window with the sky outside (follows the clock)
    wall(1.5, 22, () => {
      const w = 3.4 * HX, h = 32, sky = skyAt(t), g = ctx.createLinearGradient(0, -h, 0, 0);
      g.addColorStop(0, sky[0]); g.addColorStop(1, sky[1]); ctx.fillStyle = g; ctx.fillRect(0, -h, w, h);
      if (nf > 0.45) { ctx.fillStyle = 'rgba(255,255,255,' + (nf - 0.3) + ')'; [[12, -26], [40, -18], [66, -28], [92, -14], [112, -24]].forEach(([x, y]) => ctx.fillRect(x, y, 1.6, 1.6)); }
      ctx.strokeStyle = pal.trim; ctx.lineWidth = 3; ctx.strokeRect(0, -h, w, h);
      ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(w / 3, -h); ctx.lineTo(w / 3, 0); ctx.moveTo(2 * w / 3, -h); ctx.lineTo(2 * w / 3, 0); ctx.moveTo(0, -h / 2); ctx.lineTo(w, -h / 2); ctx.stroke();
    });
    // wall clock = the simulation clock
    wall(5.5, 44, () => {
      ctx.fillStyle = '#e8edff'; ctx.beginPath(); ctx.arc(0, 0, 11, 0, 7); ctx.fill();
      ctx.strokeStyle = '#26315f'; ctx.lineWidth = 2; ctx.stroke();
      const m = S.clock % 1440, ha = (m / 720) * Math.PI * 2, ma = ((m % 60) / 60) * Math.PI * 2;
      ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(Math.sin(ha) * 5.5, -Math.cos(ha) * 5.5); ctx.lineWidth = 2.2; ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(Math.sin(ma) * 8.5, -Math.cos(ma) * 8.5); ctx.lineWidth = 1.4; ctx.stroke(); ctx.lineCap = 'butt';
    });
    // vpn gateway door
    const flash = S.wallFlash > 0;
    wall(6.1, 0, () => {
      const w = 1.8 * HX, h = 48;
      ctx.fillStyle = flash ? '#4a1424' : '#0c1433'; ctx.fillRect(0, -h, w, h);
      ctx.strokeStyle = flash ? C.red : C.teal; ctx.lineWidth = 2.5; ctx.strokeRect(0, -h, w, h);
      const sy = -((S.time * 22) % h); ctx.fillStyle = flash ? 'rgba(255,77,109,.55)' : 'rgba(46,230,214,.35)'; ctx.fillRect(3, sy, w - 6, 2);
      CW.txt('VPN GATEWAY', w / 2, -h - 7, 8, flash ? C.red : C.teal, 'center', true);
    });
    // security operations wall screen
    wall(8.2, 20, () => {
      const w = 3.4 * HX, h = 36, hot = S.exfil > 0;
      ctx.fillStyle = '#070c24'; ctx.fillRect(0, -h, w, h);
      ctx.strokeStyle = hot ? C.red : '#4a5b94'; ctx.lineWidth = 2.5; ctx.strokeRect(0, -h, w, h);
      CW.txt('SECURITY OPS', 6, -h + 8, 8, C.teal, 'left', true);
      CW.txt('STOLEN ' + S.exfil + '/' + S.goal + ' MB', 6, -h + 19, 8, hot ? C.red : C.green, 'left', true);
      const pct = S.goal ? Math.min(1, S.exfil / S.goal) : 0;
      ctx.fillStyle = '#1a2447'; ctx.fillRect(6, -9, w - 12, 5); ctx.fillStyle = hot ? C.red : C.green; ctx.fillRect(6, -9, (w - 12) * pct, 5);
      const al = lastAlert && S.time - lastAlert.at < 25 ? lastAlert.text : '';
      if (al) CW.txt(al, w - 6, -h + 8, 7, C.amber, 'right', true);
    });
    // entrance door
    wall(12.2, 0, () => {
      const w = 1.1 * HX, h = 50;
      ctx.fillStyle = '#5a6cae'; ctx.fillRect(0, -h, w, h); ctx.strokeStyle = pal.trim; ctx.lineWidth = 2.5; ctx.strokeRect(0, -h, w, h);
      ctx.fillStyle = '#ffe066'; ctx.fillRect(w - 7, -h / 2, 3, 3);
      CW.txt('EXIT', w / 2, -h - 6, 7, C.green, 'center', true);
    });
    wallLeft(8.7, 61, () => { CW.txt('SERVER ROOM', 0, 0, 7, '#8fa0d8', 'left', true); });
  }

  function decals(nf) {
    for (const s of slots) {
      const u = s.u, here = CW.present(u), base = proj(s.gx, s.gy + 0.3, 0);
      const hot = S.xray && (S.comp.user.has(u.name) || S.comp.host.has(u.ws));
      const glow = (col, r) => { ctx.save(); ctx.translate(base.x, base.y); ctx.scale(1, 0.5); const g = ctx.createRadialGradient(0, 0, 4, 0, 0, r); g.addColorStop(0, col); g.addColorStop(1, col.replace(/[\d.]+\)$/, '0)')); ctx.fillStyle = g; ctx.fillRect(-r, -r, 2 * r, 2 * r); ctx.restore(); };
      if (here && nf > 0.25) glow('rgba(255,224,102,' + (0.3 * nf).toFixed(2) + ')', 62);
      if (hot) glow('rgba(255,77,109,' + (0.35 + 0.2 * Math.sin(S.time * 6)).toFixed(2) + ')', 70);
      if (S.isolated.has(u.ws)) {
        ctx.setLineDash([6, 4]); poly([proj(s.gx - 0.9, s.gy - 0.55, 0), proj(s.gx + 0.9, s.gy - 0.55, 0), proj(s.gx + 0.9, s.gy + 1.05, 0), proj(s.gx - 0.9, s.gy + 1.05, 0)], null, C.red, 2); ctx.setLineDash([]);
      }
    }
    RACKS.forEach((h, i) => {
      if (S.xray && S.comp.host.has(h)) {
        const base = proj(1.4, 1.35 + i * 1.65, 0); ctx.save(); ctx.translate(base.x, base.y); ctx.scale(1, 0.5);
        const g = ctx.createRadialGradient(0, 0, 4, 0, 0, 60); const a = (0.4 + 0.2 * Math.sin(S.time * 6)).toFixed(2);
        g.addColorStop(0, 'rgba(255,77,109,' + a + ')'); g.addColorStop(1, 'rgba(255,77,109,0)'); ctx.fillStyle = g; ctx.fillRect(-60, -60, 120, 120); ctx.restore();
      }
    });
  }

  /* ---------- objects ---------- */
  function drawRack(h, i, pal) {
    const gyc = 1.35 + i * 1.65, gy0 = gyc - 0.55, hot = S.xray && S.comp.host.has(h), iso = S.isolated.has(h);
    box(0.12, gy0, 0.78, 1.1, 50, 0, pal.rack, hot ? C.red : '#10183c');
    const F = (s, t) => proj(0.9, gy0 + 1.1 * s, 50 * t);
    for (let b = 0; b < 4; b++) {
      const t0 = 0.08 + b * 0.225, t1 = t0 + 0.17;
      poly([F(0.08, t1), F(0.92, t1), F(0.92, t0), F(0.08, t0)], '#0a1030');
      const on = iso ? (Math.floor(S.time * 2 + b) % 2 === 0) : (Math.floor(S.time * 3 + b + hash(h)) % 5 !== 0);
      const led = F(0.8, (t0 + t1) / 2); ctx.fillStyle = iso ? C.red : on ? C.green : '#1f6b4d'; ctx.fillRect(led.x - 1.5, led.y - 1.5, 3, 3);
      const l2 = F(0.55, (t0 + t1) / 2); ctx.fillStyle = hot ? C.red : '#2a3a78'; ctx.fillRect(l2.x - 3, l2.y - 1, 6, 2);
    }
    const lab = proj(0.9, gyc, 58);
    CW.txt(h, lab.x, lab.y - 2, REEL ? 11 : 9, iso || hot ? C.red : C.text, 'center', true);
    if (iso) CW.txt('ISOLATED', lab.x, lab.y - (REEL ? 15 : 12), REEL ? 10 : 8, C.red, 'center', true);
  }
  function person(x, y, o) {
    ctx.save(); ctx.globalAlpha *= o.a;
    const col = o.holo ? '#46e6ff' : o.col;
    if (o.holo) ctx.globalAlpha *= 0.6;
    if (o.seated) {
      const sw = Math.sin(o.ph * 1.5) * 0.8;
      ctx.fillStyle = col; CW.rrect(x - 6, y - 15, 12, 15, 4); ctx.fill();
      ctx.strokeStyle = o.skin; ctx.lineWidth = 3; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x + 4, y - 11); ctx.lineTo(x + 12, y - 15 + sw); ctx.moveTo(x - 3, y - 11); ctx.lineTo(x + 8, y - 12 - sw); ctx.stroke(); ctx.lineCap = 'butt';
      ctx.fillStyle = o.hair; ctx.beginPath(); ctx.arc(x, y - 21, 5.4, 0, 7); ctx.fill();
      ctx.fillStyle = o.skin; ctx.fillRect(x - 6.4, y - 22, 1.6, 3); ctx.fillRect(x + 4.8, y - 22, 1.6, 3);
    } else {
      const sw = Math.sin(o.ph) * 3.2;
      ctx.fillStyle = 'rgba(0,0,0,.28)'; ctx.beginPath(); ctx.ellipse(x, y + 1, 7, 3, 0, 0, 7); ctx.fill();
      ctx.strokeStyle = '#1d2652'; ctx.lineWidth = 3.2; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x - 2.5, y - 13); ctx.lineTo(x - 3 + sw, y); ctx.moveTo(x + 2.5, y - 13); ctx.lineTo(x + 3 - sw, y); ctx.stroke();
      ctx.fillStyle = col; CW.rrect(x - 6, y - 28, 12, 16, 4); ctx.fill();
      ctx.strokeStyle = o.skin; ctx.lineWidth = 2.6;
      ctx.beginPath(); ctx.moveTo(x - 6, y - 25); ctx.lineTo(x - 7 - sw * 0.5, y - 15); ctx.moveTo(x + 6, y - 25); ctx.lineTo(x + 7 + sw * 0.5, y - 15); ctx.stroke(); ctx.lineCap = 'butt';
      ctx.fillStyle = o.skin; ctx.beginPath(); ctx.arc(x, y - 34, 5.3, 0, 7); ctx.fill();
      ctx.fillStyle = o.hair; ctx.beginPath(); ctx.arc(x, y - 35, 5.4, Math.PI, 0); ctx.fill();
      if (o.face > 0) { ctx.fillStyle = '#1a1a2a'; ctx.fillRect(x - 2.6, y - 34, 1.6, 1.8); ctx.fillRect(x + 1, y - 34, 1.6, 1.8); }
      else { ctx.fillStyle = o.hair; ctx.beginPath(); ctx.arc(x, y - 34, 5.4, 0, 7); ctx.fill(); }
    }
    ctx.restore();
  }
  function drawDesk(s, pal) {
    const u = s.u, p = P[u.name], gx = s.gx, gy = s.gy;
    const lock = S.locked.has(u.name), iso = S.isolated.has(u.ws), hot = S.xray && (S.comp.user.has(u.name) || S.comp.host.has(u.ws));
    const here = CW.present(u), edge = hot ? C.red : null;
    box(gx - 0.72, gy - 0.4, 0.08, 0.8, 11, 0, shade(pal.desk, 0.6));
    box(gx + 0.64, gy - 0.4, 0.08, 0.8, 11, 0, shade(pal.desk, 0.6));
    box(gx - 0.75, gy - 0.45, 1.5, 0.9, 3, 11, pal.desk, edge);
    poly([proj(gx - 0.3, gy + 0.08, 14), proj(gx + 0.3, gy + 0.08, 14), proj(gx + 0.3, gy + 0.3, 14), proj(gx - 0.3, gy + 0.3, 14)], '#1d2652');
    box(gx - 0.2, gy - 0.28, 0.4, 0.2, 1, 14, '#10183c');
    box(gx - 0.05, gy - 0.25, 0.1, 0.1, 6, 14, '#10183c');
    box(gx - 0.38, gy - 0.3, 0.76, 0.07, 19, 19, '#10183c', edge);
    const yf = gy - 0.23, A = proj(gx - 0.34, yf, 37), B = proj(gx + 0.34, yf, 37), D = proj(gx - 0.34, yf, 21);
    const Q = (a, b) => ({ x: A.x + (B.x - A.x) * a + (D.x - A.x) * b, y: A.y + (B.y - A.y) * a + (D.y - A.y) * b });
    const quad = (col) => poly([Q(0, 0), Q(1, 0), Q(1, 1), Q(0, 1)], col);
    if (lock) {
      quad('#3a1020'); const m = Q(0.5, 0.58); ctx.fillStyle = C.red; ctx.fillRect(m.x - 4, m.y - 1, 8, 6);
      ctx.strokeStyle = C.red; ctx.lineWidth = 1.8; ctx.beginPath(); ctx.arc(m.x, m.y - 1, 3, Math.PI, 0); ctx.stroke();
    } else if (iso) {
      quad('#2a2410'); const a = Q(0.3, 0.25), b = Q(0.7, 0.75), c = Q(0.7, 0.25), d = Q(0.3, 0.75);
      ctx.strokeStyle = C.amber; ctx.lineWidth = 1.8; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.moveTo(c.x, c.y); ctx.lineTo(d.x, d.y); ctx.stroke();
    } else if (here) {
      quad(hot ? '#a8465a' : '#5db1ff');
      ctx.strokeStyle = 'rgba(255,255,255,.55)'; ctx.lineWidth = 1.3;
      for (let k = 0; k < 3; k++) { const a = Q(0.14, 0.25 + k * 0.22), b = Q(0.14 + 0.35 + ((hash(u.name) >> k) % 4) * 0.12, 0.25 + k * 0.22); ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
    } else quad('#0f1636');
    const ph = p.phase + hash(u.name) % 7;
    ctx.fillStyle = shade(pal.chair, 0.7); box(gx - 0.04, gy + 0.68, 0.08, 0.08, 8, 0, pal.chair);
    box(gx - 0.25, gy + 0.5, 0.5, 0.45, 2, 8, pal.chair);
    if (p.st === 'seated' || p.st === 'fadein' || p.st === 'fadeout') {
      const b = proj(s.sx, s.sy, 10);
      person(b.x, b.y, { seated: true, col: ROLE[u.role] || '#aab', skin: s.skin, hair: s.hair, a: p.a, ph, holo: !!u.remote });
    }
    box(gx - 0.25, gy + 0.92, 0.5, 0.06, 10, 10, pal.chair);
    if (lock) { const m = proj(gx, gy - 0.3, 46); ctx.fillStyle = C.red; ctx.fillRect(m.x - 4, m.y, 8, 6); ctx.strokeStyle = C.red; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(m.x, m.y, 3.4, Math.PI, 0); ctx.stroke(); }
    if (hot) CW.txt('!', proj(gx, gy + 0.7, 50).x, proj(gx, gy + 0.7, 50).y, 15, C.red, 'center', true);
    if (u.remote && p.st === 'seated') { const m = proj(gx, gy + 0.7, 38); CW.txt('VPN', m.x, m.y - 2, 7, C.teal, 'center', true); }
  }
  function drawWalker(p) {
    const b = proj(p.x, p.y, 0), s = p.s;
    person(b.x, b.y, { seated: false, col: ROLE[s.u.role] || '#aab', skin: s.skin, hair: s.hair, a: 1, ph: p.phase, face: p.face, holo: false });
  }
  function drawBot(name, gx, gy) {
    const col = BOT[name], f = S.botFlash[name] || 0, sc = 1 + f * 0.25, bob = Math.sin(S.time * 2 + hash(name)) * 2;
    const base = proj(gx, gy, 0), m = proj(gx, gy, 28 + bob);
    ctx.fillStyle = 'rgba(0,0,0,.3)'; ctx.beginPath(); ctx.ellipse(base.x, base.y + 1, 13 - bob, 5, 0, 0, 7); ctx.fill();
    ctx.save(); ctx.translate(m.x, m.y); ctx.scale(sc, sc);
    if (f > 0) { ctx.shadowColor = col; ctx.shadowBlur = 18 * f; }
    ctx.fillStyle = '#0d1430'; ctx.strokeStyle = col; ctx.lineWidth = 2.2; CW.rrect(-14, -11, 28, 23, 7); ctx.fill(); ctx.stroke();
    ctx.fillStyle = col; ctx.fillRect(-8, -4, 5, 6); ctx.fillRect(3, -4, 5, 6);
    ctx.beginPath(); ctx.moveTo(0, -11); ctx.lineTo(0, -18); ctx.stroke(); ctx.beginPath(); ctx.arc(0, -19, 2.5, 0, 7); ctx.fill();
    ctx.restore(); ctx.shadowBlur = 0;
    CW.txt(name, base.x, base.y + (REEL ? 18 : 12), 10 * K, col, 'center', true);
  }
  function drawDecor(kind) {
    if (kind === 'cooler') {
      box(13.3, 10.3, 0.5, 0.5, 20, 0, '#8fb7ff'); box(13.37, 10.37, 0.36, 0.36, 12, 20, '#5fd0ff');
    } else if (kind === 'plant') {
      box(0.55, 10.1, 0.5, 0.5, 9, 0, '#8a5a3a');
      const m = proj(0.8, 10.35, 14); ctx.fillStyle = '#2f9e6a';
      [[-7, 0, 7], [7, -2, 7], [0, -9, 8], [-3, -4, 6]].forEach(([dx, dy, r]) => { ctx.beginPath(); ctx.arc(m.x + dx, m.y + dy, r, 0, 7); ctx.fill(); });
    }
  }
  function labels() {
    for (const s of slots) {
      const u = s.u, here = CW.present(u), lock = S.locked.has(u.name), isol = S.isolated.has(u.ws);
      const hot = S.xray && (S.comp.user.has(u.name) || S.comp.host.has(u.ws));
      if (!(lock || isol || hot) && (REEL || !here)) continue;
      const b = proj(s.gx, s.gy + 1.0, 0), bad = lock || hot;
      CW.txt(CW.cap(u.name), b.x, b.y + 6, REEL ? 12 : 8.5, bad ? C.red : 'rgba(190,205,255,.7)', 'center', bad);
    }
  }

  function draw() {
    ensure();
    const t = (S.clock % 1440) / 60, nf = nightAt(t), pal = palette(nf);
    drawFloor(pal); drawWalls(pal, t, nf); decals(nf);
    const items = [];
    RACKS.forEach((h, i) => items.push({ d: 1.2 + 1.35 + i * 1.65, f: () => drawRack(h, i, pal) }));
    for (const s of slots) items.push({ d: s.gx + s.gy, f: () => drawDesk(s, pal) });
    for (const k in P) { const p = P[k]; if (p.st === 'walk' || p.st === 'linger') items.push({ d: p.x + p.y + 0.02, f: () => drawWalker(p) }); }
    for (const [n, [bx, by]] of Object.entries(BOTSPOT)) items.push({ d: bx + by, f: () => drawBot(n, bx, by) });
    items.push({ d: 13.5 + 10.5, f: () => drawDecor('cooler') }, { d: 0.8 + 10.3, f: () => drawDecor('plant') });
    items.sort((a, b) => a.d - b.d);
    for (const it of items) it.f();
    labels();
  }

  /* ---------- reactions to what happens in the sim ---------- */
  function say(user, text, col, gap) {
    const p = P[user]; if (!p || p.st === 'away' || p.st === 'unset') return;
    if (S.time - p.sayAt < gap || S.bubbles.length > 8) return;
    p.sayAt = S.time; const b = personXY(p); CW.bubble(b.x, b.y - 46, text, col);
  }
  function onEvent(ev) {
    const k = ev[0];
    if (k === 'a') { const st = ev[4], user = ev[1]; if (st === 0) say(user, 'wrong password!', C.amber, 3); else if (st === 2) say(user, 'LOCKED OUT', C.red, 3); }
    else if (k === 'lk') say(ev[1], 'ACCOUNT LOCKED', C.purple, 0);
    else if (k === 'ul') say(ev[1], 'back in!', C.green, 0);
    else if (k === 'is' || k === 'ui') {
      const pp = POS[ev[1]]; const u = S.wsToUser[ev[1]];
      if (u) say(u.name, k === 'is' ? 'NETWORK CUT' : 'reconnected', k === 'is' ? C.red : C.green, 0);
      else if (pp && S.bubbles.length < 8) CW.bubble(pp.x, pp.y - 40, k === 'is' ? 'ISOLATED' : 'reconnected', k === 'is' ? C.red : C.green);
    } else if (k === 'al') { if (ev[3] >= 0.45) lastAlert = { text: CW.LABEL[ev[2]] || String(ev[2]).toUpperCase(), at: S.time }; }
  }

  return { layout, step, draw, onEvent };
};
})();
