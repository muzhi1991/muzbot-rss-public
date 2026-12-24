import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import lifestyle_rss as rss

class Lifestyle(unittest.TestCase):
    def test_selective(self):
        self.assertTrue(rss.accepted_smzdm("扫地机实测",{"家用电器"}))
        self.assertFalse(rss.accepted_smzdm("扫地机实测领券",{"家用电器"}))
        self.assertFalse(rss.accepted_smzdm("汽车实测",{"汽车消费"}))

    def test_format_and_dedup(self):
        now = datetime(2026,12,18,4,0,tzinfo=timezone.utc)
        item = '<item><title>实测 &amp; 推荐</title><link>https://sspai.com/post/1?utm_source=test</link><description>&lt;b&gt;要点&lt;/b&gt;</description><pubDate>Fri, 18 Dec 2026 03:00:00 +0000</pubDate></item>'
        with patch.object(rss,"fetch",return_value=("<rss><channel>"+item*2+"</channel></rss>").encode()):
            _, xml, count, _ = rss.generate("sspai",now)
        root = ET.fromstring(xml)
        self.assertEqual((root.tag, root.get("version"), count), ("rss","2.0",1))
        row = root.find("./channel/item")
        self.assertEqual(row.findtext("link"),row.findtext("guid"))
        self.assertEqual(row.find("guid").get("isPermaLink"),"true")
        self.assertEqual(row.findtext("description"),"要点")
        self.assertEqual(row.findtext("heat/heat_score"),"0")
        self.assertEqual([a.tag for a in row], ["title","link","guid","pubDate","author","publisher","source","description","heat"])

    def test_third_party_cannot_inject_unrelated_links(self):
        self.assertEqual(rss.original_url("https://example.org/offer","guokr"),"")
        self.assertEqual(rss.original_url("https://mp.weixin.qq.com/s?__biz=abc&mid=1","guokr"),
                         "https://mp.weixin.qq.com/s?__biz=abc&mid=1")

    def test_fresh_but_filtered_is_not_an_outage_even_if_backup_times_out(self):
        now = datetime(2026, 12, 18, 4, tzinfo=timezone.utc)
        feed = """<rss><channel><item><title>领券优惠</title>
            <link>https://post.smzdm.com/p/1</link>
            <pubDate>Fri, 18 Dec 2026 03:00:00 +0000</pubDate></item></channel></rss>""".encode()
        with patch.object(rss, "fetch", side_effect=[feed, TimeoutError()]):
            self.assertEqual(rss.generate("smzdm", now), ("smzdm", None, 0, "filtered"))
        # A stale snapshot or a malformed response cannot prove recovery.
        later = datetime(2026, 12, 24, 4, tzinfo=timezone.utc)
        for raw in (feed, b"invalid", b"<rss><channel/></rss>"):
            with patch.object(rss, "fetch", side_effect=[raw, TimeoutError()]):
                self.assertEqual(rss.generate("smzdm", later)[3], "unavailable")
