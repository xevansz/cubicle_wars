"""The league: every red playbook against every blue team, over many seeded office days.

Each seed gives every matchup the *same* office and the same employee behaviour, so
differences in results come from the bots, not from luck of the draw.
Elo ladders are kept separately for red and blue; ratings only compare within a pool.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from typing import Dict, Iterable, List, Sequence

from .sim import run_round

K = 24.0


def _job(args):
    red, blue, seed, warmup = args
    return run_round(red, blue, seed, warmup)


def run_matches(reds: Sequence[str], blues: Sequence[str], seeds: Iterable, warmup_days: int = 2,
                jobs: int = 1) -> List[Dict]:
    tasks = [(r, b, s, warmup_days) for s in seeds for r in reds for b in blues]
    if jobs > 1:
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            return list(ex.map(_job, tasks, chunksize=4))
    return [_job(t) for t in tasks]


def elo(results: List[Dict]) -> Dict[str, Dict[str, float]]:
    red: Dict[str, float] = {}
    blue: Dict[str, float] = {}
    for r in results:
        if r["red"] == "none":
            continue
        rr, rb = red.setdefault(r["red"], 1000.0), blue.setdefault(r["blue"], 1000.0)
        s_blue = r["blue_score"] / 100.0
        e_blue = 1 / (1 + 10 ** ((rr - rb) / 400))
        blue[r["blue"]] = rb + K * (s_blue - e_blue)
        red[r["red"]] = rr + K * ((1 - s_blue) - (1 - e_blue))
    return {"red": red, "blue": blue}


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _mins(x):
    return "-" if x is None else (f"{x:.0f}m" if x < 120 else f"{x / 60:.1f}h")


def standings(results: List[Dict]) -> str:
    ratings = elo(results)
    attacks = [r for r in results if r["red"] != "none"]
    quiet = [r for r in results if r["red"] == "none"]
    reds = sorted({r["red"] for r in attacks})
    blues = sorted({r["blue"] for r in results})
    out: List[str] = []
    w = out.append

    if attacks:
        w("RED LADDER (attackers)")
        w(f"{'playbook':<10}{'Elo':>6}{'goal hit':>10}{'avg stolen':>12}{'caught':>8}{'time to 1st alert':>19}")
        for n in sorted(reds, key=lambda n: -ratings["red"].get(n, 0)):
            rs = [r for r in attacks if r["red"] == n]
            wins = sum(r["red_win"] for r in rs)
            w(f"{n:<10}{ratings['red'][n]:>6.0f}{wins:>5}/{len(rs):<4}{_avg([r['red_score'] for r in rs]):>11.0f}%"
              f"{100 * sum(r['detected'] for r in rs) / len(rs):>7.0f}%{_mins(_avg([r['mttd'] for r in rs])):>19}")

        w("")
        w("BLUE LADDER (defenders)")
        w(f"{'team':<10}{'Elo':>6}{'avg score':>11}{'caught':>8}{'1st alert':>11}{'wrong acts/day':>16}{'innocent min/day':>18}")
        for n in sorted(blues, key=lambda n: -ratings["blue"].get(n, 0)):
            rs = [r for r in attacks if r["blue"] == n]
            allr = [r for r in results if r["blue"] == n]
            w(f"{n:<10}{ratings['blue'][n]:>6.0f}{_avg([r['blue_score'] for r in rs]):>11.1f}"
              f"{100 * sum(r['detected'] for r in rs) / len(rs):>7.0f}%{_mins(_avg([r['mttd'] for r in rs])):>11}"
              f"{_avg([r['false_actions'] for r in allr]):>16.2f}{_avg([r['collateral_min'] for r in allr]):>18.0f}")

        w("")
        w("HEAD TO HEAD: average blue score (red goal reached / rounds)")
        w(f"{'':<10}" + "".join(f"{b:>16}" for b in blues))
        for n in reds:
            line = f"{n:<10}"
            for b in blues:
                rs = [r for r in attacks if r["red"] == n and r["blue"] == b]
                if rs:
                    line += f"{_avg([r['blue_score'] for r in rs]):>9.0f} ({sum(r['red_win'] for r in rs)}/{len(rs)})"
                else:
                    line += f"{'-':>16}"
            w(line)

    if quiet:
        if attacks:
            w("")
        w("QUIET DAYS (no attacker): how jumpy is each team?")
        w(f"{'team':<10}{'false alarms':>14}{'wrong acts':>12}{'innocent min':>14}")
        for n in blues:
            rs = [r for r in quiet if r["blue"] == n]
            if rs:
                w(f"{n:<10}{_avg([r['alerts_false'] for r in rs]):>14.1f}{_avg([r['false_actions'] for r in rs]):>12.2f}"
                  f"{_avg([r['collateral_min'] for r in rs]):>14.0f}")
    return "\n".join(out)
