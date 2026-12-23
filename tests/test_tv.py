import http.client
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from cw.sim import run_round
from cw.tv import server, story
from cw.tv.community import Community
from cw.tv.director import record_episode

EVENT_TYPES = {"a", "f", "al", "ac", "lk", "ul", "is", "ui", "bk", "x", "r", "c", "s", "ff"}


class Recording(unittest.TestCase):
    def test_same_inputs_same_recording(self):
        a = record_episode("ghost", "balanced", 1)
        b = record_episode("ghost", "balanced", 1)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_frames_are_well_formed_and_time_moves_forward(self):
        ep = record_episode("spray", "paranoid", 5)
        self.assertEqual(ep["start"]["k"], "start")
        self.assertEqual(ep["end"]["k"], "end")
        last_rt = -1.0
        for f in ep["frames"]:
            self.assertGreaterEqual(f["rt"], last_rt)
            last_rt = f["rt"]
            for ev in f["ev"]:
                self.assertIn(ev[0], EVENT_TYPES)
        self.assertGreaterEqual(ep["end"]["rt"], last_rt)

    def test_the_show_reports_the_same_result_as_a_plain_round(self):
        for red, blue, seed in (("brute", "balanced", 2), ("insider", "sleepy", 2), ("ghost", "balanced", 3)):
            ep = record_episode(red, blue, seed)
            plain = run_round(red, blue, seed)
            self.assertEqual(ep["result"]["outcome"], plain["outcome"], (red, blue, seed))
            self.assertAlmostEqual(ep["result"]["exfil_mb"], plain["exfil_mb"], places=1)

    def test_fit_seconds_lands_close_when_it_can(self):
        ep = record_episode("ghost", "balanced", 1, fit_seconds=30)
        self.assertLess(abs(ep["duration"] - 30), 4)

    def test_long_episodes_are_capped(self):
        ep = record_episode("ghost", "balanced", 3, profile="reel", fit_seconds=None)
        self.assertLessEqual(ep["duration"], 61)

    def test_start_message_keeps_the_answer_key_out_of_the_users_list(self):
        ep = record_episode("brute", "balanced", 1)
        for u in ep["start"]["users"]:
            self.assertNotIn("pw_rank", u)

    def test_every_playbook_and_team_has_a_story(self):
        from cw.genome import PRESETS as BLUE
        from cw.red import PRESETS as RED
        for r in RED:
            self.assertTrue(story.RED[r]["hook"])
        for b in BLUE:
            self.assertTrue(story.BLUE[b]["name"])


class SuggestionBox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = Community(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ideas_stay_hidden_until_approved(self):
        ok, _, code = self.c.submit("Add a printer-spying bot", "Sam", "1.2.3.4", now=1000)
        self.assertTrue(ok)
        self.assertEqual(code, 200)
        self.assertEqual(self.c.public_items(), [])
        self.assertEqual(len(self.c.listing()), 1)
        self.assertTrue(self.c.set_status(1, "planned"))
        self.assertEqual(self.c.public_items()[0]["status"], "planned")
        self.c.set_status(1, "rejected")
        self.assertEqual(self.c.public_items(), [])

    def test_rate_limits(self):
        self.assertTrue(self.c.submit("first idea here", "", "9.9.9.9", now=1000)[0])
        ok, _, code = self.c.submit("second one too soon", "", "9.9.9.9", now=1005)
        self.assertFalse(ok)
        self.assertEqual(code, 429)
        self.assertTrue(self.c.submit("another sender is fine", "", "8.8.8.8", now=1005)[0])
        for i in range(12):
            self.c.submit(f"idea number {i} from a chatty person", "", "7.7.7.7", now=2000 + i * 30)
        self.assertEqual(len([r for r in self.c.listing() if r["who"] == self.c.listing()[-1]["who"]]), 10)

    def test_text_is_cleaned_and_limited(self):
        self.c.submit("  hello\x00‮   world \n\n again  " + "x" * 400, "N" * 80, "1.1.1.1", now=1)
        rec = self.c.listing()[0]
        self.assertNotIn("\x00", rec["text"])
        self.assertNotIn("‮", rec["text"])
        self.assertLessEqual(len(rec["text"]), 280)
        self.assertLessEqual(len(rec["name"]), 24)
        self.assertEqual(self.c.submit("hi", "", "2.2.2.2", now=2)[2], 400)

    def test_stale_rate_limit_keys_are_pruned(self):
        self.c.submit("first idea from old visitor", "", "1.1.1.1", now=1000)
        self.assertEqual(len(self.c.hits), 1)
        self.c.submit("idea a day later from someone else", "", "2.2.2.2", now=1000 + 90000)
        self.assertEqual(len(self.c.hits), 1)

    def test_the_stored_record_never_contains_the_raw_address(self):
        self.c.submit("a perfectly fine idea", "", "203.0.113.77", now=1)
        with open(os.path.join(self.tmp.name, "suggestions.jsonl")) as f:
            self.assertNotIn("203.0.113.77", f.read())

    def test_bad_status_is_refused(self):
        self.c.submit("a perfectly fine idea", "", "1.1.1.1", now=1)
        with self.assertRaises(ValueError):
            self.c.set_status(1, "bogus")
        self.assertFalse(self.c.set_status(42, "planned"))


class Hubbing(unittest.TestCase):
    def test_one_visitor_cannot_fill_the_room(self):
        with tempfile.TemporaryDirectory() as d:
            hub = server.Hub(d, max_viewers=50)
            qs = [hub.add("1.1.1.1") for _ in range(4)]
            self.assertTrue(all(q is not None for q in qs))
            self.assertIsNone(hub.add("1.1.1.1"))
            self.assertIsNotNone(hub.add("2.2.2.2"))
            hub.remove(qs[0], "1.1.1.1")
            self.assertIsNotNone(hub.add("1.1.1.1"))

    def test_a_slow_viewer_is_dropped_not_waited_for(self):
        with tempfile.TemporaryDirectory() as d:
            hub = server.Hub(d, max_viewers=5)
            q = hub.add("3.3.3.3")
            for i in range(500):
                hub.broadcast({"k": "hud", "i": i})
            items = []
            while not q.empty():
                items.append(q.get_nowait())
            self.assertIn(None, items)                                      # the stop signal was queued

    def test_concurrent_broadcast_and_season_updates_are_safe(self):
        with tempfile.TemporaryDirectory() as d:
            hub = server.Hub(d, max_viewers=5)
            hub.add("4.4.4.4")
            errors = []

            def writer():
                try:
                    for i in range(200):
                        hub.record({"blue": f"team{i % 5}", "outcome": "contained" if i % 2 else "exfil"})
                        hub.broadcast(hub.hud())
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=writer) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])

    def test_runner_stops_early_when_signaled(self):
        from cw.tv.director import EpisodeRunner
        runner = EpisodeRunner("ghost", "balanced", 1, profile="live")
        msgs = []
        calls = [0]

        def stop_soon():
            calls[0] += 1
            return calls[0] > 3

        runner.run(msgs.append, sleep=lambda s: None, should_stop=stop_soon)
        self.assertEqual([m["k"] for m in msgs], ["start"])
        self.assertTrue(runner.finished)


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.hub = server.Hub(cls.tmp.name, max_viewers=1)
        cls.community = Community(cls.tmp.name)
        handler = server.make_handler(cls.hub, cls.community, os.path.join(cls.tmp.name, "episodes"))
        cls.httpd = server.Server(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def test_pages_and_security_headers(self):
        st, h, body = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"CUBICLE", body)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.req("GET", "/app.js")[0], 200)
        self.assertEqual(self.req("GET", "/iso.js")[0], 200)

    def test_nothing_outside_the_web_folder_is_served(self):
        for path in ("/../server.py", "/cw/tv/server.py", "/episodes/../../x.json", "/data/suggestions.jsonl", "/.salt"):
            self.assertEqual(self.req("GET", path)[0], 404, path)

    def test_suggest_endpoint_rules(self):
        js = {"Content-Type": "application/json"}
        ok = self.req("POST", "/api/suggest", json.dumps({"text": "a new attacker please"}), js)
        self.assertEqual(ok[0], 200)
        self.assertEqual(self.req("POST", "/api/suggest", "text=plain", {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.req("POST", "/api/suggest", "{bad", js)[0], 400)
        self.assertEqual(self.req("POST", "/api/suggest", json.dumps({"text": "x" * 6000}), js)[0], 413)
        before = len(self.community.listing(None))
        trap = self.req("POST", "/api/suggest", json.dumps({"text": "buy cheap pills now", "website": "http://x"}), js)
        self.assertEqual(trap[0], 200)
        self.assertEqual(len(self.community.listing(None)), before)       # silently dropped
        self.assertEqual(json.loads(self.req("GET", "/api/community")[2])["items"], [])

    def test_viewer_cap(self):
        first = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        first.request("GET", "/stream")
        r1 = first.getresponse()
        self.assertEqual(r1.status, 200)
        self.assertEqual(r1.getheader("Content-Type"), "text/event-stream")
        r1.fp.readline()                                                    # "retry: 3000"
        self.assertEqual(self.req("GET", "/stream")[0], 503)
        first.close()


if __name__ == "__main__":
    unittest.main()
