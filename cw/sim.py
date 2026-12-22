"""Runs one round: warm-up days of normal office life, then an attack day.

`Round` advances one simulated minute at a time, so a live server can drive it at any pace.
`run_round` is the old all-at-once helper used by the league and the tests.
"""
from __future__ import annotations

import random
from typing import Dict, Optional, Union

from .blue import Team
from .bus import Bus
from .employees import Workforce
from .events import DAY
from .genome import PRESETS, Genome
from .red import Truth, make
from .referee import Referee
from .world import Office


def resolve_genome(blue: Union[str, Genome]) -> Genome:
    if isinstance(blue, Genome):
        return blue
    if blue not in PRESETS:
        raise SystemExit(f"unknown blue preset '{blue}'. choices: {', '.join(PRESETS)}")
    return PRESETS[blue]


class Round:
    def __init__(self, red_name: str, blue: Union[str, Genome], seed, warmup_days: int = 2,
                 params=None) -> None:
        self.genome = resolve_genome(blue)
        self.red_name, self.seed = red_name, seed
        self.bus = Bus()
        self.office = Office(self.bus, seed)
        self.workforce = Workforce(self.office, seed)
        self.team = Team(self.bus, self.office, self.genome)
        self.truth = Truth()
        self.referee = Referee(self.bus, self.office, self.truth)

        days = warmup_days + 1
        for d in range(days):
            self.workforce.plan_day(d)
        self.base = warmup_days * DAY
        self.red = make(red_name, self.office, self.truth,
                        random.Random(f"{seed}-red-{red_name}"), self.base, params)
        self.end = days * DAY
        self.t = 0

    @property
    def attack_start(self) -> Optional[int]:
        return self.red.start if self.red else None

    def step(self) -> None:
        """Advance exactly one simulated minute."""
        t = self.t
        if t == self.base:
            self.team.arm(t)
        self.workforce.run(t)
        if self.red is not None:
            self.red.step(t)
        self.team.tick(t)
        self.t += 1

    def run_until(self, t: int) -> None:
        while self.t < min(t, self.end):
            self.step()

    @property
    def finished(self) -> bool:
        return self.t >= self.end

    def finish(self, t_end: Optional[int] = None) -> Dict:
        if self.red is not None and self.red.outcome == "pending":
            self.red.outcome = "ongoing"      # the day ended with the attacker still active
        self.referee._chat = list(self.bus.chat)
        return self.referee.judge(self.red, self.base, t_end if t_end is not None else self.t,
                                  self.red_name, self.genome.name, self.seed)


def run_round(red_name: str, blue: Union[str, Genome], seed, warmup_days: int = 2) -> Dict:
    r = Round(red_name, blue, seed, warmup_days)
    r.run_until(r.end)
    return r.finish(r.end)
