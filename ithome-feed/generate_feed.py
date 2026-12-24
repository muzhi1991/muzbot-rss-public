#!/usr/bin/env python3
"""Generate IT之家 RSS: latest news + RSSHub 24h ranking; same XML shape as overseas."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import yaml

ROOT = Path(__file__).resolve().parent
OVERSEAS = Path(__file__).resolve().parent.parent / "overseas-feed"
sys.path.insert(0, str(OVERSEAS))

from collectors.collect_news import collect_news  # noqa: E402
from heat import apply_heat  # noqa: E402
from rss_writer import write_feed  # noqa: E402
from translate_util import Translator, mostly_chinese  # noqa: E402


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def norm_link(url: str) -> str:
    try:
        p = urlparse((url or "").strip())
        path = p.path.rstrip("/") or "/"
        return urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", "", ""))
    except Exception:
        return (url or "").strip()


def maybe_translate_item(item: dict, tr: Translator) -> dict:
    title = item.get("title") or ""
    desc = item.get("description") or ""
    if not mostly_chinese(title):
        item["title"] = tr.translate(title)
    if not mostly_chinese(desc):
        if len(desc) > 450:
            item["description"] = tr.translate(desc[:450]) + "…"
        else:
            item["description"] = tr.translate(desc)
    return item


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate IT之家 RSS feed")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--out", default=str(ROOT / "out" / "feed.xml"))
    ap.add_argument("--skip-translate", action="store_true")
    ap.add_argument("--require-both", action="store_true")
    args = ap.parse_args()

    cfg = load_config(Path(args.config))
    limits = cfg.get("limits") or {}
    now = datetime.now(timezone.utc)

    items = collect_news(
        cfg.get("news_feeds") or [],
        per_feed=int(limits.get("news_per_feed", 30)),
    )
    if args.require_both:
        missing = {"IT之家·24h热榜", "IT之家"} - {it["publisher"] for it in items}
        if missing:
            print(f"IT Home upstream unavailable: {', '.join(sorted(missing))}", file=sys.stderr)
            return os.EX_TEMPFAIL
    print(f"[filter] skipped politics filter ({len(items)} items)")

    # Tag 24h ranking with list order for reddit-like heat (higher than plain news).
    rank = 0
    for it in items:
        if "热榜" in (it.get("publisher") or ""):
            rank += 1
            it["reddit_rank"] = rank
            it["_ranking"] = True

    # Dedup by link: keep ranking copy if both exist.
    seen: dict[str, dict] = {}
    order: list[str] = []
    for it in items:
        key = norm_link(it.get("link") or "")
        if not key:
            continue
        if key not in seen:
            seen[key] = it
            order.append(key)
        else:
            if it.get("_ranking") and not seen[key].get("_ranking"):
                seen[key] = it
    items = [seen[k] for k in order]
    print(f"[dedupe] {len(items)} unique links")

    for it in items:
        if it.get("_ranking"):
            # Rank list above plain latest-news heat (~10); rank1 ≈ 12.0
            rank = int(it.get("reddit_rank") or 1)
            it["heat_score"] = round(12.0 - 0.12 * rank, 4)
            it["source"] = "news"
            it["source_weight"] = float(it.get("source_weight") or 1.3)
        else:
            apply_heat(it, now)
        it.pop("_ranking", None)

    items.sort(key=lambda x: float(x.get("heat_score") or 0), reverse=True)
    max_items = int(limits.get("max_items", 40))
    items = items[:max_items]

    if not args.skip_translate:
        tr = Translator()
        print("[translate] translating non-Chinese titles/descriptions …")
        for i, it in enumerate(items):
            maybe_translate_item(it, tr)
            if (i + 1) % 10 == 0:
                print(f"[translate] {i+1}/{len(items)}")
        tr.flush()
        print(f"[translate] ok={tr.ok} fail={tr.fail} skipped_zh={tr.skipped}")
    else:
        print("[translate] skipped")

    xml = write_feed(cfg.get("channel") or {}, items, now=now)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(xml, encoding="utf-8")

    by_pub: dict[str, int] = {}
    for it in items:
        pub = it.get("publisher") or it.get("source") or "?"
        by_pub[pub] = by_pub.get(pub, 0) + 1
    print(f"[done] wrote {out} ({len(items)} items) publishers={by_pub}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
