#!/usr/bin/env python3
"""Fetch a small number of public posts from FxEmbed, without credentials."""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

API = "https://api.fxtwitter.com/2/profile/{}/statuses"


def valid_count(value):
    return type(value) is int and value >= 0


def normalize(rows, handle, limit):
    posts = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        author = row.get("author")
        if not isinstance(author, dict) or str(author.get("screen_name", "")).lower() != handle.lower():
            continue
        post_id, body, ts = row.get("id"), row.get("text"), row.get("created_timestamp")
        if not (re.fullmatch(r"[0-9]{1,30}", str(post_id)) and isinstance(body, str) and body.strip()):
            continue
        if not (valid_count(ts) and 0 < ts < 4_102_444_800):
            continue
        views, replies = row.get("views"), row.get("replies")
        if not (valid_count(views) and valid_count(replies)):
            continue
        metrics = {"impression_count": views, "reply_count": replies}
        for field, api_name in [("like_count", "likes"), ("retweet_count", "reposts"), ("quote_count", "quotes")]:
            if valid_count(row.get(api_name)):
                metrics[field] = row[api_name]
        name = author.get("name")
        posts[str(post_id)] = {
            "id": str(post_id),
            "text": body,
            "created_at": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
            "author": {"username": handle, "name": name if isinstance(name, str) else handle},
            "public_metrics": metrics,
        }
    return sorted(posts.values(), key=lambda p: (p["created_at"], p["id"]), reverse=True)[:limit]


def fetch(handle, limit):
    for attempt in range(3):
        try:
            r = requests.get(API.format(handle), params={"count": limit}, timeout=(4, 10))
            if r.status_code == 200:
                body = r.json()
                rows = body if isinstance(body, list) else body.get("results", []) if isinstance(body, dict) else []
                if isinstance(rows, list):
                    items = normalize(rows, handle, limit)
                    if items:
                        return items
            elif r.status_code not in {404, 429} and r.status_code < 500:
                break
        except (ValueError, requests.RequestException):
            pass
        if attempt < 2:
            time.sleep(attempt + 1)
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8"))
    handles = list(dict.fromkeys(str(s).lstrip("@").lower() for s in cfg.get("x_accounts", [])))
    if not handles or any(not re.fullmatch(r"[A-Za-z0-9_]{1,15}", x) for x in handles):
        ap.error("Expected a nonempty list of valid X handles")
    limit = min(20, max(1, int(cfg.get("limits", {}).get("x_posts_per_user", 5))))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda handle: fetch(handle, limit), handles))
    covered = sum(bool(result) for result in results)
    if covered != len(handles):
        print(f"X source incomplete: {covered}/{len(handles)} accounts. No snapshot written.")
        return 1
    posts = [p for result in results for p in result]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix(a.out.suffix + ".tmp")
    tmp.write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    tmp.replace(a.out)
    print(f"X snapshot: {covered}/{len(handles)} accounts, {len(posts)} posts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
