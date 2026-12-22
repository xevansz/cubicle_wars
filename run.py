#!/usr/bin/env python3
"""Cubicle Wars command line.

  python3 run.py list
  python3 run.py duel   --red ghost --blue balanced --seed 7
  python3 run.py league --seeds 10 --jobs 2
  python3 run.py quiet  --seeds 10
  python3 run.py train  --rounds 200        the attacker practises and remembers what worked
  python3 run.py brain  --seeds 24          what it learned, tested on days it never practised on
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cw import adapt, league, narrator  # noqa: E402
from cw.genome import PRESETS as BLUE  # noqa: E402
from cw.red import PRESETS as RED  # noqa: E402
from cw.sim import run_round  # noqa: E402


def cmd_list(a):
    print("Red playbooks:")
    for k, p in RED.items():
        print(f"  {k:<8} {p.kind}, starts {p.start_range[0] // 60:02d}:00-{p.start_range[1] // 60:02d}:59")
    print("Blue teams:", ", ".join(BLUE))


def _write(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=str)


def cmd_duel(a):
    if a.adaptive and a.red != "none":
        knobs = adapt.Brain(BRAIN).champion(a.red, a.blue)
        print("Attacker's learned changes:", adapt.describe(a.red, knobs) or "none yet")
        r = adapt.fight(a.red, a.blue, a.seed, knobs)[1]
    else:
        r = run_round(a.red, a.blue, a.seed, a.warmup)
    print(narrator.render(r, verbose=a.verbose))
    if a.out:
        _write(a.out, r)


def _league(a, reds, blues):
    seeds = range(a.seed, a.seed + a.seeds)
    t0 = time.time()
    res = league.run_matches(reds, blues, seeds, a.warmup, a.jobs)
    print(league.standings(res))
    print(f"\n{len(res)} rounds in {time.time() - t0:.1f}s")
    if a.out:
        _write(a.out, res)


def cmd_league(a):
    _league(a, list(RED) + ["none"], list(BLUE))


def cmd_quiet(a):
    seeds = range(a.seed, a.seed + a.seeds)
    res = league.run_matches(["none"], list(BLUE), seeds, a.warmup, a.jobs)
    print(league.standings(res))


DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BRAIN = os.path.join(DATA, "red_brain.json")
REELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reels")


def cmd_train(a):
    brain = adapt.Brain(BRAIN)
    reds = [a.red] if a.red else list(RED)
    blues = [a.blue] if a.blue else list(BLUE)
    for r in reds:
        for b in blues:
            before = brain.pair(r, b)["fights"]
            adapt.train(brain, r, b, a.rounds, first_seed=a.seed + before)
            if not brain.save():
                raise SystemExit(f"could not write {BRAIN} (on the server, run this as the 'cubicle' user)")
            print(f"{r:<8} vs {b:<9} {adapt.describe(r, brain.champion(r, b)) or 'no change'}", flush=True)


def cmd_brain(a):
    brain = adapt.Brain(BRAIN)
    seeds = range(900_000, 900_000 + a.seeds)      # training and live fights (almost) never use these
    print(f"Wins out of {a.seeds} unseen days: playbook as written -> learned tactic\n")
    for r in RED:
        for b in BLUE:
            knobs = brain.champion(r, b)
            old = sum(adapt.fight(r, b, s)[1]["red_win"] for s in seeds)
            new = sum(adapt.fight(r, b, s, knobs)[1]["red_win"] for s in seeds)
            print(f"{r:<8} vs {b:<9} {old:>3} -> {new:<3} after {brain.pair(r, b)['fights']:>4} fights   "
                  f"{adapt.describe(r, knobs) or 'no change'}", flush=True)


def cmd_tv(a):
    from cw.tv import server
    server.serve(a.bind, a.port, DATA, a.max_viewers, a.profile, a.seed, not a.fixed_red)


def cmd_reel(a):
    from cw.tv import reel, story
    todo = []
    if a.red == "random":
        import random
        rng = random.Random(a.seed)
        for i in range(a.count):
            todo.append((rng.choice(list(story.RED)), rng.choice(list(story.BLUE)), rng.randint(1, 10 ** 6)))
    else:
        todo.append((a.red, a.blue, a.seed))
    for i, (r, b, s) in enumerate(todo):
        reel.render_reel(r, b, s, REELS, DATA, a.watch, a.length, width=a.width, height=a.height, fps=a.fps, number=i + 1,
                          view=a.view)


def cmd_suggestions(a):
    from cw.tv.community import STATUSES, Community
    c = Community(DATA)
    if a.action == "list":
        rows = c.listing(None if a.all else "new")
        if not rows:
            print("No ideas waiting." if not a.all else "No ideas yet.")
        for r in rows:
            who = f" ({r['name']})" if r.get("name") else ""
            print(f"#{r['id']:<4}[{r['status']}]{who} {r['text']}")
        return
    if a.id is None:
        raise SystemExit(f"usage: run.py suggestions {a.action} ID")
    status = {"approve": "planned", "reject": "rejected"}.get(a.action, a.action)
    if status not in STATUSES:
        raise SystemExit("status must be one of: " + ", ".join(STATUSES))
    print("ok" if c.set_status(a.id, status) else f"no idea with id {a.id}")


def main():
    ap = argparse.ArgumentParser(description="Cubicle Wars: red bots vs blue bots in a virtual office")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--seed", type=int, default=1, help="first seed (default 1)")
        p.add_argument("--warmup", type=int, default=2, help="normal days before the attack")
        p.add_argument("--out", help="write full results as JSON")

    sub.add_parser("list").set_defaults(fn=cmd_list)
    d = sub.add_parser("duel", help="one round with a morning briefing")
    d.add_argument("--red", default="ghost", choices=list(RED) + ["none"])
    d.add_argument("--blue", default="balanced", choices=list(BLUE))
    d.add_argument("--verbose", action="store_true", help="show every bot message, not just attack-related")
    common(d)
    d.add_argument("--adaptive", action="store_true", help="use the attacker's best learned tactic")
    d.set_defaults(fn=cmd_duel)
    tr = sub.add_parser("train", help="practice fights so the attacker learns")
    tr.add_argument("--red", choices=list(RED))
    tr.add_argument("--blue", choices=list(BLUE))
    tr.add_argument("--rounds", type=int, default=200, help="fights per matchup")
    tr.add_argument("--seed", type=int, default=1)
    tr.set_defaults(fn=cmd_train)
    br = sub.add_parser("brain", help="show and test what the attacker learned")
    br.add_argument("--seeds", type=int, default=24)
    br.set_defaults(fn=cmd_brain)
    l = sub.add_parser("league", help="all red playbooks vs all blue teams")
    l.add_argument("--seeds", type=int, default=10, help="number of office days per matchup")
    l.add_argument("--jobs", type=int, default=1, help="parallel worker processes")
    common(l)
    l.set_defaults(fn=cmd_league)
    q = sub.add_parser("quiet", help="days with no attacker: measure false alarms")
    q.add_argument("--seeds", type=int, default=10)
    q.add_argument("--jobs", type=int, default=1)
    common(q)
    q.set_defaults(fn=cmd_quiet)

    tv = sub.add_parser("tv", help="start the live broadcast + website")
    tv.add_argument("--port", type=int, default=8080)
    tv.add_argument("--bind", default="0.0.0.0", help="use 127.0.0.1 when exposing it through a tunnel")
    tv.add_argument("--max-viewers", type=int, default=150)
    tv.add_argument("--profile", default="live", choices=["live", "reel"])
    tv.add_argument("--seed", type=int, default=None, help="fix the schedule (default: random)")
    tv.add_argument("--fixed-red", action="store_true", help="attacker never changes its tactics")
    tv.set_defaults(fn=cmd_tv)

    rl = sub.add_parser("reel", help="render a vertical video (mp4) of one fight, plus a caption")
    rl.add_argument("--red", default="ghost", choices=list(RED) + ["random"])
    rl.add_argument("--blue", default="balanced", choices=list(BLUE))
    rl.add_argument("--seed", type=int, default=1)
    rl.add_argument("--count", type=int, default=1, help="with --red random: how many reels")
    rl.add_argument("--length", type=float, default=34.0, help="target seconds of action")
    rl.add_argument("--watch", default="", help="link shown at the bottom, e.g. cubiclewars.example")
    rl.add_argument("--width", type=int, default=1080)
    rl.add_argument("--height", type=int, default=1920)
    rl.add_argument("--fps", type=int, default=30)
    rl.add_argument("--view", default="story", choices=["story", "data"], help="angled office (story) or flat plan (data)")
    rl.set_defaults(fn=cmd_reel)

    sg = sub.add_parser("suggestions", help="review the ideas viewers sent")
    sg.add_argument("action", nargs="?", default="list",
                    choices=["list", "approve", "reject", "planned", "building", "shipped", "new"])
    sg.add_argument("id", nargs="?", type=int)
    sg.add_argument("--all", action="store_true", help="list every idea, not just unreviewed ones")
    sg.set_defaults(fn=cmd_suggestions)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
