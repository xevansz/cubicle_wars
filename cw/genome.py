"""Blue-team tuning knobs ("genomes") and the presets that compete in the league.

Every threshold the defenders use lives here, so later milestones can mutate and breed
these numbers (the "evolution" phase) without touching any bot code.
"""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass, fields, replace


@dataclass(frozen=True)
class Genome:
    name: str = "balanced"
    # --- Gatekeeper (identity) ---
    burst_n: int = 6               # failed logins on one account...
    burst_window: int = 10         # ...within this many minutes
    spray_accounts: int = 6        # distinct accounts failed from one external IP...
    spray_window: int = 120        # ...within this many minutes
    dist_n: int = 30               # failed external logins (any IPs) in spray_window = distributed spray
    sf_fails: int = 3              # a success from a source that had this many recent failures...
    sf_window: int = 180
    offhours_margin: int = 90      # minutes of slack around a user's normal working hours
    # --- Sentinel (network) ---
    vol_z: float = 4.0             # outbound volume this many std-devs over a host's norm
    vol_floor_mb: float = 60.0     # ...and at least this many MB per 30 minutes
    stage_floor_mb: float = 120.0  # internal file-server pulls: MB per 30 minutes
    beacon_cv: float = 0.20        # inter-contact regularity below this = beacon
    beacon_min: int = 8            # contacts needed before judging regularity
    # --- Coordinator (the team lead) ---
    contain: float = 1.2           # fused incident score needed to act
    coop_bonus: float = 0.25       # extra weight when several bots independently agree
    half_life: int = 120           # minutes for a signal to lose half its weight
    lock_minutes: int = 90
    isolate_minutes: int = 120
    isolate_min_sev: float = 0.75  # only isolate a workstation on strong evidence

    def to_dict(self) -> dict:
        return asdict(self)

    def mutate(self, rng: random.Random, rate: float = 0.3, name: str = "") -> "Genome":
        """Used by the evolution milestone: nudge each numeric knob by up to +/-25%."""
        changes = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name == "name" or not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            if rng.random() < rate:
                nv = v * rng.uniform(0.75, 1.25)
                changes[f.name] = max(1, round(nv)) if isinstance(v, int) else round(nv, 3)
        return replace(self, name=name or self.name + "'", **changes)


PRESETS = {
    "balanced": Genome(name="balanced"),
    "sleepy": Genome(
        name="sleepy", burst_n=10, spray_accounts=12, dist_n=60, sf_fails=5, offhours_margin=180,
        vol_z=6.0, vol_floor_mb=150.0, stage_floor_mb=300.0, beacon_cv=0.10, contain=1.8,
        coop_bonus=0.10,
    ),
    "paranoid": Genome(
        name="paranoid", burst_n=4, spray_accounts=4, dist_n=15, sf_fails=2, offhours_margin=30,
        vol_z=2.5, vol_floor_mb=30.0, stage_floor_mb=60.0, beacon_cv=0.30, beacon_min=6,
        contain=0.9, isolate_min_sev=0.6,
    ),
    "sleuth": Genome(
        name="sleuth", contain=1.0, coop_bonus=0.6, half_life=240, offhours_margin=60,
        vol_floor_mb=40.0, stage_floor_mb=80.0,
    ),
}
