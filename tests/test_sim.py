import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from cw import league, narrator
from cw.bus import Bus
from cw.employees import Workforce
from cw.events import Action
from cw.genome import PRESETS, Genome
from cw.red import PRESETS as RED
from cw.sim import run_round
from cw.world import Office


class Determinism(unittest.TestCase):
    def test_same_seed_same_result(self):
        a = run_round("ghost", "balanced", 4)
        b = run_round("ghost", "balanced", 4)
        self.assertEqual(a, b)

    def test_employee_day_does_not_depend_on_defenders(self):
        def plan(seed):
            bus = Bus()
            office = Office(bus, seed)
            w = Workforce(office, seed)
            for d in range(3):
                w.plan_day(d)
            return {t: len(v) for t, v in w.sched.items()}
        self.assertEqual(plan(9), plan(9))
        self.assertNotEqual(plan(9), plan(10))


class Behaviour(unittest.TestCase):
    def test_loud_attacks_get_caught_by_a_sane_team(self):
        for seed in range(1, 6):
            for red in ("brute", "spray"):
                r = run_round(red, "balanced", seed)
                self.assertTrue(r["detected"], (red, seed))
                self.assertFalse(r["red_win"], (red, seed))

    def test_quiet_days_do_not_cause_many_wrong_responses(self):
        wrong = [run_round("none", "balanced", s)["false_actions"] for s in range(1, 11)]
        self.assertLess(sum(wrong) / len(wrong), 0.6)

    def test_a_lazy_team_loses_to_the_insider(self):
        wins = sum(run_round("insider", "sleepy", s)["red_win"] for s in range(1, 6))
        self.assertGreaterEqual(wins, 4)

    def test_every_playbook_runs_against_every_team(self):
        for red in RED:
            for blue in PRESETS:
                r = run_round(red, blue, 2)
                self.assertGreaterEqual(r["blue_score"], 0)
                self.assertLessEqual(r["blue_score"], 100)
                self.assertTrue(narrator.render(r))


class Rules(unittest.TestCase):
    def test_lock_kills_old_sessions_even_after_unlock(self):
        bus = Bus()
        o = Office(bus, 1)
        user = next(iter(o.users))
        self.assertTrue(o.session_alive(user, 100))
        o.apply(Action(150, "t", "lock_account", user, ""))
        self.assertFalse(o.session_alive(user, 100))
        o.unlock(200, user)
        self.assertFalse(o.session_alive(user, 100))   # password was reset
        self.assertTrue(o.session_alive(user, 300))    # a brand-new session is fine

    def test_blocked_traffic_is_dropped(self):
        bus = Bus()
        o = Office(bus, 1)
        o.apply(Action(0, "t", "block_ip", "203.0.113.9", ""))
        self.assertEqual(o.send(1, "ws-01", "203.0.113.9", 10), "blocked")
        self.assertEqual(o.login(1, "avery", "203.0.113.9", "vpn-gw", True, "RU"), "blocked")

    def test_blue_team_code_never_touches_ground_truth(self):
        import ast
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cw", "blue.py")
        with open(path) as f:
            tree = ast.parse(f.read())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertNotIn("Truth", names)
        self.assertNotIn("truth", names | attrs)
        self.assertNotIn("red", modules)
        self.assertNotIn("referee", modules)

    def test_spray_pool_exhausts_rotations(self):
        import random
        from dataclasses import replace
        from cw.red import Intruder, Truth

        bus = Bus()
        o = Office(bus, 1)
        p = replace(RED["ghost"], ip_pool=2, rotations=1)
        red = Intruder(o, Truth(), random.Random(1), p, 0)
        red.pool = ["203.0.113.10", "203.0.113.11"]
        red._pool_ip_blocked(10, "203.0.113.10")
        self.assertEqual(red.rot_left, 0)
        self.assertEqual(len(red.pool), 2)
        red._pool_ip_blocked(11, red.pool[0])
        self.assertEqual(len(red.pool), 1)
        red._pool_ip_blocked(12, red.pool[0])
        self.assertTrue(red.done)
        self.assertEqual(red.outcome, "contained")


class Ladder(unittest.TestCase):
    def test_elo_is_zero_sum(self):
        res = league.run_matches(list(RED), list(PRESETS), range(1, 4))
        r = league.elo(res)
        total = sum(r["red"].values()) + sum(r["blue"].values())
        self.assertAlmostEqual(total, 1000.0 * (len(r["red"]) + len(r["blue"])), places=6)

    def test_genome_mutation_changes_numbers_not_identity(self):
        import random
        g = Genome().mutate(random.Random(1), rate=1.0, name="child")
        self.assertEqual(g.name, "child")
        self.assertNotEqual(g.to_dict(), Genome().to_dict())


if __name__ == "__main__":
    unittest.main()
