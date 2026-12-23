"""The Intruder: the red-team bot and its playbooks.

Playbooks:
  brute    noisy: hammers one account from one IP, then grabs data quickly
  spray    patient: tries a few top passwords across everyone from one IP, then moves slowly
  ghost    distributed spray from a pool of US-looking IPs, works in business hours, jittery and small
  insider  a real employee with valid access who copies data out after hours

The Intruder only ever acts through `Office.login` / `Office.send`, exactly like anyone else,
so defenders see it only through the logs it leaves behind. `Truth` is the referee's private
answer key; the blue team never reads it.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import List, Optional, Set, Tuple

from .events import DAY
from .world import FOREIGN_GEOS, OFFICE_GEO, Office, User

MB = 1_000_000
DICT_SIZE = 200


class Truth:
    """Ground truth that only the referee reads."""

    def __init__(self) -> None:
        self.ext: Set[str] = set()
        self.compromised: Set[str] = set()
        self.hosts: Set[str] = set()
        self.targeted: Set[str] = set()
        self.start_t: Optional[int] = None

    def related(self, ent: Tuple[str, str]) -> bool:
        kind, v = ent
        if kind in ("ip", "ext"):
            return v in self.ext
        if kind == "user":
            return v in self.compromised or v in self.targeted
        if kind == "host":
            return v in self.hosts
        return False


@dataclass(frozen=True)
class RedParams:
    kind: str                         # brute | spray | insider
    label: str
    start_range: Tuple[int, int]      # minute-of-day window the attack starts in
    guess_rate: float = 3.0           # brute: guesses per minute
    spray_gap: float = 1.0            # spray: minutes between attempts
    spray_depth: int = 10             # spray: how many top passwords to try
    ip_pool: int = 0                  # spray: rotate across this many IPs (0 = single IP)
    geo: Optional[str] = None         # None = a random foreign country
    dwell: Tuple[int, int] = (5, 15)  # minutes between getting in and starting collection
    chunk_mb: float = 40.0
    cycle: float = 10.0               # minutes between exfil chunks
    jitter: float = 0.2               # 0 = clockwork, 1 = very irregular
    beacon_every: float = 5.0         # minutes between C2 check-ins (0 = none)
    beacon_jitter: float = 0.05
    rotations: int = 1                # how many times it can switch IP / drop server when blocked
    goal_mb: float = 600.0


PRESETS = {
    "brute": RedParams("brute", "brute", (30, 900), guess_rate=3.0, chunk_mb=80, cycle=8, jitter=0.1,
                       beacon_every=5, beacon_jitter=0.05),
    "spray": RedParams("spray", "spray", (60, 150), spray_gap=1.0, dwell=(30, 90), chunk_mb=25,
                       cycle=10, jitter=0.4, beacon_every=7, beacon_jitter=0.3),
    "ghost": RedParams("spray", "ghost", (420, 600), spray_gap=1.5, ip_pool=50, geo=OFFICE_GEO,
                       dwell=(60, 150), chunk_mb=9, cycle=10, jitter=0.6, beacon_every=11,
                       beacon_jitter=0.6, rotations=3),
    "insider": RedParams("insider", "insider", (1140, 1260), chunk_mb=45, cycle=10, jitter=0.3,
                         beacon_every=0, rotations=1),
}


class Intruder:
    def __init__(self, office: Office, truth: Truth, rng: random.Random, params: RedParams,
                 day_base: int, insider: Optional[User] = None) -> None:
        self.o, self.truth, self.rng, self.p = office, truth, rng, params
        self.start = day_base + rng.randint(*params.start_range)
        self.goal = params.goal_mb * MB
        self.insider = insider
        self.log: List[Tuple[int, str]] = []
        self.done = False
        self.outcome = "pending"          # exfil | contained | failed | pending
        self.contained_at: Optional[int] = None
        self.finished_at: Optional[int] = None
        self.compromised_at: Optional[int] = None
        self.exfil = 0.0
        self.phase = "init"
        self.next_t = self.start
        self.rot_left = params.rotations
        self.geo = params.geo or rng.choice(FOREIGN_GEOS)
        self.carry = 0.0
        self.cur_ip = ""
        self.pool: List[str] = []
        self.target: Optional[User] = None
        self.queue: List[Tuple[int, User]] = []
        self.qi = 0
        self.guess_i = 0
        self.user: Optional[User] = None
        self.ws = ""
        self.drop = ""
        self.session = 0
        self.beacon_next: Optional[float] = None
        truth.start_t = self.start

    # ---- plumbing ------------------------------------------------------------
    def _say(self, t: int, text: str) -> None:
        self.log.append((t, text))

    def _new_ip(self) -> str:
        ip = f"203.0.113.{self.rng.randint(2, 250)}"
        self.truth.ext.add(ip)
        return ip

    def _new_drop(self) -> str:
        if self.p.kind == "insider":
            d = f"files-{self.rng.randint(1000, 9999)}.personal-cloud.example"
        else:
            d = f"198.51.100.{self.rng.randint(2, 250)}"
        self.truth.ext.add(d)
        return d

    def _end(self, t: int, outcome: str, why: str) -> None:
        self.done, self.outcome, self.finished_at = True, outcome, t
        if outcome == "contained":
            self.contained_at = t
        self._say(t, why)

    # ---- the state machine -----------------------------------------------------
    def step(self, t: int) -> None:
        if self.done or t < self.start:
            return
        if self.beacon_next is not None and t >= self.beacon_next:
            self._beacon(t)
            if self.done:
                return
        if t < self.next_t:
            return
        getattr(self, "_ph_" + self.phase)(t)

    def _ph_init(self, t: int) -> None:
        p, rng = self.p, self.rng
        if p.kind == "insider":
            u = self.insider
            assert u is not None
            self.user, self.ws = u, u.ws
            self.truth.compromised.add(u.name)
            self.truth.hosts.add(u.ws)
            self.drop = self._new_drop()
            self.session = t
            self._say(t, f"insider {u.name} ({u.role}) stays late and decides to take the data along")
            self.phase = "collect_login"
            return
        if p.kind == "brute":
            weak = self.o.weak_users()
            hard = [u for u in weak if u.pw_rank and u.pw_rank > 10] or weak
            self.target = rng.choice(hard)
            self.truth.targeted.add(self.target.name)
            self.cur_ip = self._new_ip()
            self._say(t, f"brute force against {self.target.name} from {self.cur_ip} ({self.geo})")
            self.phase = "guess"
        else:
            users = list(self.o.users.values())
            for k in range(1, p.spray_depth + 1):
                rng.shuffle(users)
                self.queue += [(k, u) for u in users]
            for u in users:
                self.truth.targeted.add(u.name)
            if p.ip_pool:
                self.pool = [self._new_ip() for _ in range(p.ip_pool)]
                self._say(t, f"password spray across {len(users)} accounts through a pool of "
                             f"{p.ip_pool} IPs ({self.geo}-looking)")
            else:
                self.cur_ip = self._new_ip()
                self._say(t, f"password spray across {len(users)} accounts from {self.cur_ip} ({self.geo})")
            self.phase = "spray"

    def _ph_guess(self, t: int) -> None:
        self.carry += self.p.guess_rate
        n = int(self.carry)
        self.carry -= n
        for _ in range(n):
            self.guess_i += 1
            ok = self.target.pw_rank == self.guess_i
            res = self.o.login(t, self.target.name, self.cur_ip, "vpn-gw", ok, self.geo)
            if res == "ok":
                return self._compromised(t, self.target, self.cur_ip)
            if res == "blocked":
                return self._ip_blocked(t)
            if res == "locked":
                return self._end(t, "contained", f"{self.target.name} got locked; no other target in reach")
            if self.guess_i >= DICT_SIZE:
                return self._end(t, "failed", "dictionary exhausted without a hit")

    def _ph_spray(self, t: int) -> None:
        self.carry += 1.0 / self.p.spray_gap
        n = int(self.carry)
        self.carry -= n
        for _ in range(n):
            if self.qi >= len(self.queue):
                return self._end(t, "failed", "spray finished with no valid password")
            k, u = self.queue[self.qi]
            self.qi += 1
            ip = self.rng.choice(self.pool) if self.pool else self.cur_ip
            res = self.o.login(t, u.name, ip, "vpn-gw", u.pw_rank == k, self.geo)
            if res == "ok":
                return self._compromised(t, u, ip)
            if res == "blocked":
                if self.pool:
                    self._pool_ip_blocked(t, ip)
                    if self.done:
                        return
                else:
                    return self._ip_blocked(t)

    def _pool_ip_blocked(self, t: int, ip: str) -> None:
        self.pool = [x for x in self.pool if x != ip]
        if self.rot_left > 0 and self.pool:
            self.rot_left -= 1
            self.pool.append(self._new_ip())
        if not self.pool:
            self._end(t, "contained", "every IP in the spray pool got blocked")

    def _ip_blocked(self, t: int) -> None:
        if self.rot_left > 0:
            self.rot_left -= 1
            self.cur_ip = self._new_ip()
            self.next_t = t + 20
            self._say(t, f"IP blocked; waiting, then rotating to {self.cur_ip}")
        else:
            self._end(t, "contained", "IP blocked and no spare infrastructure left")

    def _compromised(self, t: int, user: User, ip: str) -> None:
        self.truth.compromised.add(user.name)
        self.truth.hosts.add(user.ws)
        self.user, self.ws, self.session, self.compromised_at = user, user.ws, t, t
        self.cur_ip = ip
        self.drop = self._new_drop()
        self._say(t, f"VALID LOGIN: {user.name} (password #{user.pw_rank}) via {ip}")
        self.phase = "foothold"
        self.next_t = t + self.rng.randint(2, 6)

    def _ph_foothold(self, t: int) -> None:
        res = self.o.login(t, self.user.name, "vpn-gw", self.ws, True, OFFICE_GEO)
        if res != "ok":
            return self._end(t, "contained", f"lost access before reaching {self.ws}")
        self._say(t, f"landed on {self.ws}")
        self.phase = "collect_login"
        self.next_t = t + self.rng.randint(*self.p.dwell)
        if self.p.beacon_every:
            self.beacon_next = t + 1

    def _ph_collect_login(self, t: int) -> None:
        if self.p.kind == "insider":
            if self.p.beacon_every:
                self.beacon_next = t + 1
        res = self.o.login(t, self.user.name, self.ws, "fs-01", True, OFFICE_GEO)
        if res != "ok":
            return self._end(t, "contained", "locked out before collection started")
        self._say(t, f"opened the file server as {self.user.name}; collecting")
        self.phase = "xfil"
        self.next_t = t + 1

    def _ph_xfil(self, t: int) -> None:
        if not self.o.session_alive(self.user.name, self.session):
            return self._end(t, "contained", f"{self.user.name}'s session was killed mid-theft")
        p = self.p
        chunk = min(p.chunk_mb * MB * (1 + p.jitter * self.rng.uniform(-1, 1)), self.goal - self.exfil)
        r1 = self.o.send(t, "fs-01", self.ws, chunk)
        if r1 == "blocked":
            return self._end(t, "contained", f"{self.ws} was cut off from the file server")
        r2 = self.o.send(t, self.ws, self.drop, chunk)
        if r2 == "blocked":
            return self._drop_blocked(t)
        self.exfil += chunk
        if self.exfil >= self.goal - 1:
            return self._end(t, "exfil", f"exfiltrated {self.exfil / MB:.0f} MB. Mission complete")
        self.next_t = t + max(1.0, p.cycle * (1 + p.jitter * self.rng.uniform(-1, 1)))

    def _beacon(self, t: int) -> None:
        p = self.p
        r = self.o.send(t, self.ws, self.drop, 2000 + self.rng.randint(0, 3000))
        if r == "blocked":
            self._drop_blocked(t)
            if self.done:
                return
        self.beacon_next = t + max(1.0, p.beacon_every * (1 + p.beacon_jitter * self.rng.uniform(-1, 1)))

    def _drop_blocked(self, t: int) -> None:
        if self.rot_left > 0:
            self.rot_left -= 1
            self.drop = self._new_drop()
            self.next_t = max(self.next_t, t + 12)
            self._say(t, f"drop server blocked; switching to {self.drop}")
        else:
            self._end(t, "contained", "drop server blocked and no spare left")


def make(name: str, office: Office, truth: Truth, rng: random.Random, day_base: int,
         params: Optional[RedParams] = None) -> Optional[Intruder]:
    """Build an Intruder from a preset name ("none" = a quiet day with no attacker).

    `params` replaces the preset's settings (used by the adaptive attacker)."""
    if name == "none":
        return None
    params = params or PRESETS[name]
    insider = None
    if params.kind == "insider":
        finance = [u for u in office.users.values() if u.role == "finance" and not u.remote]
        insider = rng.choice(finance or list(office.users.values()))
    return Intruder(office, truth, rng, params, day_base, insider)
