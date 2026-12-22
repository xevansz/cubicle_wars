"""Event and message types shared by every bot in the office.

Time is an integer number of simulated minutes since the simulation started.
One day is 1440 minutes. Everything here is plain data so bots stay decoupled.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

DAY = 1440

# An entity is something an alert can be about:
#   ("user", "avery")   ("host", "ws-03")   ("ip", "203.0.113.9")   ("ext", "site01.example")
Entity = Tuple[str, str]


@dataclass(frozen=True)
class AuthEvent:
    t: int
    user: str
    src: str          # workstation name or external IP
    dst: str          # host being logged into
    ok: bool
    geo: str
    reason: str = ""  # "", "badpw", or "locked"


@dataclass(frozen=True)
class FlowEvent:
    t: int
    src: str
    dst: str          # internal host name, or external domain / IP
    nbytes: int


@dataclass(frozen=True)
class Alert:
    t: int
    source: str                    # which bot raised it
    kind: str                      # e.g. "spray", "exfil_volume"
    entities: Tuple[Entity, ...]
    severity: float                # 0..1, how suspicious this single signal is
    detail: str


@dataclass(frozen=True)
class Action:
    t: int
    by: str
    kind: str                      # lock_account | isolate_host | block_ip
    target: str
    reason: str


def clock(t: int, base: int = 0) -> str:
    """Format a time as HH:MM (relative to `base`, normally the start of the attack day)."""
    m = int(t - base)
    sign = "-" if m < 0 else ""
    m = abs(m)
    return f"{sign}{(m // 60) % 24:02d}:{m % 60:02d}"
