"""Collect hot posts from Reddit (JSON first, RSS fallback)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _from_json(session: requests.Session, sub: str, per_sub: int) -> list[dict[str, Any]]:
    url = f"https://www.reddit.com/r/{sub}/hot.json?limit={per_sub + 5}&raw_json=1"
    resp = session.get(url, timeout=12)
    resp.raise_for_status()
    data = resp.json()
    children = (data.get("data") or {}).get("children") or []
    items: list[dict[str, Any]] = []
    rank = 0
    for child in children:
        post = child.get("data") or {}
        if post.get("stickied"):
            continue
        rank += 1
        title = (post.get("title") or "").strip()
        permalink = post.get("permalink") or ""
        link = ("https://www.reddit.com" + permalink) if permalink.startswith("/") else (post.get("url") or "")
        if not title or not link:
            continue
        author = post.get("author") or "[deleted]"
        selftext = (post.get("selftext") or "").strip()
        desc = selftext if selftext else f"提交者：/u/{author} [link] [comments]"
        if len(desc) > 800:
            desc = desc[:797] + "…"
        created = post.get("created_utc")
        pub_dt = (
            datetime.fromtimestamp(float(created), tz=timezone.utc)
            if created
            else datetime.now(timezone.utc)
        )
        items.append(
            {
                "source": "reddit",
                "publisher": f"r/{sub}",
                "author": f"/u/{author}",
                "title": title,
                "link": link,
                "description": desc,
                "pub_dt": pub_dt,
                "reddit_rank": rank,
            }
        )
        if len(items) >= per_sub:
            break
    return items


def _from_rss(session: requests.Session, sub: str, per_sub: int) -> list[dict[str, Any]]:
    url = f"https://www.reddit.com/r/{sub}/hot/.rss?limit={per_sub}"
    resp = session.get(url, timeout=12)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)
    items: list[dict[str, Any]] = []
    rank = 0
    for entry in parsed.entries:
        rank += 1
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        author = (entry.get("author") or "").strip() or "unknown"
        if not author.startswith("/u/"):
            author = f"/u/{author}"
        summary = entry.get("summary") or entry.get("description") or ""
        summary = re.sub(r"<[^>]+>", " ", summary)
        summary = re.sub(r"\s+", " ", summary).strip()
        if len(summary) > 800:
            summary = summary[:797] + "…"
        pub_dt = datetime.now(timezone.utc)
        if entry.get("published_parsed"):
            t = entry["published_parsed"]
            pub_dt = datetime(*t[:6], tzinfo=timezone.utc)
        elif entry.get("published"):
            try:
                dt = parsedate_to_datetime(entry["published"])
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                pub_dt = dt.astimezone(timezone.utc)
            except Exception:
                pass
        items.append(
            {
                "source": "reddit",
                "publisher": f"r/{sub}",
                "author": author,
                "title": title,
                "link": link,
                "description": summary or f"提交者：{author} [link] [comments]",
                "pub_dt": pub_dt,
                "reddit_rank": rank,
            }
        )
        if len(items) >= per_sub:
            break
    return items


def collect_reddit(subs: list[str], per_sub: int = 10) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": UA,
            "Accept": "application/json, application/atom+xml, application/rss+xml, */*",
        }
    )

    for sub in subs:
        got: list[dict[str, Any]] = []
        err = None
        try:
            got = _from_json(session, sub, per_sub)
        except Exception as e:
            err = e
            # If host unreachable / timed out, skip RSS (same host)
            msg = str(e).lower()
            if "timed out" in msg or "name or service" in msg or "connection" in msg:
                print(f"[reddit] fail r/{sub}: {e}")
                continue
            try:
                got = _from_rss(session, sub, per_sub)
                err = None
            except Exception as e2:
                err = e2
        if err and not got:
            print(f"[reddit] fail r/{sub}: {err}")
        else:
            print(f"[reddit] r/{sub}: {len(got)} items")
        items.extend(got)
    return items
