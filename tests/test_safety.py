import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fetch_x
import push_gist
import requests

DUMMY_ID = "0123456789abcdef0123456789abcdef"
DUMMY_TOKEN = "dummy-token-private-placeholder"


class PublishTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.feed = Path(directory.name) / "test.xml"
        self.feed.write_text("<rss><channel><item/></channel></rss>", encoding="utf-8")
        self.args = ["--feed", "overseas", "--file", str(self.feed)]

    def run_cli(self, *args):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            result = push_gist.main([*self.args, *args])
        self.assertNotIn(DUMMY_ID, log.getvalue())
        self.assertNotIn(DUMMY_TOKEN, log.getvalue())
        return result

    @patch.dict(os.environ, {"OVERSEAS_GIST_ID": DUMMY_ID, "RSS_GIST_TOKEN": DUMMY_TOKEN}, clear=True)
    @patch.object(push_gist.requests, "patch")
    def test_dry_run_never_contacts_github(self, send):
        self.assertEqual(self.run_cli("--dry-run"), 0)
        send.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(push_gist.requests, "patch")
    def test_no_target_no_write(self, send):
        self.assertEqual(self.run_cli(), 2)
        send.assert_not_called()

    @patch.dict(os.environ, {"OVERSEAS_GIST_ID": DUMMY_ID, "RSS_GIST_TOKEN": DUMMY_TOKEN}, clear=True)
    @patch.object(push_gist.requests, "patch")
    def test_response_does_not_reach_log(self, send):
        for status, expected in [(200, 0), (403, 3), (302, 3)]:
            send.return_value = Mock(status_code=status, text=DUMMY_ID + DUMMY_TOKEN)
            self.assertEqual(self.run_cli(), expected)
            self.assertFalse(send.call_args.kwargs["allow_redirects"])

    @patch.dict(os.environ, {"OVERSEAS_GIST_ID": DUMMY_ID, "RSS_GIST_TOKEN": DUMMY_TOKEN}, clear=True)
    @patch.object(push_gist.requests, "patch")
    def test_send_does_not_normalize_pair_bytes(self, send):
        xml = b"<rss>\r\n<channel><item/></channel>\r\n</rss>\n<!-- pair -->\n"
        self.feed.write_bytes(xml)
        send.return_value = Mock(status_code=200)
        self.assertEqual(self.run_cli(), 0)
        actual = send.call_args.kwargs["json"]["files"]["feed.xml"]["content"]
        self.assertEqual(actual.encode("utf-8"), xml)

    @patch.dict(os.environ, {"OVERSEAS_GIST_ID": DUMMY_ID, "RSS_GIST_TOKEN": DUMMY_TOKEN}, clear=True)
    @patch.object(push_gist.time, "sleep")
    @patch.object(push_gist.requests, "patch", side_effect=requests.Timeout(DUMMY_ID + DUMMY_TOKEN))
    def test_transport_error_does_not_reach_log(self, send, sleep):
        self.assertEqual(self.run_cli(), 3)
        self.assertEqual(send.call_count, 3)

    @patch.object(push_gist.requests, "patch")
    def test_empty_feed_does_not_publish(self, send):
        self.feed.write_text("<rss><channel/></rss>", encoding="utf-8")
        self.assertEqual(self.run_cli(), 1)
        send.assert_not_called()


class SourceTests(unittest.TestCase):
    def test_drop_bad_metrics_and_other_authors_and_trim(self):
        def row(pid, ts, views=42, who="example"):
            return {"id": pid, "text": "example body", "created_timestamp": ts,
                    "views": views, "replies": 2, "author": {"screen_name": who}}
        rows = [row("123", 200), row("234", 300), row("345", 400, None),
                row("456", 500, 42, "different"), row("234", 300)]
        self.assertEqual([x["id"] for x in fetch_x.normalize(rows, "example", 1)], ["234"])


if __name__ == "__main__":
    unittest.main()
