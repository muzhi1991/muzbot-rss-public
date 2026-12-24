"""Independent lifestyle feeds. Build uses no GitHub credentials."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import argparse
import re
import sys

import source_health

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "overseas-feed"))
from rss_writer import write_feed

# Keys are stable public subscription filenames.
SOURCES = {
    "sspai": ("少数派", "https://sspai.com/", ("https://sspai.com/feed",)),
    "ifanr": ("爱范儿", "https://www.ifanr.com/", ("https://www.ifanr.com/feed",)),
    "guokr": ("果壳", "https://www.guokr.com/scientific/", (
        "https://rsshub.bestblogs.dev/guokr/scientific",
        "https://wechat2rss.bestblogs.dev/feed/f6110e1e1dd6986dacc3aa77cc3ea15dbe00ebdc.xml")),
    "kepuchina": ("科普中国", "https://www.kepuchina.cn/", (
        "https://wechat2rss.bestblogs.dev/feed/54afcdd9db381d5e4a9469d08479b34b8a59d78c.xml",)),
    "smzdm": ("什么值得买 · 家电数码经验", "https://post.smzdm.com/", (
        "https://post.smzdm.com/feed",
        "https://rsshub.bestblogs.dev/smzdm/haowen/fenlei/shenghuodianqi")),
}
ALLOWED_HOSTS = {
    "sspai": {"sspai.com", "www.sspai.com"},
    "ifanr": {"ifanr.com", "www.ifanr.com"},
    "guokr": {"guokr.com", "www.guokr.com", "m.guokr.com", "mp.weixin.qq.com"},
    "kepuchina": {"www.kepuchina.cn", "mp.weixin.qq.com"},
    "smzdm": {"post.smzdm.com"},
}
DEALS = re.compile(r"领券|优惠券|限时(?:优惠|特价|抢购|折扣)|好价|神价|史低|手慢无|白菜价|必领|满减|下单立减|限免|补贴攻略|多款.*(?:直降|开抢)|爆料|到手价|返利")
EXPERIENCE = re.compile(r"实测|评测|横评|体验|对比|选购|怎么买|怎么选|避坑|踩坑|教程|指南|技巧|维修|清洁|折腾|改造|复盘|使用感受|实用|别裸更|升级.*(?:坑|问题)|保养|保姆级|网购.*(?:退货|维修)")

class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in {"script","style"}:
            self.hidden += 1
        if tag in {"p","br","div","li"}:
            self.parts.append(" ")
    def handle_endtag(self, tag):
        if tag in {"script","style"}:
            self.hidden = max(0, self.hidden-1)
    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def plain(value):
    p = Plain()
    p.feed(value or "")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", " ".join("".join(p.parts).split()))

def original_url(value, key):
    p = urlsplit(value)
    if p.scheme not in {"https","http"} or p.hostname not in ALLOWED_HOSTS[key] or p.username or p.password:
        return ""
    query = [(k,v) for k,v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"fbclid","gclid","spm","share_source"}]
    return urlunsplit((p.scheme,p.netloc,p.path,urlencode(sorted(query)),""))

def accepted_smzdm(title, categories, appliance_channel=False):
    if DEALS.search(title) or not EXPERIENCE.search(title):
        return False
    return appliance_channel or bool(categories & {"电脑数码","家用电器","生活电器","大家电","小家电","数码产品"})

class NoMatches(ValueError):
    """The source has fresh articles, but none meet the editorial criteria."""


def collect(key, url, now):
    raw = fetch(url)
    if re.search(br"<!\s*(?:doctype|entity)", raw, re.I):
        raise ValueError("unsafe XML")
    root = ET.fromstring(raw)
    if root.tag != "rss":
        raise ValueError("not RSS")
    name = SOURCES[key][0]
    rows = {}
    fresh_filtered = False
    for item in root.findall("./channel/item"):
        title = plain(item.findtext("title"))
        link = original_url((item.findtext("link") or "").strip(), key)
        try:
            dt = parsedate_to_datetime(item.findtext("pubDate") or "")
            if not dt.tzinfo:
                continue
            dt = dt.astimezone(timezone.utc)
        except (ValueError, TypeError, OverflowError):
            continue
        if not title or not link or not now-timedelta(days=14) <= dt <= now+timedelta(minutes=20):
            continue
        if key == "smzdm" and not accepted_smzdm(title, {plain(c.text) for c in item.findall("category")}, "shenghuodianqi" in url):
            if dt >= now - timedelta(days=4):
                fresh_filtered = True
            continue
        summary = plain(item.findtext("description"))
        rows.setdefault(link, dict(title=title, link=link, pub_dt=dt,
            author=plain(item.findtext("author") or item.findtext("{http://purl.org/dc/elements/1.1/}creator")),
            publisher=name, source="news", description=summary[:240] + ("…" if len(summary)>240 else ""),
            heat_score=0))
    items = sorted(rows.values(), key=lambda row: row["pub_dt"], reverse=True)[:10]
    if not items or items[0]["pub_dt"] < now-timedelta(days=4):
        if fresh_filtered:
            raise NoMatches()
        raise ValueError("empty or stale")
    return items

def fetch(url):
    with urlopen(Request(url, headers={"User-Agent":"Mozilla/5.0 (compatible; RSS reader)"}), timeout=16) as res:
        data = res.read(6_000_001)
    if len(data) > 6_000_000:
        raise ValueError("feed too large")
    return data

def generate(key, now):
    name, link, urls = SOURCES[key]
    errors = []
    for url in urls:
        try:
            rows = collect(key, url, now)
            supplemented = False
            if key == "smzdm" and url == urls[0] and len(rows) < 4:
                try:
                    extra = collect(key, urls[1], now)
                    merged = {r["link"]: r for r in extra}
                    merged.update({r["link"]: r for r in rows})
                    rows = sorted(merged.values(),key=lambda row:row["pub_dt"],reverse=True)[:10]
                    supplemented = True
                except (OSError,ValueError,ET.ParseError):
                    pass
        except (OSError, ValueError, ET.ParseError) as error:
            errors.append(type(error))
            continue
        result = write_feed(dict(title=name,link=link,description=name+" · 中文 RSS",language="zh-cn"),rows,now)
        tree = ET.fromstring(result)
        assert len(tree.findall("./channel/item")) == len(rows)
        return key, result, len(rows), "supplemented" if supplemented else ("backup" if url != urls[0] else "primary")
    status = "filtered" if NoMatches in errors else "unavailable"
    print(f"{key}: {status} ({', '.join(e.__name__ for e in errors)})", file=sys.stderr)
    return key, None, 0, status

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--require-all", action="store_true")
    mode.add_argument("--state", type=Path, help="Track outages for scheduled publication")
    args=parser.parse_args()
    args.output.mkdir(mode=0o700,parents=True,exist_ok=True)
    if any(args.output.iterdir()):
        sys.exit("Use an empty output directory")
    now=datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results=list(pool.map(lambda key:generate(key,now),SOURCES))
    for key,xml,n,backup in results:
        if xml is not None:
            (args.output / f"{key}.xml").write_text(xml,encoding="utf-8")
            print(f"{key}: {n} items ({backup})")
    ready = any(row[2] for row in results)
    failed = [key for key, _, _, status in results if status == "unavailable"]
    if args.state:
        source_health.report(args.state, failed, ready)
    elif (args.require_all and failed) or not ready:
        sys.exit("One or more required feeds unavailable")

if __name__ == "__main__":
    main()
