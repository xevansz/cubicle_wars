"""The Referee: keeps score using the answer key the blue team never sees.

Blue-team score (0..100):
    100 x (1 - share of the data goal that was stolen)
  + up to 10 for a fast, genuine detection (a real alert about the attack, severity >= 0.5,
    within the first 4 hours)
  - 8 per *wrong* response (locking an innocent user, blocking an innocent address, isolating an
    innocent workstation; several wrong actions taken in the same minute count as one response)
  - 0.1 per minute that an innocent person was locked out or cut off during their workday

Red-team score is simply the share of the data goal it stole.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from .bus import Bus
from .events import DAY, Action, Alert
from .red import Intruder, Truth
from .world import Office

REAL_ALERT_SEV = 0.5


class Referee:
    def __init__(self, bus: Bus, office: Office, truth: Truth) -> None:
        self.office, self.truth = office, truth
        self.alerts: List[Alert] = []
        self.actions: List[Action] = []
        bus.subscribe("alert", self.alerts.append)
        bus.subscribe("action", self.actions.append)

    # ---- classification -------------------------------------------------------------
    def alert_is_true(self, a: Alert) -> bool:
        return any(self.truth.related(e) for e in a.entities)

    def action_is_true(self, a: Action) -> bool:
        tr = self.truth
        if a.kind == "lock_account":
            return a.target in tr.compromised
        if a.kind == "isolate_host":
            return a.target in tr.hosts
        return a.target in tr.ext

    def _overlap_workday(self, user, t0: int, t1: int, base: int) -> int:
        lo, hi = base + user.start, base + user.end
        return max(0, min(t1, hi) - max(t0, lo))

    # ---- the verdict ------------------------------------------------------------------
    def judge(self, red: Optional[Intruder], base: int, t_end: int, red_name: str,
              blue_name: str, seed) -> Dict:
        day_alerts = [a for a in self.alerts if a.t >= base]
        day_actions = [a for a in self.actions if a.t >= base]
        tp = [a for a in day_alerts if self.alert_is_true(a)]
        fp = [a for a in day_alerts if not self.alert_is_true(a)]
        false_list = [a for a in day_actions if not self.action_is_true(a)]
        false_responses = len({a.t for a in false_list})
        good_actions = [a for a in day_actions if self.action_is_true(a)]

        collateral = 0
        for user, t0, t1 in self.office.lock_log:
            if t1 is None:
                t1 = t_end
            if t0 >= base and user not in self.truth.compromised:
                collateral += self._overlap_workday(self.office.users[user], t0, t1, base)
        for host, t0, t1 in self.office.iso_log:
            if t1 is None:
                t1 = t_end
            owner = self.office.owner_of(host)
            if t0 >= base and host not in self.truth.hosts and owner:
                collateral += self._overlap_workday(self.office.users[owner], t0, t1, base)

        start = self.truth.start_t
        mttd = mttc = None
        first_real = None
        if red is not None and start is not None:
            real = [a for a in tp if a.severity >= REAL_ALERT_SEV and a.t >= start]
            if real:
                first_real = min(a.t for a in real)
                mttd = first_real - start
            if red.contained_at is not None:
                mttc = red.contained_at - start

        progress = min(1.0, red.exfil / red.goal) if red else 0.0
        score = 100.0 * (1 - progress)
        if mttd is not None:
            score += 10 * max(0.0, 1 - mttd / 240)
        score -= 8 * false_responses + 0.1 * collateral
        score = max(0.0, min(100.0, score))

        return {
            "seed": seed, "red": red_name, "blue": blue_name, "base": base,
            "attack_start": start, "outcome": red.outcome if red else "no attack",
            "red_win": bool(red and red.outcome == "exfil"),
            "exfil_mb": round(red.exfil / 1e6, 1) if red else 0.0,
            "goal_mb": round(red.goal / 1e6) if red else 0,
            "detected": mttd is not None, "mttd": mttd, "mttc": mttc,
            "alerts_total": len(day_alerts), "alerts_true": len(tp), "alerts_false": len(fp),
            "actions_true": len(good_actions), "false_actions": false_responses,
            "collateral_min": collateral,
            "blue_score": round(score, 1), "red_score": round(100 * progress, 1),
            "red_log": list(red.log) if red else [],
            "chat": [c for c in self._chat if c[0] >= base] if hasattr(self, "_chat") else [],
            "truth_tokens": sorted(self.truth.ext | self.truth.compromised | self.truth.hosts),
            "false_action_list": [(a.t, a.kind, a.target) for a in false_list],
            "fp_kinds": _count([a.kind for a in fp]),
            "tp_kinds": _count([a.kind for a in tp]),
        }


def _count(xs) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out
