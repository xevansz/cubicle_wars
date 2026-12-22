"""The virtual office: people, hosts, and the rules of the network.

This office deliberately has NO automatic account lockout and no firewall rules of its
own. Anything that stops an attacker has to come from the blue team's decisions.

All addresses use documentation ranges (RFC 5737) so nothing here can touch a real network:
  192.0.2.0/24     employees' home / hotel IPs
  203.0.113.0/24   attacker infrastructure
  198.51.100.0/24  attacker drop servers
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

from .bus import Bus
from .events import Action, AuthEvent, FlowEvent

INFRA = ("vpn-gw", "fs-01", "web-01", "mail-01", "dc-01", "backup-01")
KNOWN_EXT = ("cdn.updates.example", "cloudsync.example", "mail-relay.example")
SITES = tuple(f"site{i:02d}.example" for i in range(60))
OFFICE_GEO = "US-TX"
TRAVEL_GEOS = ("US-CA", "US-NY", "MX", "CA", "GB")
FOREIGN_GEOS = ("RU", "CN", "BR", "NG", "VN")

NAMES = [
    "avery", "blake", "casey", "devon", "elliot", "finley", "gray", "harper", "indigo", "jules",
    "kai", "logan", "morgan", "nico", "oakley", "parker", "quinn", "riley", "sage", "tatum",
    "uri", "val", "wren", "xander", "yael", "zion", "ashton", "briar", "corin", "drew",
]


@dataclass
class User:
    name: str
    role: str                 # eng | finance | sales | hr | ops
    ws: str                   # their workstation
    remote: bool
    home_ip: str
    geo: str
    start: int                # typical start of the working day (minute of day)
    end: int
    pw_rank: Optional[int]    # position in the common-password list; None = strong password
    admin: bool = False


class Office:
    def __init__(self, bus: Bus, seed, n_users: int = 30) -> None:
        self.bus = bus
        rng = random.Random(f"{seed}-office")
        roles = (["eng"] * 12 + ["finance"] * 5 + ["sales"] * 6 + ["hr"] * 3 + ["ops"] * 4)
        roles = (roles * ((n_users // len(roles)) + 1))[:n_users]
        rng.shuffle(roles)

        n_weak = max(4, n_users // 4)
        weak_idx = rng.sample(range(n_users), n_weak)
        ranks = {}
        for j, idx in enumerate(weak_idx):
            # two users reuse a top-10 password (the spray's prey), the rest are only
            # guessable by a long dictionary run (the brute-forcer's prey)
            ranks[idx] = rng.randint(1, 10) if j < 2 else rng.randint(11, 200)

        self.users: Dict[str, User] = {}
        admins_left = 2
        remote_n = 0
        for i in range(n_users):
            name = NAMES[i % len(NAMES)] + ("" if i < len(NAMES) else str(i))
            remote = rng.random() < 0.3
            if remote:
                remote_n += 1
            start = rng.randint(450, 570)
            admin = roles[i] == "ops" and admins_left > 0
            if admin:
                admins_left -= 1
            self.users[name] = User(
                name=name, role=roles[i], ws=f"ws-{i + 1:02d}", remote=remote,
                home_ip=f"192.0.2.{remote_n + 1}" if remote else "", geo=OFFICE_GEO,
                start=start, end=start + rng.randint(480, 540),
                pw_rank=ranks.get(i), admin=admin,
            )
        self.hosts: Set[str] = {u.ws for u in self.users.values()} | set(INFRA)
        self._owner = {u.ws: u.name for u in self.users.values()}

        # defensive state, changed only by blue-team actions
        self.locked: Dict[str, int] = {}
        self.isolated: Dict[str, int] = {}
        self.blocked: Set[str] = set()
        self.reset_t: Dict[str, int] = {}
        self.lock_log: List[list] = []     # [user, t_lock, t_unlock or None]
        self.iso_log: List[list] = []      # [host, t_isolate, t_lift or None]

    # ---- lookups ---------------------------------------------------------------
    def is_internal(self, name: str) -> bool:
        return name in self.hosts

    def owner_of(self, host: str) -> Optional[str]:
        return self._owner.get(host)

    def weak_users(self) -> List[User]:
        return [u for u in self.users.values() if u.pw_rank is not None]

    # ---- things people and attackers can do -----------------------------------
    def login(self, t: int, user: str, src: str, dst: str, creds_ok: bool, geo: str) -> str:
        """Attempt a login. Returns "ok", "fail", "locked" or "blocked" (dropped before it was logged)."""
        if src in self.blocked or src in self.isolated:
            return "blocked"
        if user in self.locked:
            self.bus.publish("auth", AuthEvent(t, user, src, dst, False, geo, "locked"))
            return "locked"
        self.bus.publish("auth", AuthEvent(t, user, src, dst, bool(creds_ok), geo,
                                           "" if creds_ok else "badpw"))
        return "ok" if creds_ok else "fail"

    def send(self, t: int, src: str, dst: str, nbytes: float) -> str:
        """Send traffic. Returns "ok" or "blocked"."""
        if (src in self.isolated or dst in self.isolated
                or src in self.blocked or dst in self.blocked):
            return "blocked"
        self.bus.publish("flow", FlowEvent(t, src, dst, int(nbytes)))
        return "ok"

    def session_alive(self, user: str, since: int) -> bool:
        """An attacker's session dies if the account is locked or its password was reset."""
        return user not in self.locked and self.reset_t.get(user, -1) <= since

    # ---- blue-team levers -------------------------------------------------------
    def apply(self, a: Action) -> bool:
        if a.kind == "lock_account":
            if a.target in self.locked or a.target not in self.users:
                return False
            self.locked[a.target] = a.t
            self.lock_log.append([a.target, a.t, None])
            return True
        if a.kind == "isolate_host":
            if a.target in self.isolated or a.target not in self.hosts:
                return False
            self.isolated[a.target] = a.t
            self.iso_log.append([a.target, a.t, None])
            return True
        if a.kind == "block_ip":
            if a.target in self.blocked:
                return False
            self.blocked.add(a.target)
            return True
        return False

    def unlock(self, t: int, user: str) -> None:
        """Unlocking always comes with a password reset, so stolen credentials go stale."""
        if user in self.locked:
            del self.locked[user]
            for rec in reversed(self.lock_log):
                if rec[0] == user and rec[2] is None:
                    rec[2] = t
                    break
            self.reset_t[user] = t
            self.users[user].pw_rank = None

    def lift_isolation(self, t: int, host: str) -> None:
        if host in self.isolated:
            del self.isolated[host]
            for rec in reversed(self.iso_log):
                if rec[0] == host and rec[2] is None:
                    rec[2] = t
                    break
