"""The broadcast server: pure standard library, built for a small always-on box.

  GET  /              the live floor plan
  GET  /stream        Server-Sent Events: the show itself (read-only)
  GET  /api/community approved ideas
  POST /api/suggest   send an idea (rate-limited, held for the owner's approval)
  GET  /episodes/x.json  saved episodes for replay (?ep=/episodes/x.json)

Nothing a visitor can do changes the simulation. There is no admin page; moderation is a command-line tool.
"""
from __future__ import annotations

import json
import os
import queue
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional, Set

from .. import adapt
from . import story
from .community import Community
from .director import EpisodeRunner

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/iso.js": "iso.js",
          "/style.css": "style.css"}
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class Hub:
    """Fan-out of show messages to every connected viewer, plus the season scoreboard."""

    def __init__(self, data_dir: str, max_viewers: int) -> None:
        self.clients: Set[queue.Queue] = set()
        self.by_ip: Dict[str, int] = {}
        self.lock = threading.Lock()
        self.max_viewers = max_viewers
        self.per_ip = 4
        self.runner: Optional[EpisodeRunner] = None
        self.last_end: Optional[Dict] = None
        self.season_file = os.path.join(data_dir, "season.json")
        self.season = {"episodes": 0, "red": 0, "blue": 0, "draw": 0, "teams": {}}
        try:
            with open(self.season_file, encoding="utf-8") as f:
                self.season.update(json.load(f))
        except (OSError, ValueError):
            pass

    @property
    def viewers(self) -> int:
        return len(self.clients)

    def add(self, ip: str = "") -> Optional[queue.Queue]:
        with self.lock:
            if len(self.clients) >= self.max_viewers or self.by_ip.get(ip, 0) >= self.per_ip:
                return None
            q: queue.Queue = queue.Queue(maxsize=400)
            self.clients.add(q)
            self.by_ip[ip] = self.by_ip.get(ip, 0) + 1
            return q

    def remove(self, q: queue.Queue, ip: str = "") -> None:
        with self.lock:
            if q in self.clients:
                self.clients.discard(q)
                self.by_ip[ip] = max(0, self.by_ip.get(ip, 1) - 1)
                if not self.by_ip[ip]:
                    del self.by_ip[ip]

    @staticmethod
    def pack(msg: Dict) -> bytes:
        return b"data: " + json.dumps(msg, separators=(",", ":")).encode() + b"\n\n"

    def broadcast(self, msg: Dict) -> None:
        data = self.pack(msg)
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(data)
            except queue.Full:                      # a viewer who can't keep up is dropped, not waited for
                try:
                    q.get_nowait()
                    q.put_nowait(None)
                except (queue.Empty, queue.Full):
                    pass

    def hud(self) -> Dict:
        with self.lock:
            season = {**self.season, "teams": {k: dict(v) for k, v in self.season["teams"].items()}}
            viewers = len(self.clients)
        return {"k": "hud", "viewers": viewers, "season": season}

    def initial(self):
        out = []
        with self.lock:
            r = self.runner
            last_end = self.last_end
        if r is not None and not r.finished:
            out.append(self.pack(r.start_message()))
        elif last_end is not None:
            out.append(self.pack(last_end))
        out.append(self.pack(self.hud()))
        return out

    def record(self, res: Dict) -> None:
        with self.lock:
            s = self.season
            s["episodes"] += 1
            bt = s["teams"].setdefault(res["blue"], {"name": story.blue_info(res["blue"])["name"], "w": 0, "l": 0})
            if res["outcome"] == "exfil":
                s["red"] += 1
                bt["l"] += 1
            elif res["outcome"] in ("contained", "failed"):
                s["blue"] += 1
                bt["w"] += 1
            else:
                s["draw"] += 1
            snap = {**s, "teams": {k: dict(v) for k, v in s["teams"].items()}}
        try:
            tmp = self.season_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f)
            os.replace(tmp, self.season_file)
        except OSError:
            pass


def programme(hub: Hub, stop: threading.Event, profile: str = "live", seed0: Optional[int] = None,
              brain_path: Optional[str] = None) -> None:
    """The endless show: pick a matchup, play it, show the result, repeat."""
    rng = random.Random(seed0)
    last = None
    n = hub.season["episodes"]
    while not stop.is_set():
        try:
            while True:
                red, blue = rng.choice(list(story.RED)), rng.choice(list(story.BLUE))
                if (red, blue) != last:
                    break
            last = (red, blue)
            n += 1
            seed = rng.randint(1, 10 ** 6)
            brain = adapt.Brain(brain_path) if brain_path else None     # reread, so `train` takes effect
            knobs, params, note = {}, None, ""
            if brain:
                knobs = brain.choose(red, blue, seed)
                params = adapt.params_for(red, knobs)
                fights = brain.pair(red, blue)["fights"]
                changed = adapt.describe(red, knobs)
                if changed:
                    note = f"Attempt {fights + 1} against this team: now {changed}"
            runner = EpisodeRunner(red, blue, seed, number=n, profile=profile, params=params, note=note)
            with hub.lock:
                hub.runner = runner
            result = runner.run(hub.broadcast, sleep=lambda s: stop.wait(s), should_stop=stop.is_set)
            if stop.is_set():
                break
            with hub.lock:
                hub.last_end = runner._end_message(result)
            hub.record(result)
            if brain:
                day = runner.round
                brain.record(red, blue, knobs, adapt.reward(day.red, day.end), result["outcome"] == "exfil")
                if not brain.save():
                    print("could not save the attacker's memory to", brain_path, flush=True)
            hub.broadcast(hub.hud())
            stop.wait(runner.p["hold"])
        except Exception as e:                      # never let one bad episode take the channel down
            print("episode failed:", repr(e), flush=True)
            stop.wait(5)


def hud_loop(hub: Hub, stop: threading.Event) -> None:
    while not stop.wait(5):
        hub.broadcast(hub.hud())


def make_handler(hub: Hub, community: Community, episodes_dir: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "CubicleWars"
        sys_version = ""
        timeout = 30                                     # drop connections that stall (slow-sender attacks, dead viewers)

        def log_message(self, fmt, *args):         # quiet; viewers' addresses are not logged
            pass

        # ---- helpers
        def _client_ip(self) -> str:
            peer = self.client_address[0]
            if peer in ("127.0.0.1", "::1"):         # only trust the tunnel's header when it comes from this machine
                fwd = self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                if fwd:
                    return fwd[:64]
            return peer

        def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Frame-Options", "DENY")
            if self.close_connection:
                self.send_header("Connection", "close")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: Dict) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json", {"Cache-Control": "no-store"})

        # ---- routes
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in STATIC:
                name = STATIC[path]
                with open(os.path.join(WEB, name), "rb") as f:
                    body = f.read()
                self._send(200, body, MIME[os.path.splitext(name)[1]], {"Cache-Control": "no-cache"})
            elif path == "/stream":
                self._stream()
            elif path == "/api/community":
                self._json(200, {"items": community.public_items()})
            elif re.fullmatch(r"/episodes/[\w.-]+\.json", path):
                fp = os.path.join(episodes_dir, os.path.basename(path))
                if os.path.isfile(fp):
                    with open(fp, "rb") as f:
                        self._send(200, f.read(), MIME[".json"], {"Cache-Control": "no-cache"})
                else:
                    self._json(404, {"error": "not found"})
            elif path == "/healthz":
                self._json(200, {"ok": True, "viewers": hub.viewers})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            self.close_connection = True                 # we may refuse before reading the body, so never reuse the connection
            if self.path.split("?", 1)[0] != "/api/suggest":
                return self._json(404, {"error": "not found"})
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json(415, {"ok": False, "error": "Send JSON."})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > 4096:
                return self._json(413, {"ok": False, "error": "That message is too big."})
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"ok": False, "error": "Could not read that."})
            if str(data.get("website") or "").strip():         # the hidden trap field: only bots fill it in
                return self._json(200, {"ok": True})
            ok, msg, code = community.submit(data.get("text", ""), data.get("name", ""), self._client_ip())
            self._json(code, {"ok": True} if ok else {"ok": False, "error": msg})

        def _stream(self):
            ip = self._client_ip()
            q = hub.add(ip)
            if q is None:
                self.close_connection = True
                return self._json(503, {"error": "The room is full right now. Try again in a minute."})
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(b"retry: 3000\n\n")
                for chunk in hub.initial():
                    self.wfile.write(chunk)
                self.wfile.flush()
                while True:
                    try:
                        data = q.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    if data is None:
                        break
                    self.wfile.write(data)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                hub.remove(q, ip)
                self.close_connection = True

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError)):
            return                                       # a viewer closed their tab: not worth a stack trace
        super().handle_error(request, client_address)


def serve(bind: str = "0.0.0.0", port: int = 8080, data_dir: str = "data", max_viewers: int = 150,
          profile: str = "live", seed: Optional[int] = None, adaptive: bool = True) -> None:
    os.makedirs(data_dir, exist_ok=True)
    episodes_dir = os.path.join(data_dir, "episodes")
    os.makedirs(episodes_dir, exist_ok=True)
    hub = Hub(data_dir, max_viewers)
    community = Community(data_dir)
    stop = threading.Event()
    threading.Thread(target=programme, args=(hub, stop, profile, seed,
                                             os.path.join(data_dir, "red_brain.json") if adaptive else None),
                     daemon=True).start()
    threading.Thread(target=hud_loop, args=(hub, stop), daemon=True).start()
    httpd = Server((bind, port), make_handler(hub, community, episodes_dir))
    print(f"Cubicle Wars is on the air: http://{bind if bind != '0.0.0.0' else 'localhost'}:{port}/   (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
