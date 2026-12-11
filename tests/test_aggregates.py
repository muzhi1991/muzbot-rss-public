from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "overseas-feed"))
from collectors import collect_aggregates as agg
from heat import apply_heat
from rss_writer import write_feed

NOW = datetime(2026, 12, 11, 9, tzinfo=timezone.utc)


def rss(*entries):
    parts = ['<rss><channel>']
    for title, link, date, description in entries:
        parts.append('<item><title>' + escape(title) + '</title><link>' + escape(link)
                     + '</link><pubDate>' + escape(date) + '</pubDate><description>'
                     + escape(description) + '</description></item>')
    return (''.join(parts) + '</channel></rss>').encode()


def date(age=0):
    return format_datetime(NOW - timedelta(hours=age))


def entry(i, age=0, host="x.com", handle="builder"):
    return {"title": f"Engineering story {i}", "external_url": f"https://{host}/{handle}/status/{i}?s=20",
            "summary": "NOT FOR REPUBLISHING " * 40, "date_published": (NOW - timedelta(hours=age)).isoformat()}


def vqv(*entries):
    return json.dumps({"items": entries}).encode()


def tech_body():
    return rss(("Techmeme headlines", "https://www.techmeme.com/261211/p5#a261211p5", date(1),
                '<A HREF="https://outlet.example/logo"><IMG></A>'
                '<B><A HREF="https://outlet.example/story?utm_source=t">headline</A></B>'
                'NOT FOR REPUBLISHING'))


class AggregatePreviewTests(unittest.TestCase):
    def test_techmeme_original_not_cluster_or_image(self):
        rows = agg.parse_techmeme(tech_body(), NOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["link"], "https://outlet.example/story?utm_source=t")
        self.assertEqual(rows[0]["description"], "")
        self.assertEqual(agg.identity(rows[0]["link"]), agg.identity("http://www.outlet.example/story"))

    def test_vqv_relays_only_valid_original_x_status_links(self):
        content = vqv(entry(12345, host="twitter.com"), entry(23456, host="example.org"),
                      entry(34567, age=48), entry(45678, age=49), entry(56789, age=-1),
                      {**entry(67890), "date_published": "bad-date"})
        rows = agg.parse_vqv(content, NOW)
        self.assertEqual([r["link"] for r in rows], ["https://x.com/builder/status/12345",
                                                     "https://x.com/builder/status/34567"])
        apply_heat(rows[0], NOW)
        rendered = write_feed({}, rows[:1], NOW)
        self.assertNotIn("NOT FOR REPUBLISHING", rendered)
        self.assertNotIn("<impressions>", rendered)
        self.assertNotIn("<replies>", rendered)
        self.assertGreater(rows[0]["heat_score"], 0)

    def test_chinese_optional_allowlist_and_age(self):
        rows = agg.parse_chinese_x(rss(
            ("中文一手实测", "https://x.com/vista8/status/12345", date(71), "full text"),
            ("too old", "https://x.com/dotey/status/23456", date(73), ""),
            ("not approved", "https://x.com/other/status/34567", date(2), ""),
        ), NOW)
        self.assertEqual([r["author"] for r in rows], ["@vista8"])
        self.assertEqual(rows[0]["description"], "")

    def test_shared_id_dedup_and_lane_bounds(self):
        tech = agg.parse_techmeme(tech_body(), NOW)
        social = agg.parse_vqv(vqv(*(entry(i) for i in range(12345,12358))), NOW)
        chinese = agg.parse_chinese_x(rss(*[
            ("中文工程实测", f"https://x.com/{author}/status/{i}", date(), "")
            for author in ("dotey", "vista8","oran_ge","op7418") for i in range(12345,12354)
        ]), NOW)
        for row in tech + social + chinese:
            apply_heat(row, NOW)
        result = agg.select_aggregate_items(tech + social + chinese, 30)
        ids = [agg.identity(row["link"]) for row in result]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sum(r.get("aggregate_source") == "vqv" for r in result), 6)
        zh = [r["author"].lower() for r in result if r.get("aggregate_source") == "chinese_x"]
        self.assertTrue(zh)
        self.assertLessEqual(len(zh), 6)
        self.assertTrue(all(zh.count(a) <= 2 for a in set(zh)))

    def test_required_snapshot_failure_and_optional_failure(self):
        def fetch(url, _):
            return {agg.TECHMEME: tech_body(), agg.VQV: vqv(entry(12345)),
                    agg.CHINESE_X: b"no feed"}[url]
        with patch.object(agg, "_fetch", side_effect=fetch):
            self.assertEqual(len(agg.collect_aggregates(NOW, include_chinese=True)), 2)
        with patch.object(agg, "_fetch", side_effect=lambda url, _: (
                tech_body() if url == agg.TECHMEME else vqv(entry(12345, age=80)))):
            with self.assertRaisesRegex(ValueError, "VQV has no fresh valid items"):
                agg.collect_aggregates(NOW)
        with patch.object(agg, "_fetch", side_effect=lambda url, _: (
                tech_body() if url == agg.TECHMEME else b"<!doctype html><html>invalid</html>")):
            with self.assertRaisesRegex(ValueError, "VQV has no verified feed snapshot"):
                agg.collect_aggregates(NOW)
        with self.assertRaisesRegex(ValueError, "vqv has no eligible"):
            rows = agg.parse_techmeme(tech_body(), NOW)
            apply_heat(rows[0], NOW)
            agg.select_aggregate_items(rows, 30)
