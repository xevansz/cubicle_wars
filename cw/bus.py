"""A tiny publish/subscribe bus. Bots talk to each other (and to you) through it.

Topics used: "auth", "flow", "alert", "action".
`say()` records a human-readable chat line so the team's "conversation" can be read later.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Callable, DefaultDict, List, Tuple


class Bus:
    def __init__(self) -> None:
        self._subs: DefaultDict[str, List[Callable]] = defaultdict(list)
        self.counts: DefaultDict[str, int] = defaultdict(int)
        self.chat: List[Tuple[int, str, str]] = []

    def subscribe(self, topic: str, fn: Callable) -> None:
        self._subs[topic].append(fn)

    def publish(self, topic: str, msg) -> None:
        self.counts[topic] += 1
        for fn in self._subs[topic]:
            fn(msg)

    def say(self, t: int, who: str, text: str) -> None:
        self.chat.append((t, who, text))
