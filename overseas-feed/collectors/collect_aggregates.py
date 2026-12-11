"""Keyless Techmeme and VQV collectors for the isolated aggregate preview."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

import requests

TECHMEME = "https://www.techmeme.com/feed.xml"
VQV = "https://vqv.me/feed.json"
CHINESE_X = "https://ai-news.wangruofeng007.com/x-news/rss.xml"
CHINESE_X_BACKUP = "https://www.bestblogs.dev/feeds/rss?type=twitter&language=zh&category=ai&timeFilter=3d"
CHINESE_X_HANDLES = {"dotey", "shao__meng", "hylarucoder", "vista8", "oran_ge", "op7418"}
CHINESE_X_BACKUP_AUTHORS = {
    "宝玉": "dotey", "宝玉宝玉": "dotey", "meng shao": "shao__meng",
    "海拉鲁编程客": "hylarucoder", "向阳乔木": "vista8", "orange ai": "oran_ge",
    "歸藏": "op7418", "歸藏(guizang.ai)": "op7418",
}
CHINESE_X_MAX_AGE = timedelta(hours=72)
CHINESE_X_PER_AUTHOR = 2
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = timedelta(hours=48)
CLOCK_SKEW = timedelta(minutes=5)
CAPS = {"techmeme": 10, "vqv": 6, "chinese_x": 6}
MINIMUM = {"techmeme": 1, "vqv": 1}
X_DOMAINS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
X_PATH = re.compile(r"^/([A-Za-z0-9_]{1,15})/status/([0-9]{5,25})/?$")
TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid"}


def _link(value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    if any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (
            parts.scheme not in {"http", "https"} or not host
            or parts.username is not None or parts.password is not None
            or parts.port not in {None, 80, 443} or "." not in host
        ):
            return None
        return parts
    except ValueError:
        return None


def _post_parts(parts):
    if parts and parts.hostname in X_DOMAINS:
        return X_PATH.fullmatch(parts.path)
    return None


def identity(url):
    """Normalize only for duplicate detection, not for changing the click target."""
    parts = _link(url)
    if not parts:
        return None
    if post := _post_parts(parts):
        return "x", post.group(2)
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in TRACKING)
    return parts.hostname.removeprefix("www."), parts.path.rstrip("/"), urlencode(query)


def _fetch(url, accept):
    # No keys/cookies, bounded decompressed body. Only the configured public endpoint is fetched.
    with requests.Session() as s:
        s.trust_env = True  # Honor the runner's normal HTTPS egress configuration.
        s.auth = lambda request: request  # Never inherit .netrc credentials.
        with s.get(url, headers={"User-Agent": "rss-source-check/1.0", "Accept": accept},
                   timeout=(6, 10), stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("non-200 response")
            body = bytearray()
            expires = time.monotonic() + 17
            for block in response.iter_content(65536):
                if time.monotonic() > expires:
                    raise ValueError("read deadline")
                body.extend(block)
                if len(body) > MAX_BYTES:
                    raise ValueError("body too large")
            return bytes(body)


def _date(raw, now, parse, maximum_age=MAX_AGE):
    if not isinstance(raw, str):
        return None
    try:
        dt = parse(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    if not dt or dt.tzinfo is None:
        return None
    dt = dt.astimezone(timezone.utc)
    return dt if now - maximum_age <= dt <= now + CLOCK_SKEW else None


def _line(raw, maximum):
    if not isinstance(raw, str):
        return ""
    # Remove control characters which cannot be represented in RSS 2.0 XML.
    line = " ".join("".join(ch for ch in unescape(raw) if ord(ch) >= 32 or ch.isspace()).split())
    line = "".join(ch for ch in line if ord(ch) not in (0xFFFE, 0xFFFF)
                   and not 0xD800 <= ord(ch) <= 0xDFFF)
    return line if len(line) <= maximum else line[:maximum - 1] + "…"


class _StoryLink(HTMLParser):
    """Techmeme RSS puts the featured original article in a bold headline anchor."""
    def __init__(self):
        super().__init__()
        self.bold = 0
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag in {"b", "strong"}:
            self.bold += 1
        if tag == "a" and self.bold:
            href = dict(attrs).get("href")
            parts = _link(href)
            if (parts and not parts.hostname.removeprefix("www.").endswith("techmeme.com")
                    and parts.path not in {"", "/"}):
                self.urls.append(href)

    def handle_endtag(self, tag):
        if tag in {"b", "strong"} and self.bold:
            self.bold -= 1


def _rss(body):
    if b"<!doctype" in body.lower() or b"<!entity" in body.lower():
        raise ValueError("unexpected XML declarations")
    root = ElementTree.fromstring(body)
    if root.tag != "rss":
        raise ValueError("unexpected RSS structure")
    return root.findall("./channel/item")


def parse_techmeme(body, now):
    result = []
    for rank, node in enumerate(_rss(body)[:60], start=1):
        title = _line(node.findtext("title"), 220)
        dt = _date(node.findtext("pubDate"), now, parsedate_to_datetime)
        link = node.findtext("link") or ""
        story = _StoryLink()
        story.feed(node.findtext("description") or "")
        if story.urls:
            link = story.urls[0]
        elif not (_link(link) and _link(link).hostname in {"techmeme.com", "www.techmeme.com"}):
            continue
        if title and dt and _link(link):
            result.append({"source": "news", "publisher": "Techmeme", "author": "",
                           "title": title, "description": "", "link": link, "pub_dt": dt,
                           "source_weight": 1.15, "aggregate_source": "techmeme", "source_rank": rank})
    return result


def parse_vqv(body, now):
    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("unexpected JSON Feed structure")
    result = []
    for rank, row in enumerate(data["items"][:100], start=1):
        if not isinstance(row, dict):
            continue
        post = _post_parts(_link(row.get("external_url")))
        title = _line(row.get("title"), 160)
        dt = _date(row.get("date_published"), now, datetime.fromisoformat)
        if not post or not title or not dt:
            continue
        handle, post_id = post.groups()
        # Use the provider's short headline and original link, not its full digest or the X body.
        result.append({"source": "x", "publisher": "VQV · X", "author": f"@{handle}",
                       "title": title, "description": "", "link": f"https://x.com/{handle}/status/{post_id}",
                       "pub_dt": dt, "aggregate_source": "vqv", "source_rank": rank})
    return result


def parse_chinese_x(body, now):
    result = []
    for rank, node in enumerate(_rss(body)[:100], start=1):
        post = _post_parts(_link(node.findtext("link")))
        title = re.sub(r"^@[A-Za-z0-9_]{1,15}:\s*", "", _line(node.findtext("title"), 110))
        dt = _date(node.findtext("pubDate"), now, parsedate_to_datetime, CHINESE_X_MAX_AGE)
        if not post or not re.search(r"[\u3400-\u9fff]{2}", title) or title.startswith("RT @") or not dt:
            continue
        handle, post_id = post.groups()
        if handle.lower() not in CHINESE_X_HANDLES:
            continue
        result.append({"source": "x", "publisher": "中文 X 精选", "author": f"@{handle}",
                       "title": title, "description": "", "link": f"https://x.com/{handle}/status/{post_id}",
                       "pub_dt": dt, "aggregate_source": "chinese_x", "source_rank": rank})
    return result


def parse_chinese_x_backup(body, now):
    """Use the provider's digest permalink, not an inferred direct X author URL."""
    result = []
    for rank, node in enumerate(_rss(body)[:100], start=1):
        parts = _link(node.findtext("link"))
        handle = CHINESE_X_BACKUP_AUTHORS.get(_line(node.findtext("author"), 80).casefold())
        title = _line(node.findtext("title"), 110)
        dt = _date(node.findtext("pubDate"), now, parsedate_to_datetime, CHINESE_X_MAX_AGE)
        if not parts or parts.scheme != "https" or parts.hostname != "www.bestblogs.dev":
            continue
        status = re.fullmatch(r"/status/([0-9]{15,20})/?", parts.path)
        if not status or node.findtext("guid") != "RAW_" + status.group(1):
            continue
        if not handle or not title or not dt:
            continue
        # The feed's raw ID is also consistent with the X snowflake timestamp.
        ms = (int(status.group(1)) >> 22) + 1288834974657
        if abs(dt.timestamp() * 1000 - ms) > 120_000:
            continue
        result.append({
            "source": "x", "publisher": "中文 X 精选", "author": f"@{handle}",
            "title": title, "description": "来源：BestBlogs 推文选摘。",
            "link": f"https://www.bestblogs.dev/status/{status.group(1)}",
            "pub_dt": dt, "aggregate_source": "chinese_x", "source_rank": rank,
            "trusted_x_id": status.group(1),
        })
    return result


def collect_aggregates(now, include_chinese=False):
    def fetch_and_parse(name, url, accept, parse):
        try:
            items = parse(_fetch(url, accept), now)
        except (ValueError, ElementTree.ParseError, requests.RequestException) as e:
            raise ValueError(f"{name} has no verified feed snapshot ({type(e).__name__})") from None
        if not items:
            raise ValueError(f"{name} has no fresh valid items")
        print(f"[aggregate] {name}: {len(items)} fresh valid candidates")
        return items

    def fetch_chinese():
        for name, url, parser in (
            ("中文 X 精选 · 若风", CHINESE_X, parse_chinese_x),
            ("中文 X 精选 · BestBlogs", CHINESE_X_BACKUP, parse_chinese_x_backup),
        ):
            try:
                return fetch_and_parse(name, url, "application/rss+xml, application/xml, text/xml", parser)
            except ValueError as e:
                print(f"[aggregate] {e}")
        print("[aggregate] Chinese X optional feeds unavailable or stale; proceeding")
        return []

    with ThreadPoolExecutor(max_workers=3 if include_chinese else 2) as pool:
        feeds = [
            ("Techmeme", TECHMEME, "application/rss+xml, application/xml, text/xml", parse_techmeme),
            ("VQV", VQV, "application/feed+json, application/json", parse_vqv),
        ]
        tasks = [pool.submit(fetch_and_parse, *feed) for feed in feeds]
        if include_chinese:
            tasks.append(pool.submit(fetch_chinese))
        return [item for future in tasks for item in future.result()]


def select_aggregate_items(items, maximum):
    """Reserve both approved sources, then fill by rank; never let a source swamp the rest."""
    selected = []
    keys = set()
    counts = {}
    chinese_authors = {}
    ordered = sorted(items, key=lambda item: (
        item["heat_score"], item["pub_dt"], item["link"]), reverse=True)

    def add(item, chinese_author_cap=CHINESE_X_PER_AUTHOR):
        src = item.get("aggregate_source")
        key = ("x", item["trusted_x_id"]) if item.get("trusted_x_id") else identity(item["link"])
        if key is None or key in keys or counts.get(src, 0) >= CAPS.get(src, maximum):
            return False
        if src == "chinese_x":
            author = item["author"].lower()
            if chinese_authors.get(author, 0) >= chinese_author_cap:
                return False
            chinese_authors[author] = chinese_authors.get(author, 0) + 1
        keys.add(key)
        counts[src] = counts.get(src, 0) + 1
        selected.append(item)
        return True

    for src, minimum in MINIMUM.items():
        for item in ordered:
            if counts.get(src, 0) >= minimum:
                break
            if item.get("aggregate_source") == src and len(selected) < maximum:
                add(item)
        if counts.get(src, 0) < minimum:
            raise ValueError(f"{src} has no eligible unique item after filtering")

    # This lane supplements, never gates the pair. Reserve up to six fresh, distinct posts
    # when present. An original X post ID exists in the output at most once across lanes.
    for per_author_limit in (1, CHINESE_X_PER_AUTHOR):
        for item in ordered:
            if len(selected) >= maximum or counts.get("chinese_x", 0) >= CAPS["chinese_x"]:
                break
            if item.get("aggregate_source") == "chinese_x":
                add(item, chinese_author_cap=per_author_limit)
    for item in ordered:
        if len(selected) >= maximum:
            break
        add(item)
    return sorted(selected, key=lambda item: (
        item["heat_score"], item["pub_dt"], item["link"]), reverse=True)
