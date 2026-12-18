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
