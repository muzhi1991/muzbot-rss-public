import os
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import TestCase, mock

from scripts import publish_guard as guard


class PublishGuardTest(TestCase):
    now = datetime(2026, 12, 12, 3, tzinfo=timezone.utc)

    def dates(self, a, b):
        return [self.now - timedelta(minutes=n) for n in (a, b)]

    def test_old_pair_is_due(self):
        self.assertTrue(guard.pair_due(self.dates(30, 29), self.now))

    def test_fresh_pair_or_one_recent_feed_defers_either_trigger(self):
        self.assertFalse(guard.pair_due(self.dates(2, 3), self.now))
        self.assertFalse(guard.pair_due(self.dates(24, 26), self.now))

    def test_wrong_clock_or_potentially_split_pair_blocks(self):
        for dates in (self.dates(-3, 0), self.dates(30, 50), self.dates(2, 10.5), []):
            with self.subTest(dates=dates), self.assertRaises(guard.UnsafePair):
                guard.pair_due(dates, self.now)

    def test_exact_staleness_boundary_is_due(self):
        self.assertTrue(guard.pair_due(self.dates(25, 26), self.now))

    def test_build_timestamp_requires_expected_nonempty_feed(self):
        timestamp = format_datetime(self.now)
        xml = f"<rss><channel><title>Expected</title><lastBuildDate>{timestamp}</lastBuildDate><item/></channel></rss>"
        self.assertEqual(guard.build_date(xml, "Expected"), self.now)
        with self.assertRaises(guard.UnsafePair):
            guard.build_date(xml, "Other")
        with self.assertRaises(guard.UnsafePair):
            guard.build_date(xml.replace("<item/>", ""), "Expected")
        with self.assertRaises(guard.UnsafePair):
            guard.build_date(xml.replace("+0000", ""), "Expected")

    def test_readback_rejects_same_id_and_does_not_request(self):
        session = mock.Mock()
        env = {"OVERSEAS_GIST_ID": "a" * 32, "ITHOME_GIST_ID": "a" * 32, "RSS_GIST_TOKEN": "fixture"}
        with self.assertRaises(guard.UnsafePair):
            guard.read_pair(env, session)
        session.get.assert_not_called()

    def test_readback_missing_response_or_redirect_fails_closed(self):
        session = mock.Mock()
        env = {"OVERSEAS_GIST_ID": "a" * 32, "ITHOME_GIST_ID": "b" * 32, "RSS_GIST_TOKEN": "fixture"}
        session.get.return_value.status_code = 302
        with self.assertRaises(guard.UnsafePair):
            guard.read_pair(env, session)
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def fixture_pair(self, ages, generation):
        return {
            name: (
                f'<?xml version="1.0" encoding="utf-8"?>'
                f'<rss><channel><title>{title}</title>'
                f'<lastBuildDate>{format_datetime(date)}</lastBuildDate>'
                f'<item><guid>unchanged</guid><title>{generation}</title></item></channel></rss>'
            ).encode("utf-8")
            for (name, (_, title)), date in zip(guard.FEEDS.items(), self.dates(*ages))
        }

    def seal(self, pair, directory, now):
        for name, xml in pair.items():
            (directory / (name + ".xml")).write_bytes(xml)
        with mock.patch.object(guard, "datetime") as clock:
            clock.now.return_value = now
            guard.seal_built(directory)
        return guard.read_built(directory)

    def test_different_generations_seven_minutes_apart_cannot_publish(self):
        before = self.fixture_pair((32, 32), "old")
        after = self.fixture_pair((25, 25), "new")
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            a = self.seal(before, path, self.now - timedelta(minutes=32))
            b = self.seal(after, path, self.now - timedelta(minutes=25))
            mixed = {"overseas": b["overseas"], "ithome": a["ithome"]}
            self.assertTrue(guard.validate_dates(mixed, self.now))
            for mode in ("true", "false"):
                with self.subTest(mode=mode), mock.patch.dict(os.environ, {"CHECK_RSS_DUE": mode}), \
                        mock.patch.object(guard, "read_pair", return_value=mixed), \
                        self.assertRaises(guard.UnsafePair):
                    guard.check_due(path / "baseline")
            self.assertFalse((path / "baseline").exists())

    def test_legacy_requires_exact_verified_pair_and_both_unmarked(self):
        old = self.fixture_pair((32, 32), "old")
        expected = guard.fingerprint(old)
        guard.validate_generation(old, expected)
        new = self.fixture_pair((25, 25), "new")
        with TemporaryDirectory() as tmp:
            marked = self.seal(new, Path(tmp), self.now - timedelta(minutes=25))
        for pair, pin in (
            (old, ""),
            (new, expected),
            ({"overseas": marked["overseas"], "ithome": old["ithome"]}, expected),
        ):
            with self.subTest(pin=bool(pin)), self.assertRaises(guard.UnsafePair):
                guard.validate_generation(pair, pin)

    def test_exact_new_or_fresh_pair_cannot_be_confused_with_post_edit(self):
        original = self.fixture_pair((2, 1), "first")
        with TemporaryDirectory() as tmp:
            marked = self.seal(original, Path(tmp), self.now)
        guard.validate_generation(marked)
        self.assertFalse(guard.validate_dates(marked, self.now))
        self.assertTrue(guard.validate_dates(marked, self.now + timedelta(minutes=30)))
        for name in guard.FEEDS:
            self.assertEqual(ET.tostring(ET.fromstring(original[name])),
                             ET.tostring(ET.fromstring(marked[name])))
        edited = dict(marked, overseas=marked["overseas"].replace(b"<title>first</title>", b"<title>edited</title>"))
        with self.assertRaises(guard.UnsafePair):
            guard.validate_generation(edited)

    def test_gate_and_immediate_prewrite_recheck_use_exact_baseline(self):
        live = self.fixture_pair((2, 1), "live")
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            output, baseline = path / "output", path / "baseline"
            with mock.patch.dict(os.environ, {
                "CHECK_RSS_DUE": "false",
                "RSS_LEGACY_PAIR_FINGERPRINT": guard.fingerprint(live),
                "GITHUB_OUTPUT": str(output),
            }), mock.patch.object(guard, "read_pair", return_value=live), \
                    mock.patch.object(guard, "datetime") as clock:
                clock.now.return_value = self.now
                guard.check_due(baseline)
                guard.recheck_before_write(baseline)
            self.assertEqual(output.read_text(), "due=true\n")
            changed = dict(live, ithome=self.fixture_pair((2, 1), "other")["ithome"])
            with mock.patch.object(guard, "read_pair", return_value=changed), self.assertRaises(guard.UnsafePair):
                guard.recheck_before_write(baseline)

    def test_verify_written_requires_exact_pair_bytes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            marked = self.seal(self.fixture_pair((2, 1), "live"), path, self.now)
            previous = self.fixture_pair((31, 30), "old")
            mixed = {"overseas": marked["overseas"], "ithome": previous["ithome"]}
            with mock.patch.object(guard.time, "sleep"), \
                    mock.patch.object(guard, "read_pair", side_effect=[mixed, marked]) as read:
                guard.verify_written(path)
                self.assertEqual(read.call_count, 2)
            with mock.patch.object(guard.time, "sleep"), \
                    mock.patch.object(guard, "read_pair", return_value=mixed) as read, \
                    self.assertRaises(guard.UnsafePair):
                guard.verify_written(path)
                self.assertEqual(read.call_count, 3)
