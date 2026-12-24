#!/usr/bin/env python3
"""Main entry: collect news+reddit(+x JSON), translate, filter, sort, write feed.xml."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from collectors.collect_aggregates import collect_aggregates, select_aggregate_items
from collectors.collect_news import collect_news
from collectors.collect_reddit import collect_reddit
from collectors.collect_x import collect_x
from filter_politics import keep_item
from heat import apply_heat
from rss_writer import write_feed
from translate_util import Translator, mostly_chinese, valid_translation


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def maybe_translate_item(item: dict, tr: Translator) -> dict:
    title = item.get("title") or ""
    desc = item.get("description") or ""
    # Chinese accounts (dotey/vista8 etc.) may already be ZH — skip
    if not mostly_chinese(title):
        item["title"] = tr.translate(title)
    if not mostly_chinese(desc):
        # for long desc, translate first ~450 chars then append remainder marker
        if len(desc) > 450:
            head = tr.translate(desc[:450])
            item["description"] = head + "…"
        else:
            item["description"] = tr.translate(desc)
    # Truncate titles similar to sample (long titles get ellipsis in sample for X)
    if item.get("source") == "x" and len(item["title"]) > 100:
        item["title"] = item["title"][:99] + "…"
    return item


def has_coverage(translated: int, total: int, minimum: int) -> bool:
    return total == 0 or 100 * translated >= minimum * total


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate overseas multi-source RSS feed")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--out", default=str(ROOT / "out" / "feed.xml"))
    ap.add_argument("--skip-translate", action="store_true")
    ap.add_argument("--x-json", default=str(ROOT / "data" / "x_posts.json"))
    ap.add_argument("--aggregates", action="store_true")
    args = ap.parse_args()

    cfg = load_config(Path(args.config))
    limits = cfg.get("limits") or {}
    now = datetime.now(timezone.utc)

    items = []
    items += collect_news(cfg.get("news_feeds") or [], per_feed=int(limits.get("news_per_feed", 8)))
    items += collect_reddit(cfg.get("reddit_subs") or [], per_sub=int(limits.get("reddit_per_sub", 10)))
    if args.aggregates:
        try:
            items += collect_aggregates(now, include_chinese=True)
        except ValueError as e:
            print(f"[aggregate] {e}", file=sys.stderr)
            return os.EX_TEMPFAIL
    else:
        items += collect_x(args.x_json, accounts=cfg.get("x_accounts") or [])

    drop_kw = cfg.get("politics_drop_keywords") or []
    china_kw = cfg.get("china_keep_keywords") or []
    before = len(items)
    items = [it for it in items if keep_item(it, drop_kw, china_kw)]
    print(f"[filter] kept {len(items)}/{before} after politics filter")

    for it in items:
        apply_heat(it, now)

    items.sort(key=lambda x: float(x.get("heat_score") or 0), reverse=True)
    max_items = int(limits.get("max_items", 30))
    if args.aggregates:
        try:
            items = select_aggregate_items(items, max_items)
        except ValueError as e:
            print(f"[aggregate] {e}", file=sys.stderr)
            return os.EX_TEMPFAIL
    else:
        items = items[:max_items]

    if not args.skip_translate:
        tr = Translator(require_offline=args.aggregates)
        print("[translate] translating titles/descriptions to zh-CN …")
        coverage = {field: [0, 0] for field in ("title", "description")}
        samples = {}
        for i, it in enumerate(items):
            originals = {field: it.get(field, "") or "" for field in coverage}
            maybe_translate_item(it, tr)
            if args.aggregates:
                for field, original in originals.items():
                    if mostly_chinese(original):
                        continue
                    coverage[field][1] += 1
                    if valid_translation(original[:450], it[field]):
                        coverage[field][0] += 1
                        if field == "title" and it.get("aggregate_source") in {"techmeme", "vqv"}:
                            samples.setdefault(it["publisher"], [original[:140], it[field][:140]])
            if (i + 1) % 10 == 0:
                print(f"[translate] {i+1}/{len(items)}")
        tr.flush()
        print(f"[translate] ok={tr.ok} fail={tr.fail} skipped_zh={tr.skipped}")
        if args.aggregates:
            for field, (done, total) in coverage.items():
                print(f"[translate] verified Chinese {field}: {done}/{total}")
            for publisher, pair in samples.items():
                print("[translate] sample: " + json.dumps([publisher, *pair], ensure_ascii=False))
            if not (has_coverage(*coverage["title"], 80)
                    and has_coverage(*coverage["description"], 60)):
                print("[translate] Insufficient translation coverage; leaving both feeds unchanged.",
                      file=sys.stderr)
                return 1
    else:
        print("[translate] skipped")

    channel = cfg.get("channel") or {}
    if args.aggregates:
        channel = {**channel, "description": "科技新闻与 AI 动态：Techmeme、VQV（精选 X）、科技媒体和社区；过滤政治（除非涉华）；由 muzBot 生成"}
        channel["description"] += "；可选补充中文 X 精选"
    xml = write_feed(channel, items, now=now)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(xml, encoding="utf-8")

    by_src: dict[str, int] = {}
    for it in items:
        by_src[it["source"]] = by_src.get(it["source"], 0) + 1
    print(f"[done] wrote {out} ({len(items)} items) counts={by_src}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
