"""The Director turns a simulated round into a watchable show.

It runs the simulation, decides how fast time should pass (time-lapse through boring stretches, slow
motion when something is happening) and emits compact "frames" of events that the web page animates.

The same code feeds the live broadcast (sleeping between frames) and the Reel recorder (not sleeping,
just stamping each frame with the virtual time it would have been shown).

Events (arrays, first item is the type):
  ["a", user, src, dst, status, geo, bad]   login. status: 1 ok, 0 wrong password, 2 locked out
  ["f", src, dst, nbytes, bad]              traffic
  ["al", source, kind, sev, detail, ents]   an alert from Gatekeeper or Sentinel
  ["ac", kind, target]                      the Coordinator acted
  ["lk"|"ul", user]  ["is"|"ui", host]  ["bk", target]   lock/unlock, isolate/restore, block
  ["x", kind, name]                         ground truth: this user/host/address is the attacker's
  ["r", text]                               ground truth: what the attacker is doing
  ["c", text]                               the Coordinator says something
  ["s", mb]                                 megabytes stolen so far
"""
from __future__ import annotations

import time
from collections import deque
from typing import Callable, Dict, List, Optional

from ..events import DAY, clock
from ..sim import Round
from . import story

# mps = simulated minutes per real second. quiet: nothing going on, watch: the attacker is active but
# nothing new is happening, action: something just happened.  max_rt caps one episode's length.
PROFILES = {
    "live": dict(quiet_mps=90.0, watch_mps=24.0, action_mps=6.0, frame_s=0.1, lead_in=90, tail=45,
                 hold=14.0, max_rt=170.0),
    "reel": dict(quiet_mps=160.0, watch_mps=45.0, action_mps=11.0, frame_s=0.1, lead_in=75, tail=40,
                 hold=0.0, max_rt=60.0),
}

TICKER_MIN_SEV = 0.5


class EpisodeRunner:
    def __init__(self, red: str, blue: str, seed, number: int = 1, profile: str = "live",
                 speed: float = 1.0, params=None, note: str = "") -> None:
        self.p = dict(PROFILES[profile])
        for k in ("quiet_mps", "watch_mps", "action_mps"):
            self.p[k] *= speed
        self.number = number
        self.round = Round(red, blue, seed, params=params)
        self.note = note
        self.lock = __import__("threading").RLock()
        self.buf: List[list] = []
        self.ticker: deque = deque(maxlen=14)
        self.rt = 0.0
        self.streaming = False
        self.last_interest = -10 ** 9
        self._flow_ctr = 0
        self._chat_i = 0
        self._red_i = 0
        self._exfil = -1
        self._prev = {k: set() for k in ("locked", "isolated", "blocked", "user", "host", "ext")}
        self.finished = False
        self.result: Optional[Dict] = None
        self.mps = self.p["quiet_mps"]
        b = self.round.bus
        b.subscribe("auth", self._on_auth)
        b.subscribe("flow", self._on_flow)
        b.subscribe("alert", self._on_alert)
        b.subscribe("action", self._on_action)

    # ---- helpers ----------------------------------------------------------------
    @property
    def base(self) -> int:
        return self.round.base

    def rel(self, t: int) -> int:
        return t - self.base

    def _bad_auth(self, ev) -> int:
        tr = self.round.truth
        return int(ev.src in tr.ext or (ev.user in tr.compromised and tr.start_t is not None and ev.t >= tr.start_t))

    # ---- bus subscribers (only active while streaming) --------------------------------------
    def _on_auth(self, ev) -> None:
        if not self.streaming:
            return
        st = 1 if ev.ok else (2 if ev.reason == "locked" else 0)
        self.buf.append(["a", ev.user, ev.src, ev.dst, st, ev.geo, self._bad_auth(ev)])

    def _on_flow(self, ev) -> None:
        if not self.streaming:
            return
        tr = self.round.truth
        red = self.round.red
        bad = int(ev.src in tr.ext or ev.dst in tr.ext or
                  (ev.src == "fs-01" and ev.dst in tr.hosts and red is not None
                   and red.phase == "xfil" and not red.done))
        if not bad and ev.nbytes < 1_000_000 and self.mps > 40:
            self._flow_ctr += 1
            if self._flow_ctr % 8:
                return                                  # thin out chatter while time-lapsing
        self.buf.append(["f", ev.src, ev.dst, ev.nbytes, bad])

    def _on_alert(self, a) -> None:
        if not self.streaming:
            return
        ents = [[k, v] for k, v in a.entities[:2]]
        self.buf.append(["al", a.source, a.kind, a.severity, a.detail, ents])
        if a.severity >= TICKER_MIN_SEV:
            self.last_interest = self.round.t
            self._tick(self.rel(a.t), a.source, a.detail, "alert")

    def _on_action(self, a) -> None:
        if not self.streaming:
            return
        self.last_interest = self.round.t
        self.buf.append(["ac", a.kind, a.target])

    def _tick(self, rel_t: int, who: str, text: str, tag: str) -> None:
        self.ticker.append({"t": rel_t, "who": who, "text": text, "tag": tag})

    # ---- state diffs (locks, truth, chat, score) ------------------------------------------
    def _baseline(self) -> None:
        o, tr = self.round.office, self.round.truth
        self._prev["locked"], self._prev["isolated"] = set(o.locked), set(o.isolated)
        self._prev["blocked"] = set(o.blocked)
        self._prev["user"], self._prev["host"], self._prev["ext"] = set(tr.compromised), set(tr.hosts), set(tr.ext)
        self._chat_i = len(self.round.bus.chat)
        self._red_i = len(self.round.red.log) if self.round.red else 0

    def _diffs(self) -> None:
        r = self.round
        o, tr = r.office, r.truth
        cur = {"locked": set(o.locked), "isolated": set(o.isolated), "blocked": set(o.blocked)}
        for name, on, off in (("locked", "lk", "ul"), ("isolated", "is", "ui")):
            for x in sorted(cur[name] - self._prev[name]):
                self.buf.append([on, x])
            for x in sorted(self._prev[name] - cur[name]):
                self.buf.append([off, x])
        for x in sorted(cur["blocked"] - self._prev["blocked"]):
            self.buf.append(["bk", x])
        for k, s in (("locked", cur["locked"]), ("isolated", cur["isolated"]), ("blocked", cur["blocked"])):
            self._prev[k] = s
        for kind, now in (("user", tr.compromised), ("host", tr.hosts), ("ext", tr.ext)):
            for x in sorted(set(now) - self._prev[kind]):
                self.buf.append(["x", kind, x])
            self._prev[kind] = set(now)
        chat = r.bus.chat
        while self._chat_i < len(chat):
            t, who, text = chat[self._chat_i]
            self._chat_i += 1
            if who == "Coordinator":
                self.buf.append(["c", text])
                self._tick(self.rel(t), who, text, "blue")
        if r.red:
            log = r.red.log
            while self._red_i < len(log):
                t, text = log[self._red_i]
                self._red_i += 1
                self.last_interest = r.t
                self.buf.append(["r", text])
                self._tick(self.rel(t), "ATTACKER", text, "red")
            mb = int(r.red.exfil / 1e6)
            if mb != self._exfil:
                self._exfil = mb
                self.buf.append(["s", mb])

    # ---- messages -------------------------------------------------------------------------
    def snapshot(self) -> Dict:
        with self.lock:
            r = self.round
            tr = r.truth
            return {
                "t": self.rel(r.t), "locked": sorted(r.office.locked), "isolated": sorted(r.office.isolated),
                "blocked": sorted(r.office.blocked),
                "comp": {"user": sorted(tr.compromised), "host": sorted(tr.hosts), "ext": sorted(tr.ext)},
                "exfil": max(0, self._exfil), "ticker": list(self.ticker), "mps": round(self.mps, 1),
            }

    def start_message(self) -> Dict:
        r = self.round
        ri, bi = story.red_info(r.red_name), story.blue_info(r.genome.name)
        if self.note:
            ri = {**ri, "blurb": f"{ri['blurb']}. {self.note}"}
        users = [{"name": u.name, "role": u.role, "ws": u.ws, "remote": u.remote, "start": u.start,
                  "end": u.end, "admin": u.admin} for u in r.office.users.values()]
        return {"k": "start", "ep": self.number, "seed": r.seed, "goal": int(r.red.goal / 1e6) if r.red else 0,
                "red": {"id": r.red_name, **ri}, "blue": {"id": r.genome.name, **bi},
                "users": users, "snap": self.snapshot()}

    def _end_message(self, res: Dict) -> Dict:
        head, tail = story.result_line(res["outcome"])
        log = [[clock(t, self.base), txt] for t, txt in res["red_log"]]
        if len(log) > 7:
            log = log[:3] + log[-4:]
        return {"k": "end", "rt": round(self.rt, 3), "head": head, "tail": tail, "outcome": res["outcome"],
                "red": {"id": res["red"], **story.red_info(res["red"])},
                "blue": {"id": res["blue"], **story.blue_info(res["blue"])},
                "score": res["blue_score"], "stolen": res["exfil_mb"], "goal": res["goal_mb"],
                "mttd": res["mttd"], "mttc": res["mttc"], "wrong": res["false_actions"],
                "collateral": res["collateral_min"], "moments": log, "hold": self.p["hold"]}

    # ---- pacing ---------------------------------------------------------------------------
    def _speed(self) -> float:
        r, red = self.round, self.round.red
        if r.t - self.last_interest < 15 or (red is not None and red.done and red.finished_at is not None
                                              and r.t < red.finished_at + 30):
            return self.p["action_mps"]
        if red is not None and r.t >= red.start and not red.done:
            return self.p["watch_mps"]
        return self.p["quiet_mps"]

    def _natural_stop(self) -> bool:
        r, red = self.round, self.round.red
        if red is None:
            return self.rt > 20
        return bool(red.done and red.finished_at is not None and r.t >= red.finished_at + self.p["tail"])

    # ---- the show -------------------------------------------------------------------------
    def run(self, emit: Callable[[Dict], None], sleep: Callable[[float], None] = time.sleep,
            should_stop: Optional[Callable[[], bool]] = None) -> Dict:
        r = self.round
        first = (r.red.start - self.p["lead_in"]) if r.red else r.base
        with self.lock:
            r.run_until(max(r.base, first))
            self._baseline()
            self.streaming = True
        emit(self.start_message())
        acc = 0.0
        stopped = False
        while True:
            with self.lock:
                if should_stop and should_stop():
                    stopped = True
                    break
                if r.finished or self._natural_stop() or self.rt >= self.p["max_rt"]:
                    break
                self.mps = self._speed()
                dt = 1.0 / self.mps
                r.step()
                self._diffs()
                self.rt += dt
                acc += dt
                frame = None
                if acc >= self.p["frame_s"]:
                    frame = {"k": "f", "rt": round(self.rt, 3), "t": self.rel(r.t - 1),
                             "mps": round(self.mps, 1), "ev": self.buf}
                    self.buf = []
                    wait, acc = acc, 0.0
            if frame is not None:
                emit(frame)
                sleep(wait)
        with self.lock:
            skipped = False
            if not stopped and not (r.finished or self._natural_stop()):
                # out of screen time: play out the rest of the day off-camera so the result is real
                skipped = True
                self.buf.append(["ff", self.rel(r.t)])
                self.streaming = False
                while not (r.finished or self._natural_stop()):
                    r.step()
                self._diffs()
                self.buf.append(["s", int(r.red.exfil / 1e6)] if r.red else ["s", 0])
            frame = {"k": "f", "rt": round(self.rt, 3), "t": self.rel(r.t), "mps": round(self.mps, 1),
                     "ev": self.buf, "skipped": skipped}
            self.buf = []
            self.streaming = False
            self.result = r.finish(r.t)
            self.finished = True
        if stopped:
            return self.result
        emit(frame)
        end = self._end_message(self.result)
        emit(end)
        return self.result


def record_episode(red: str, blue: str, seed, number: int = 1, profile: str = "reel",
                   fit_seconds: Optional[float] = None, params=None, note: str = "") -> Dict:
    """Run a whole episode without waiting and return everything the page needs to replay it.

    With `fit_seconds`, the episode is re-run at a different overall speed so it lasts roughly that long
    (a stretch of 0.4x-2.5x, so short fights get slowed down and long ones sped up).
    """
    def once(speed: float) -> Dict:
        runner = EpisodeRunner(red, blue, seed, number, profile, speed, params, note)
        out: Dict = {"start": None, "frames": [], "end": None}

        def emit(msg: Dict) -> None:
            if msg["k"] == "start":
                out["start"] = msg
            elif msg["k"] == "f":
                out["frames"].append(msg)
            else:
                out["end"] = msg

        runner.run(emit, sleep=lambda s: None)
        out["duration"] = out["end"]["rt"]
        out["speed"] = speed
        out["result"] = {k: runner.result[k] for k in (
            "red", "blue", "seed", "outcome", "exfil_mb", "goal_mb", "blue_score", "mttd", "mttc",
            "false_actions", "collateral_min")}
        return out

    ep = once(1.0)
    if fit_seconds and ep["duration"] > 0:
        speed = min(2.5, max(0.4, ep["duration"] / fit_seconds))
        if abs(speed - 1.0) > 0.05:
            ep = once(speed)
    return ep
