import ast
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from cw import adapt
from cw.genome import PRESETS as BLUE
from cw.red import PRESETS as RED
from cw.sim import run_round


class Adaptive(unittest.TestCase):
    def brain(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return adapt.Brain(os.path.join(d.name, "brain.json"))

    def test_no_memory_means_the_playbook_as_written(self):
        b = self.brain()
        for red in RED:
            self.assertEqual(b.choose(red, "balanced", 5), {})
            self.assertEqual(adapt.fight(red, "balanced", 5)[1], run_round(red, "balanced", 5))

    def test_same_memory_and_seed_give_the_same_choice_after_reload(self):
        b = self.brain()
        adapt.train(b, "insider", "balanced", 30)
        self.assertTrue(b.save())
        again = adapt.Brain(b.path)
        for seed in range(20):
            self.assertEqual(b.choose("insider", "balanced", seed), again.choose("insider", "balanced", seed))

    def test_it_learns_to_beat_a_team_it_used_to_lose_to(self):
        b = self.brain()
        adapt.train(b, "insider", "balanced", 150)
        knobs = b.champion("insider", "balanced")
        unseen = range(5000, 5012)
        before = sum(adapt.fight("insider", "balanced", s)[1]["red_win"] for s in unseen)
        after = sum(adapt.fight("insider", "balanced", s, knobs)[1]["red_win"] for s in unseen)
        self.assertGreater(after, before + 4)

    def test_every_allowed_setting_runs_and_describes_itself(self):
        for red, space in adapt.SPACE.items():
            for name, values in space.items():
                self.assertIn(getattr(RED[red], name), values, (red, name))
                for v in values:
                    r, res = adapt.fight(red, "balanced", 3, {name: v})
                    self.assertTrue(0 <= adapt.reward(r.red, r.end) <= 1)
                    self.assertEqual(bool(adapt.describe(red, {name: v})), v != getattr(RED[red], name), (red, name, v))

    def test_a_damaged_memory_file_is_ignored(self):
        b = self.brain()
        with open(b.path, "w") as f:
            f.write("{not json")
        self.assertEqual(adapt.Brain(b.path).pairs, {})

    def test_learner_never_reads_what_the_defenders_know(self):
        with open(adapt.__file__) as f:
            tree = ast.parse(f.read())
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        for hidden in ("truth", "team", "bus", "referee", "alerts", "genome"):
            self.assertNotIn(hidden, attrs)


if __name__ == "__main__":
    unittest.main()
