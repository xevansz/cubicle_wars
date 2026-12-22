"""The adaptive Intruder: it remembers which tactics paid off and tries variations on them.

For each matchup (playbook vs blue team) it keeps the tactics it has tried and how well each did.
Before a fight it either repeats its best tactic or changes one to three things about it.

It learns only from what a real attacker could see: whether it got in, how long it kept its access,
and how much data it got out. It never reads the blue team's alerts, the score, or the answer key.

Each playbook keeps its identity: the Sprayer uses one address, the Ghost uses a pool of local-looking
ones in working hours, and the Insider is always a real employee.
"""
from __future__ import annotations

import json
import os
import random
from dataclasses import replace
from typing import Dict, Optional

from .red import PRESETS, Intruder, RedParams
from .world import OFFICE_GEO

# what each playbook is allowed to change (the playbook's own setting is always one of the options)
SPACE = {
    "brute": {
        "guess_rate": [0.1, 0.25, 1.0, 3.0, 8.0],
        "start_range": [(30, 900), (420, 600), (540, 720)],
        "dwell": [(5, 15), (60, 150), (240, 360)],
        "chunk_mb": [10, 20, 40, 80],
        "cycle": [5, 8, 12],
        "beacon_every": [0, 5, 15],
        "geo": [None, OFFICE_GEO],
    },
    "spray": {
        "spray_gap": [0.5, 1.0, 2.0, 3.0],
        "spray_depth": [3, 6, 10],
        "start_range": [(1, 60), (60, 150), (420, 600)],
        "dwell": [(5, 15), (30, 90), (240, 360)],
        "chunk_mb": [9, 25, 60],
        "beacon_every": [0, 7, 15],
        "geo": [None, OFFICE_GEO],
    },
    "ghost": {
        "spray_gap": [0.7, 1.5, 2.5, 3.5],
        "spray_depth": [4, 7, 10],
        "ip_pool": [15, 50, 120],
        "start_range": [(420, 600), (480, 540), (660, 780)],
        "dwell": [(5, 15), (60, 150), (200, 300)],
        "chunk_mb": [5, 9, 20, 40],
        "cycle": [5, 10, 15],
        "beacon_every": [0, 11, 30],
    },
    "insider": {
        "start_range": [(540, 660), (720, 900), (1020, 1080), (1140, 1260)],
        "chunk_mb": [10, 20, 45, 90],
        "cycle": [5, 10, 20],
    },
}

MAX_TACTICS = 60


def params_for(red: str, knobs: Dict) -> RedParams:
    """The playbook with some settings changed. Unknown settings are ignored."""
    clean = {k: (tuple(v) if isinstance(v, list) else v) for k, v in knobs.items() if k in SPACE[red]}
    return replace(PRESETS[red], **clean)


def reward(red: Intruder, day_end: int) -> float:
    """How well the attack went, 0..1, using only things the attacker can observe."""
    stolen = min(1.0, red.exfil / red.goal)
    entry = red.compromised_at if red.p.kind != "insider" else red.start
    if entry is None:
        return 0.0
    lost = red.contained_at if red.contained_at is not None else day_end
    kept = max(0.0, min(1.0, (lost - entry) / max(1, day_end - entry)))
    if stolen >= 0.999:
        kept = 1.0
    return 0.7 * stolen + 0.15 + 0.15 * kept


def describe(red: str, knobs: Dict) -> str:
    """Plain words for what differs from the playbook, for the live page and the terminal."""
    base, out = PRESETS[red], []
    p = params_for(red, knobs)
    if p.guess_rate != base.guess_rate:
        out.append("guesses slower" if p.guess_rate < base.guess_rate else "guesses faster")
    if p.spray_gap != base.spray_gap:
        out.append("tries logins further apart" if p.spray_gap > base.spray_gap else "tries logins faster")
    if p.spray_depth != base.spray_depth:
        out.append(f"tries the top {p.spray_depth} passwords")
    if p.ip_pool != base.ip_pool:
        out.append(f"uses {p.ip_pool} addresses")
    if p.start_range != base.start_range:
        a, b = p.start_range
        out.append(f"starts between {a // 60:02d}:{a % 60:02d} and {b // 60:02d}:{b % 60:02d}")
    if p.dwell != base.dwell:
        out.append("waits longer after getting in" if p.dwell > base.dwell else "moves sooner after getting in")
    if p.chunk_mb != base.chunk_mb:
        out.append("takes smaller pieces" if p.chunk_mb < base.chunk_mb else "takes bigger pieces")
    if p.cycle != base.cycle:
        out.append("copies less often" if p.cycle > base.cycle else "copies more often")
    if p.beacon_every != base.beacon_every:
        if not p.beacon_every:
            out.append("stops phoning home")
        else:
            out.append("phones home less often" if p.beacon_every > base.beacon_every else "phones home more often")
    if p.geo != base.geo:
        out.append("looks like a local address" if p.geo == OFFICE_GEO else "comes from abroad")
    return ", ".join(out)


def _value(t: Dict) -> float:
    """Average reward, pulled toward a low guess so one lucky fight doesn't count for much."""
    return (t["total"] + 0.8) / (t["n"] + 4)


def _promise(t: Dict) -> float:
    """What a tactic might be worth: higher than its average while it has been tried only a few times."""
    return t["total"] / t["n"] + 0.3 / t["n"] ** 0.5


def _same(a: Dict, b: Dict) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


class Brain:
    def __init__(self, path: str) -> None:
        self.path = path
        self.pairs: Dict[str, Dict] = {}
        try:
            with open(path, encoding="utf-8") as f:
                self.pairs = dict(json.load(f)["pairs"])
        except (OSError, ValueError, KeyError, TypeError):
            pass                                     # no memory yet (or unreadable): start fresh

    def pair(self, red: str, blue: str) -> Dict:
        return self.pairs.setdefault(f"{red}|{blue}", {"fights": 0, "wins": 0, "tactics": []})

    def champion(self, red: str, blue: str) -> Dict:
        ts = self.pair(red, blue)["tactics"]
        return dict(max(ts, key=_value)["knobs"]) if ts else {}

    def choose(self, red: str, blue: str, seed) -> Dict:
        """The tactic for the next fight. Same memory and same seed give the same answer."""
        pair = self.pair(red, blue)
        if not pair["fights"]:
            return {}                                # first meeting: the playbook as written
        rng = random.Random(f"{seed}-adapt-{red}-{blue}-{pair['fights']}")
        best = self.champion(red, blue)
        roll = rng.random()
        if roll < 0.35:
            return best
        if roll < 0.55:                              # check again on a tactic that looked good
            return dict(max(pair["tactics"], key=_promise)["knobs"])
        if roll < 0.7:                               # now and then, try something completely different
            best, names = {}, sorted(SPACE[red])
        else:
            stuck = max(_value(t) for t in pair["tactics"]) < 0.15
            names = rng.sample(sorted(SPACE[red]), rng.randint(2, 3) if stuck else rng.randint(1, 2))
        for name in names:
            v = rng.choice(SPACE[red][name])
            if v == getattr(PRESETS[red], name):
                best.pop(name, None)
            else:
                best[name] = list(v) if isinstance(v, tuple) else v
        return best

    def record(self, red: str, blue: str, knobs: Dict, score: float, won: bool) -> None:
        pair = self.pair(red, blue)
        pair["fights"] += 1
        pair["wins"] += int(won)
        for t in pair["tactics"]:
            if _same(t["knobs"], knobs):
                t["n"] += 1
                t["total"] += score
                return
        ts = pair["tactics"]
        if len(ts) >= MAX_TACTICS:
            ts.remove(min(ts, key=_value))
        ts.append({"knobs": knobs, "n": 1, "total": score})

    def save(self) -> bool:
        try:
            d = os.path.dirname(self.path)
            if d:
                os.makedirs(d, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "pairs": self.pairs}, f)
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False


def fight(red: str, blue: str, seed, knobs: Optional[Dict] = None):
    """One full day with the given tactic. Returns (the finished Round, the referee's report)."""
    from .sim import Round
    r = Round(red, blue, seed, params=params_for(red, knobs or {}))
    r.run_until(r.end)
    return r, r.finish(r.end)


def train(brain: Brain, red: str, blue: str, rounds: int, first_seed: int = 1) -> None:
    for seed in range(first_seed, first_seed + rounds):
        knobs = brain.choose(red, blue, seed)
        r, res = fight(red, blue, seed, knobs)
        brain.record(red, blue, knobs, reward(r.red, r.end), res["red_win"])
