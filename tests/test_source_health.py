import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "overseas-feed"))
import source_health as health

DAY = 86400


class HealthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "sources.json"
        self.outputs = self.state.with_suffix(".out")
        self.enterContext(patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.outputs)}))

    def test_elapsed_time_and_independent_recovery(self):
        def observe(days, *keys):
            return health.record(self.state, keys, now=1000 + days * DAY)
        self.assertEqual(observe(0, "smzdm"), [])
        self.assertEqual(observe(1, "smzdm"), [])
        self.assertEqual(observe(2, "smzdm", "guokr"), [])
        self.assertEqual(observe(3 - 1 / DAY, "smzdm", "guokr"), [])
        self.assertEqual(observe(3, "smzdm", "guokr"), ["smzdm"])
        self.assertEqual(observe(4, "guokr"), [])
        self.assertEqual(observe(5, "smzdm", "guokr"), ["guokr"])
        self.assertEqual(observe(6), [])
        self.assertEqual(observe(7, "guokr"), [])

    def test_only_temporary_source_errors_defer_the_pair(self):
        with patch.object(health, "output") as output:
            health.pair_status(self.state, 75)
            output.assert_any_call("ready", "false")
            start = self.state.read_bytes()
            for code in (1, 2, 124):
                with self.assertRaises(SystemExit) as err:
                    health.pair_status(self.state, code)
                self.assertEqual(err.exception.code, code)
                self.assertEqual(self.state.read_bytes(), start)
            health.pair_status(self.state, 0)
            output.assert_any_call("ready", "true")
            self.assertEqual(self.state.read_text(), "{}")

    def test_partial_and_total_outages_preserve_healthy_outputs(self):
        import lifestyle_rss
        output_dir = self.state.parent / "build"
        argv = ["lifestyle_rss.py", str(output_dir), "--state", str(self.state)]
        with patch.object(sys, "argv", argv), patch.object(lifestyle_rss, "generate") as generate:
            generate.side_effect = lambda key, now: (key, None, 0, "unavailable")
            with patch.object(health.time, "time", return_value=1000):
                lifestyle_rss.main()
            self.assertEqual(self.outputs.read_text(), "state_changed=true\nready=false\n")
            self.assertFalse(list(output_dir.glob("*.xml")))
            self.outputs.unlink()
            def partial(key, now):
                if key == "smzdm":
                    return key, None, 0, "filtered"
                if key == "guokr":
                    return key, None, 0, "unavailable"
                return key, "<rss/>", 1, "primary"
            generate.side_effect = partial
            with patch.object(health.time, "time", return_value=1000 + 3 * DAY):
                lifestyle_rss.main()
            self.assertEqual(self.outputs.read_text(), "state_changed=true\nready=true\noverdue=guokr\n")
            self.assertEqual({p.stem for p in output_dir.glob("*.xml")}, {"sspai", "ifanr", "kepuchina"})

    def test_missing_it_home_ranking_and_aggregate_are_temporary(self):
        import runpy
        root = Path(__file__).resolve().parents[1]
        with patch.object(sys, "path", sys.path.copy()), \
             patch("collectors.collect_news.collect_news", return_value=[{"publisher": "IT之家"}]), \
             patch("collectors.collect_reddit.collect_reddit", return_value=[]), \
             patch("collectors.collect_aggregates.collect_aggregates", side_effect=ValueError("no fresh items")):
            for folder, flag in (("ithome-feed", "--require-both"), ("overseas-feed", "--aggregates")):
                script = root / folder / "generate_feed.py"
                with patch.object(sys, "argv", [str(script), flag]), self.assertRaises(SystemExit) as err:
                    runpy.run_path(str(script), run_name="__main__")
                self.assertEqual(err.exception.code, os.EX_TEMPFAIL)
