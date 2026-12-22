"""The Narrator: turns a round's report into a readable morning briefing.

Stdlib only. Later milestones can hand `facts()` to an LLM for a more colourful write-up;
the plain-text version here always works offline.
"""
from __future__ import annotations

from typing import Dict, List

from .events import clock

OUTCOME_TEXT = {
    "exfil": "RED WIN: the Intruder got the data out",
    "contained": "BLUE WIN: the Intruder was stopped",
    "failed": "BLUE WIN: the Intruder never got in",
    "ongoing": "UNRESOLVED: the day ended with the Intruder still active",
    "no attack": "A quiet day (no attacker)",
}


def _fmt(t, none: str = "never") -> str:
    return none if t is None else (f"{t} min" if t < 120 else f"{t / 60:.1f} h")


def facts(r: Dict) -> Dict:
    """The key numbers, in a compact dict (handy for feeding a model later)."""
    keys = ("seed", "red", "blue", "outcome", "exfil_mb", "goal_mb", "mttd", "mttc", "alerts_true",
            "alerts_false", "actions_true", "false_actions", "collateral_min", "blue_score", "red_score")
    return {k: r[k] for k in keys}


def render(r: Dict, verbose: bool = False) -> str:
    base = r["base"]
    start = r["attack_start"]
    out: List[str] = []
    w = out.append
    w("=" * 72)
    w(f"MORNING BRIEFING   seed {r['seed']}   red '{r['red']}'  vs  blue '{r['blue']}'")
    w("=" * 72)
    w(OUTCOME_TEXT.get(r["outcome"], r["outcome"]))
    if r["red"] != "none":
        w(f"Data stolen: {r['exfil_mb']:.0f} of {r['goal_mb']} MB   |   first real alert: {_fmt(r['mttd'], 'never')}"
          f"   |   attacker stopped: {_fmt(r['mttc'], 'never')}")
    w(f"Blue score {r['blue_score']:.0f}/100   |   wrong responses: {r['false_actions']}"
      f"   |   innocent minutes lost: {r['collateral_min']}")
    w("")

    # merge the attacker's private diary with what the defenders said, in time order
    rows = [(t, "TRUTH", txt) for t, txt in r["red_log"]]
    rows += [(t, who, txt) for t, who, txt in r["chat"]]
    rows.sort(key=lambda x: x[0])
    if start is not None and not verbose:
        lo = start - 30
        shown = [x for x in rows if x[0] >= lo and (x[1] in ("TRUTH", "Coordinator") or _near_attack(x, r))]
    else:
        shown = rows
    w("Timeline (clock time on the attack day; TRUTH = what the attacker was really doing)")
    w("-" * 72)
    for t, who, txt in shown:
        tag = f"[{who}]" if who != "TRUTH" else "[ATTACKER]"
        w(f"{clock(t, base)}  {tag:<14} {txt}")
    if not shown:
        w("(nothing happened)")
    w("")
    w("What the defenders flagged that day")
    w("-" * 72)
    w(f"Alerts about the attack: {r['alerts_true']} {_fmt_kinds(r['tp_kinds'])}")
    w(f"False alarms:            {r['alerts_false']} {_fmt_kinds(r['fp_kinds'])}")
    if r["false_action_list"]:
        w("Wrong responses:")
        for t, kind, target in r["false_action_list"]:
            w(f"  {clock(t, base)}  {kind} {target}")
    return "\n".join(out)


def _near_attack(row, r) -> bool:
    """Keep only bot chatter that is plausibly about the attack (shares an entity with the red diary)."""
    t, who, txt = row
    if who not in ("Gatekeeper", "Sentinel"):
        return True
    return any(tok in txt for tok in r.get("truth_tokens", ()))


def _fmt_kinds(kinds: Dict[str, int]) -> str:
    if not kinds:
        return ""
    return "(" + ", ".join(f"{k} x{v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) + ")"
