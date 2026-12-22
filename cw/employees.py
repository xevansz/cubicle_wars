"""The Employees: the background noise every detector has to live with.

They log in, mistype passwords, work late, travel, pull files, browse, and run a regular
cloud-sync (a perfectly legitimate "beacon"). Admins run a nightly backup and sometimes
do late-night maintenance. None of it is malicious, but plenty of it *looks* odd, which
is what makes the defenders' job hard.

Everything is decided at planning time from a seeded RNG, so the same seed produces the
exact same office day no matter what the defenders do. That keeps matchups fair.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Callable, DefaultDict, List

from .events import DAY
from .world import KNOWN_EXT, OFFICE_GEO, SITES, TRAVEL_GEOS, Office, User

MB = 1_000_000


class Workforce:
    def __init__(self, office: Office, seed) -> None:
        self.office = office
        self.rng = random.Random(f"{seed}-emp")
        self.sched: DefaultDict[int, List[Callable[[int], None]]] = defaultdict(list)
        self._new_domains = 0
        # behaviour dials (probabilities are per user per day unless noted)
        self.p_typo = 0.03            # per login: one mistyped password
        self.p_forgot = 0.004         # per login: 3-7 failures in a row
        self.p_overtime = 0.015
        self.p_travel = 0.03          # remote workers only
        self.p_admin_night = 0.10     # admins only
        self.p_big_download = 0.04

    # ---- scheduling helpers ------------------------------------------------------
    def _at(self, t: float, fn: Callable[[int], None]) -> None:
        self.sched[int(t)].append(fn)

    def run(self, t: int) -> None:
        for fn in self.sched.pop(t, ()):
            fn(t)

    def plan_day(self, day: int) -> None:
        base = day * DAY
        for u in self.office.users.values():
            self._plan_user(u, base)
        self._plan_backup(base)

    # ---- one user's day ------------------------------------------------------------
    def _login_seq(self, t: float, u: User, src: str, dst: str, geo: str) -> None:
        """A login that may be preceded by typos or a forgotten-password streak."""
        r = self.rng.random()
        nfail = 0
        if r < self.p_forgot:
            nfail = self.rng.randint(3, 7)
        elif r < self.p_forgot + self.p_typo:
            nfail = 1
        o = self.office
        for i in range(nfail):
            self._at(t + i, lambda tt, u=u, s=src, d=dst, g=geo: o.login(tt, u.name, s, d, False, g))
        self._at(t + nfail, lambda tt, u=u, s=src, d=dst, g=geo: o.login(tt, u.name, s, d, True, g))

    def _mb(self, median: float, sigma: float) -> float:
        return self.rng.lognormvariate(math.log(median), sigma) * MB

    def _plan_user(self, u: User, base: int) -> None:
        rng, o = self.rng, self.office
        start = base + max(360, int(rng.gauss(u.start, 12)))
        end = base + int(rng.gauss(u.end, 15))
        end = min(base + 1380, max(end, start + 300))
        if rng.random() < self.p_overtime:
            end = base + rng.randint(1200, 1320)

        # morning: VPN for remote workers (sometimes from a hotel), then the workstation
        if u.remote:
            ip, geo = u.home_ip, u.geo
            if rng.random() < self.p_travel:
                ip, geo = f"192.0.2.{rng.randint(200, 250)}", rng.choice(TRAVEL_GEOS)
            self._login_seq(start, u, ip, "vpn-gw", geo)
            self._login_seq(start + 3, u, "vpn-gw", u.ws, OFFICE_GEO)
        else:
            self._login_seq(start, u, u.ws, u.ws, OFFICE_GEO)
        self._at(start + 6, lambda t, u=u: o.login(t, u.name, u.ws, "web-01", True, OFFICE_GEO))
        self._at(start + 7, lambda t, u=u: o.login(t, u.name, u.ws, "mail-01", True, OFFICE_GEO))

        # single-sign-on token refreshes through the day: this is what teaches the Gatekeeper
        # when each person is normally at work
        t = start + 120
        while t < end - 30:
            self._at(t + rng.randint(-10, 10),
                     lambda tt, u=u: o.login(tt, u.name, u.ws, "web-01", True, OFFICE_GEO))
            t += 120

        # a perfectly legitimate, perfectly regular cloud-sync heartbeat
        t = start + 10
        while t < end:
            n = int(rng.uniform(20, 80) * 1000)
            self._at(t + rng.randint(-1, 1), lambda tt, u=u, n=n: o.send(tt, u.ws, "cloudsync.example", n))
            t += 15

        # daily update check (a known destination, so not a "new" one)
        self._at(start + rng.randint(30, 200),
                 lambda tt, u=u, n=int(rng.uniform(0.2, 1.0) * MB): o.send(tt, u.ws, "cdn.updates.example", n))

        # the working day, as a stream of random tasks
        fs_p = 0.45 if u.role == "finance" else (0.10 if u.role == "ops" else 0.05)
        fs_median = 10.0 if u.role == "finance" else 3.0
        fs_logged_in = False
        cursor = start + 15
        while cursor < end - 10:
            r = rng.random()
            if r < fs_p:
                if not fs_logged_in:
                    self._at(cursor, lambda tt, u=u: o.login(tt, u.name, u.ws, "fs-01", True, OFFICE_GEO))
                    fs_logged_in = True
                    cursor += 1
                n = self._mb(fs_median, 0.8)
                self._at(cursor, lambda tt, u=u, n=n: o.send(tt, "fs-01", u.ws, n))
            elif r < fs_p + 0.20:
                n = self._mb(0.5, 0.7)
                self._at(cursor, lambda tt, u=u, n=n: o.send(tt, u.ws, "web-01", n))
            elif r < fs_p + 0.40:
                n = self._mb(0.3, 0.7)
                self._at(cursor, lambda tt, u=u, n=n: o.send(tt, "mail-01", u.ws, n))
            else:
                if rng.random() < 0.04:
                    self._new_domains += 1
                    site = f"new{self._new_domains:04d}.example"
                else:
                    site = SITES[min(len(SITES) - 1, int(rng.paretovariate(0.9)) - 1)]
                n = self._mb(0.8, 1.0)
                if rng.random() < self.p_big_download / 8:
                    site, n = ("cdn.updates.example" if rng.random() < 0.6 else site), self._mb(90, 0.5)
                self._at(cursor, lambda tt, u=u, s=site, n=n: o.send(tt, u.ws, s, n))
            cursor += rng.expovariate(1 / 38.0)

        # admins: occasional late-night maintenance (an honest-looking oddity)
        if u.admin and rng.random() < self.p_admin_night:
            t = base + rng.randint(1320, 1390)
            self._at(t, lambda tt, u=u: o.login(tt, u.name, u.ws, "dc-01", True, OFFICE_GEO))
            self._at(t + 2, lambda tt, u=u: o.send(tt, "dc-01", u.ws, 4 * MB))

    def _plan_backup(self, base: int) -> None:
        """Nightly ~2 GB copy from the file server to the backup box: huge, but normal."""
        rng, o = self.rng, self.office
        t = base + 120 + rng.randint(-10, 10)
        total = rng.uniform(1.9, 2.1) * 1000 * MB
        for i in range(8):
            self._at(t + i, lambda tt, b=total / 8: o.send(tt, "fs-01", "backup-01", b))
