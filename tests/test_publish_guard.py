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
