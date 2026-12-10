"""Load X/Twitter posts from a local JSON file created by a compatible collector.

Expected JSON shape (list or {"posts": [...]}):
[
  {
    "id": "2114184998651822094",
    "text": "...",
    "created_at": "2026-10-25T02:39:17.000Z",
    "author": {"name": "Elon Musk", "username": "elonmusk"},
    "public_metrics": {
      "impression_count": 6119958,
      "like_count": 110950,
      "retweet_count": 6350,
      "reply_count": 8701,
      "quote_count": 4210
    }
  }
]
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "x_posts.json"


def _parse_dt(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(timezone.utc)
    raw = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


def collect_x(path: Path | str | None = None, accounts: list[str] | None = None) -> list[dict[str, Any]]:
    path = Path(path) if path else DEFAULT_PATH
    if not path.exists():
        print(f"[x] no file at {path}; skipping (see README.md)")
        return []

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[x] bad JSON {path}: {e}")
        return []

    posts = raw.get("posts") if isinstance(raw, dict) else raw
    if not isinstance(posts, list):
        print("[x] expected list or {posts: [...]}")
        return []

    allow = {a.lower() for a in (accounts or [])} if accounts else None
    items: list[dict[str, Any]] = []
    for p in posts:
        author = p.get("author") or {}
        username = (author.get("username") or p.get("username") or "").lstrip("@")
        if allow and username.lower() not in allow:
            continue
        name = author.get("name") or username or "Unknown"
        pid = str(p.get("id") or "")
        text = (p.get("text") or p.get("full_text") or "").strip()
        if not pid or not text:
            continue
        link = p.get("url") or f"https://x.com/{username}/status/{pid}"
        metrics = p.get("public_metrics") or p.get("metrics") or {}
        items.append(
            {
                "source": "x",
                "publisher": "X",
                "author": f"{name} (@{username})",
                "title": text.replace("\n", " ").strip()[:120],
                "link": link,
                "description": text,
                "pub_dt": _parse_dt(p.get("created_at")),
                "impressions": int(metrics.get("impression_count") or metrics.get("impressions") or 0),
                "likes": int(metrics.get("like_count") or metrics.get("likes") or 0),
                "reposts": int(metrics.get("retweet_count") or metrics.get("reposts") or 0),
                "replies": int(metrics.get("reply_count") or metrics.get("replies") or 0),
                "quotes": int(metrics.get("quote_count") or metrics.get("quotes") or 0),
            }
        )
    print(f"[x] loaded {len(items)} posts from {path}")
    return items
