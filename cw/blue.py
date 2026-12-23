"""The blue team: three cooperating bots.

  Gatekeeper   watches logins (identity): bursts, sprays, odd hours, new places, new hosts
  Sentinel     watches traffic (network): outbound volume, file-server pulls, beacons, new destinations
  Coordinator  the team lead: fuses everyone's weak signals into incidents and decides what to do

No bot sees ground truth. They learn what "normal" looks like during the warm-up days, then
judge live events against it. Cooperation is "soft": no single signal triggers a response on
its own, but several independent signals about the same people, hosts and addresses add up.
"""
from __future__ import annotations

import heapq
from collections import defaultdict, deque
from typing import Deque, Dict, List, Set, Tuple

from .bus import Bus
from .events import DAY, Action, Alert, AuthEvent, FlowEvent
from .genome import Genome
from .world import INFRA, Office

MB = 1_000_000

LOCK_KINDS = {"cred_success", "off_hours", "geo_anomaly", "new_host", "new_src"}
BLOCK_KINDS = {"spray", "cred_success", "new_src", "exfil_volume", "beacon", "staging", "new_dest"}
ISOLATE_KINDS = {"exfil_volume", "staging", "beacon"}
SOFT_BLOCK = 0.65   # fraction of the full threshold at which a sprayer's IP is blocked on its own


class Bot:
    name = "bot"
    cooldown = 30

    def __init__(self, bus: Bus, office: Office, g: Genome) -> None:
        self.bus, self.office, self.g = bus, office, g
        self.armed = False
        self._last: Dict[tuple, int] = {}

    def emit(self, t, kind, entities, sev, detail, key=None) -> None:
        k = (kind, key if key is not None else tuple(entities))
        last = self._last.get(k)
        if last is not None and t - last < self.cooldown:
            return
        self._last[k] = t
        self.bus.publish("alert", Alert(t, self.name, kind, tuple(entities), round(sev, 2), detail))
        self.bus.say(t, self.name, detail)


# ------------------------------------------------------------------------------------
class Gatekeeper(Bot):
    name = "Gatekeeper"

    def __init__(self, bus, office, g) -> None:
        super().__init__(bus, office, g)
        self.hours: Dict[str, List[int]] = defaultdict(list)
        self.window: Dict[str, Tuple[int, int]] = {}
        self.hosts: Dict[str, Set[str]] = defaultdict(set)
        self.srcs: Dict[str, Set[str]] = defaultdict(set)
        self.geos: Dict[str, Set[str]] = defaultdict(set)
        self.fail_user: Dict[str, Deque[int]] = defaultdict(deque)
        self.ext_fail: Deque[Tuple[int, str, str]] = deque()
        self.maxw = max(g.spray_window, g.sf_window, g.burst_window)
        bus.subscribe("auth", self.on_auth)

    def arm(self, t: int) -> None:
        for u, mins in self.hours.items():
            if len(mins) >= 8:
                # only a couple of days of history: use the full observed span, not percentiles
                self.window[u] = (min(mins), max(mins))
        self.armed = True

    def on_auth(self, ev: AuthEvent) -> None:
        if not self.armed:
            if ev.ok:
                self.hours[ev.user].append(ev.t % DAY)
                self.hosts[ev.user].add(ev.dst)
                self.srcs[ev.user].add(ev.src)
                self.geos[ev.user].add(ev.geo)
            return
        if ev.reason == "locked":
            return
        g, t = self.g, ev.t
        ext = not self.office.is_internal(ev.src)
        who = [("user", ev.user)] + ([("ip", ev.src)] if ext else [])

        if not ev.ok:
            dq = self.fail_user[ev.user]
            dq.append(t)
            while dq and dq[0] <= t - g.burst_window:
                dq.popleft()
            if len(dq) >= g.burst_n:
                self.emit(t, "failed_burst", who, min(0.6, 0.3 + 0.05 * len(dq)),
                          f"{len(dq)} failed logins on {ev.user} within {g.burst_window} min"
                          + (f" from {ev.src}" if ext else ""), key=ev.user)
            if ext:
                self.ext_fail.append((t, ev.src, ev.user))
                while self.ext_fail and self.ext_fail[0][0] <= t - self.maxw:
                    self.ext_fail.popleft()
                w = [(s, u) for (tt, s, u) in self.ext_fail if tt > t - g.spray_window]
                mine = {u for s, u in w if s == ev.src}
                if len(mine) >= g.spray_accounts:
                    self.emit(t, "spray", [("ip", ev.src)], 0.8,
                              f"{ev.src} has failed against {len(mine)} different accounts "
                              f"in {g.spray_window} min: that is a password spray", key=ev.src)
                elif len(w) >= g.dist_n and len({u for _, u in w}) >= g.spray_accounts:
                    ips = sorted({s for s, _ in w})
                    self.emit(t, "dist_spray", [("ip", s) for s in ips[:60]], 0.55,
                              f"{len(w)} failed outside logins across {len({u for _, u in w})} accounts "
                              f"from {len(ips)} different IPs: a distributed spray", key="dist")
            return

        # ---- successful login -------------------------------------------------------
        new_src = ev.src not in self.srcs[ev.user]
        if ext and new_src:
            recent = sum(1 for (tt, s, _) in self.ext_fail if s == ev.src and tt > t - g.sf_window)
            if recent >= g.sf_fails:
                self.emit(t, "cred_success", who, 0.85,
                          f"{ev.user} just logged in from {ev.src} ({ev.geo}) after {recent} failures "
                          f"from that same address: likely a stolen password", key=ev.user)
        if new_src:
            self.emit(t, "new_src", who, 0.25,
                      f"{ev.user} logged in from {ev.src}, a source never seen for them", key=ev.user)
            self.srcs[ev.user].add(ev.src)
        if ev.geo not in self.geos[ev.user]:
            self.emit(t, "geo_anomaly", who, 0.45,
                      f"{ev.user} logged in from {ev.geo}, a country never seen for them", key=ev.user)
            self.geos[ev.user].add(ev.geo)
        if ev.dst not in self.hosts[ev.user]:
            self.emit(t, "new_host", who, 0.3,
                      f"{ev.user} logged into {ev.dst} for the first time", key=(ev.user, ev.dst))
            self.hosts[ev.user].add(ev.dst)
        win = self.window.get(ev.user)
        if win:
            m = t % DAY
            if m < win[0] - g.offhours_margin or m > win[1] + g.offhours_margin:
                h, mm = divmod(m, 60)
                self.emit(t, "off_hours", who, 0.35,
                          f"{ev.user} logged into {ev.dst} at {h:02d}:{mm:02d}, well outside their usual hours",
                          key=ev.user)


# ------------------------------------------------------------------------------------
class Sentinel(Bot):
    name = "Sentinel"

    def __init__(self, bus, office, g) -> None:
        super().__init__(bus, office, g)
        self.buckets: Dict[tuple, Dict[int, float]] = defaultdict(lambda: defaultdict(float))
        self.base: Dict[tuple, Tuple[float, float, float]] = {}
        self.baseline_dests: Set[str] = set()
        self.known: Set[str] = set()
        self.win: Dict[tuple, Deque[Tuple[int, int, str]]] = {}
        self.wsum: Dict[tuple, float] = defaultdict(float)
        self.contacts: Dict[tuple, Deque[int]] = defaultdict(lambda: deque(maxlen=24))
        bus.subscribe("flow", self.on_flow)

    def arm(self, t: int) -> None:
        for key, bk in self.buckets.items():
            xs = list(bk.values())
            mean = sum(xs) / len(xs)
            std = (sum((x - mean) ** 2 for x in xs) / len(xs)) ** 0.5
            self.base[key] = (mean, std, max(xs))
        self.baseline_dests = set(self.known)
        self.armed = True

    def _thr(self, key: tuple) -> float:
        g = self.g
        floor = (g.vol_floor_mb if key[0] == "ext" else g.stage_floor_mb) * MB
        b = self.base.get(key)
        if not b:
            return floor
        mean, std, mx = b
        thr = max(floor, mean + g.vol_z * std)
        if key[0] == "pair":
            thr = max(thr, 1.25 * mx)       # recurring jobs like the nightly backup
        return thr

    def on_flow(self, ev: FlowEvent) -> None:
        ext = not self.office.is_internal(ev.dst)
        if ext:
            key = ("ext", ev.src)
        elif ev.src == "fs-01":
            key = ("pair", ev.src, ev.dst)
        else:
            key = None
        if not self.armed:
            if key:
                self.buckets[key][ev.t // 30] += ev.nbytes
            if ext:
                self.known.add(ev.dst)
            return
        t = ev.t
        if ext and ev.dst not in self.known:
            self.known.add(ev.dst)
            self.emit(t, "new_dest", [("host", ev.src), ("ext", ev.dst)], 0.15,
                      f"{ev.src} contacted {ev.dst}, a destination nobody here has talked to before",
                      key=ev.dst)
        if ext and ev.nbytes < 64_000:
            self._beacon_check(ev)
        if key:
            self._volume_check(key, ev)

    def _beacon_check(self, ev: FlowEvent) -> None:
        g = self.g
        if ev.dst in self.baseline_dests:
            return
        c = self.contacts[(ev.src, ev.dst)]
        c.append(ev.t)
        if len(c) < g.beacon_min:
            return
        ts = list(c)[-g.beacon_min:]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        mean = sum(gaps) / len(gaps)
        if mean < 1:
            return
        std = (sum((x - mean) ** 2 for x in gaps) / len(gaps)) ** 0.5
        if std / mean < g.beacon_cv:
            self.emit(ev.t, "beacon", [("host", ev.src), ("ext", ev.dst)], 0.6,
                      f"{ev.src} phones {ev.dst} about every {mean:.0f} min, far too regular to be a person",
                      key=(ev.src, ev.dst))

    def _volume_check(self, key: tuple, ev: FlowEvent) -> None:
        dq = self.win.setdefault(key, deque())
        dq.append((ev.t, ev.nbytes, ev.dst))
        self.wsum[key] += ev.nbytes
        while dq and dq[0][0] <= ev.t - 30:
            self.wsum[key] -= dq.popleft()[1]
        total, thr = self.wsum[key], self._thr(key)
        if total < thr:
            return
        over = min(1.0, (total / thr - 1) / 3)
        if key[0] == "ext":
            per: Dict[str, float] = defaultdict(float)
            for _, n, d in dq:
                per[d] += n
            top = max(per, key=per.get)
            norm = self.base.get(key, (0, 0, 0))[0] / MB
            self.emit(ev.t, "exfil_volume", [("host", key[1]), ("ext", top)], 0.5 + 0.4 * over,
                      f"{key[1]} sent {total / MB:.0f} MB outside in 30 min (its norm is ~{norm:.0f}), "
                      f"mostly to {top}", key=key[1])
        else:
            ws = key[2]
            self.emit(ev.t, "staging", [("host", ws)], 0.6 + 0.3 * over,
                      f"{ws} pulled {total / MB:.0f} MB from fs-01 in 30 min, far above its usual", key=ws)


# ------------------------------------------------------------------------------------
class Coordinator(Bot):
    name = "Coordinator"
    cooldown = 0

    def __init__(self, bus, office, g, sentinel: Sentinel) -> None:
        super().__init__(bus, office, g)
        self.sentinel = sentinel
        self.alerts: List[Alert] = []
        self.links: Dict[tuple, int] = {}
        self.timers: List[Tuple[int, str, str]] = []
        self.announced: Set[tuple] = set()
        bus.subscribe("alert", self.on_alert)
        bus.subscribe("auth", self.on_auth)

    def arm(self, t: int) -> None:
        self.armed = True
        self.bus.say(t, self.name, "Baselines learned. Watching the office.")

    # who is connected to whom: users <-> their workstations <-> outside IPs they logged in from
    def on_auth(self, ev: AuthEvent) -> None:
        if not ev.ok:
            return
        u = ("user", ev.user)
        if not self.office.is_internal(ev.src):
            self.links[(u, ("ip", ev.src))] = ev.t
        for h in (ev.src, ev.dst):
            if h in self.office.hosts and h not in INFRA:
                self.links[(u, ("host", h))] = ev.t

    def on_alert(self, a: Alert) -> None:
        if not self.armed:
            return
        self.alerts.append(a)
        self._evaluate(a.t)

    def _evaluate(self, t: int) -> None:
        g = self.g
        horizon = 4 * g.half_life
        self.alerts = [a for a in self.alerts if t - a.t <= horizon]
        if not self.alerts:
            return
        parent: Dict[tuple, tuple] = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb

        seen = set()
        for a in self.alerts:
            first = a.entities[0]
            find(first)
            seen.add(first)
            for e in a.entities[1:]:
                union(first, e)
                seen.add(e)
        self.links = {k: lt for k, lt in self.links.items() if t - lt <= DAY}
        for (x, y), lt in self.links.items():          # one hop only, so hubs can't glue the office together
            if x in seen or y in seen:
                union(x, y)

        clusters: Dict[tuple, List[Alert]] = defaultdict(list)
        for a in self.alerts:
            clusters[find(a.entities[0])].append(a)

        for root, alerts in clusters.items():
            by_kind: Dict[str, float] = {}
            sources = set()
            for a in alerts:
                s = a.severity * 0.5 ** ((t - a.t) / g.half_life)
                by_kind[a.kind] = max(by_kind.get(a.kind, 0.0), s)
                sources.add(a.source)
            score = sum(by_kind.values()) * (1 + g.coop_bonus * (len(sources) - 1))
            if score >= g.contain:
                self._respond(t, alerts, score, by_kind)
            elif score >= SOFT_BLOCK * g.contain and any(a.kind == "spray" for a in alerts):
                # a single outside address failing against many accounts costs nothing to block
                why = f"password spray, incident score {score:.2f}"
                for a in alerts:
                    if a.kind == "spray":
                        for kind, val in a.entities:
                            if kind == "ip":
                                self._act(t, "block_ip", val, why)
            elif score >= 0.6 * g.contain and root not in self.announced:
                self.announced.add(root)
                label = ", ".join(sorted({e[1] for a in alerts for e in a.entities[:2]})[:3])
                n = len(by_kind)
                self.bus.say(t, self.name,
                             f"Keeping an eye on {label}: {n} weak signal{'s' if n != 1 else ''} "
                             f"({', '.join(sorted(by_kind))}), score {score:.2f} of {g.contain:.2f}.")

    def _respond(self, t: int, alerts: List[Alert], score: float, by_kind: Dict[str, float]) -> None:
        g, o = self.g, self.office
        users: Set[str] = set()
        blocks: Set[str] = set()
        isolates: Set[str] = set()
        for a in alerts:
            for kind, val in a.entities:
                if a.kind in LOCK_KINDS and kind == "user":
                    users.add(val)
                if a.kind in BLOCK_KINDS and kind in ("ip", "ext") and val not in self.sentinel.baseline_dests:
                    blocks.add(val)
                if (a.kind in ISOLATE_KINDS and kind == "host" and a.severity >= g.isolate_min_sev
                        and val not in INFRA):
                    isolates.add(val)
        for h in isolates:
            owner = o.owner_of(h)
            if owner:
                users.add(owner)
        why = f"incident score {score:.2f} ({', '.join(sorted(by_kind))})"
        for u in sorted(users):
            self._act(t, "lock_account", u, why)
        for h in sorted(isolates):
            self._act(t, "isolate_host", h, why)
        for ip in sorted(blocks)[:6]:
            self._act(t, "block_ip", ip, why)

    def _act(self, t: int, kind: str, target: str, why: str) -> None:
        act = Action(t, self.name, kind, target, why)
        if not self.office.apply(act):
            return
        self.bus.publish("action", act)
        verb = {"lock_account": "Locking account", "isolate_host": "Isolating host",
                "block_ip": "Blocking address"}[kind]
        self.bus.say(t, self.name, f"{verb} {target}: {why}.")
        if kind == "lock_account":
            heapq.heappush(self.timers, (t + self.g.lock_minutes, "unlock", target))
        elif kind == "isolate_host":
            heapq.heappush(self.timers, (t + self.g.isolate_minutes, "lift", target))

    def tick(self, t: int) -> None:
        while self.timers and self.timers[0][0] <= t:
            _, what, target = heapq.heappop(self.timers)
            if what == "unlock":
                self.office.unlock(t, target)
            else:
                self.office.lift_isolation(t, target)


class Team:
    def __init__(self, bus: Bus, office: Office, genome: Genome) -> None:
        self.genome = genome
        self.gatekeeper = Gatekeeper(bus, office, genome)
        self.sentinel = Sentinel(bus, office, genome)
        self.coordinator = Coordinator(bus, office, genome, self.sentinel)

    def arm(self, t: int) -> None:
        for b in (self.gatekeeper, self.sentinel, self.coordinator):
            b.arm(t)

    def tick(self, t: int) -> None:
        self.coordinator.tick(t)
