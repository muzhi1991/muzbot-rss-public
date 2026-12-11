"""Collect items from news RSS feeds."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _parse_dt(entry: dict) -> datetime:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def _author(entry: dict) -> str:
    if entry.get("author"):
        return entry["author"].strip()
    authors = entry.get("authors") or []
    names = [a.get("name", "").strip() for a in authors if a.get("name")]
    return ", ".join(names)


def _fetch_entries(session: requests.Session, url: str) -> list:
    # RSSHub fetches multiple upstream pages for this route. Retry transient
    # failures on the known loopback route, not arbitrary public sources.
    ranking = url == "http://127.0.0.1:1200/ithome/ranking/24h"
    delays = (0, 2, 5) if ranking else (0,)
    for delay in delays:
        if delay:
            time.sleep(delay)
        try:
            resp = session.get(url, timeout=(4, 12) if ranking else 25)
            resp.raise_for_status()
            break
        except requests.HTTPError as exc:
            if delay == delays[-1] or exc.response.status_code not in {502, 503, 504}:
                raise
        except (requests.Timeout, requests.ConnectionError):
            if delay == delays[-1]:
                raise
    # Bloomberg sometimes 200-redirects to HTML
    ctype = (resp.headers.get("content-type") or "").lower()
    if "html" in ctype and "xml" not in ctype and "rss" not in ctype and "atom" not in ctype:
        raise RuntimeError(f"non-feed content-type {ctype} for {resp.url}")
    parsed = feedparser.parse(resp.content)
    if not parsed.entries:
        raise RuntimeError(f"no entries from {resp.url}")
    return list(parsed.entries)


def collect_news(feeds: list[dict], per_feed: int = 8) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": UA,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        }
    )

    for feed in feeds:
        name = feed["name"]
        url = feed["url"]
        weight = float(feed.get("weight", 1.0))
        entries = []
        try:
            entries = _fetch_entries(session, url)
        except Exception as e:
            fb = feed.get("fallback_url")
            if fb:
                try:
                    print(f"[news] {name} primary fail ({e}); trying fallback")
                    entries = _fetch_entries(session, fb)
                except Exception as e2:
                    print(f"[news] fail {name}: {e2}")
                    continue
            else:
                print(f"[news] fail {name}: {e}")
                continue

        count = 0
        for entry in entries:
            if count >= per_feed:
                break
            link = (entry.get("link") or "").strip()
            title = (entry.get("title") or "").strip()
            if not link or not title:
                continue
            # Skip coupon/promo-code listicles (Wired main RSS often leads with these)
            if re.search(
                r"promo codes?|discount codes?|coupon codes?|/promo-code|/discount-code",
                f"{title} {link}",
                re.I,
            ):
                continue
            # Google News titles often "Title - Bloomberg"
            if " - " in title and name.lower().split()[0] in title.lower().split(" - ")[-1].lower():
                title = " - ".join(title.split(" - ")[:-1]).strip() or title
            summary = entry.get("summary") or entry.get("description") or title
            summary = re.sub(r"<[^>]+>", " ", summary)
            summary = re.sub(r"\s+", " ", summary).strip()
            if len(summary) > 800:
                summary = summary[:797] + "…"

            items.append(
                {
                    "source": "news",
                    "publisher": name,
                    "author": _author(entry),
                    "title": title,
                    "link": link,
                    "description": summary or title,
                    "pub_dt": _parse_dt(entry),
                    "source_weight": weight,
                }
            )
            count += 1
        print(f"[news] {name}: {count} items")
    return items
