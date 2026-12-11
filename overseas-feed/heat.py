"""Heat score formulas for X / news / Reddit items."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any


def age_hours(pub_dt: datetime, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    if pub_dt.tzinfo is None:
        pub_dt = pub_dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - pub_dt.astimezone(timezone.utc)).total_seconds() / 3600.0)


def heat_x(item: dict[str, Any], now: datetime | None = None) -> float:
    # heat = 1.2*ln(impressions+1) + 0.5*ln(replies+1) - ln(age_hours+2)
    impressions = int(item.get("impressions") or 0)
    replies = int(item.get("replies") or 0)
    ah = age_hours(item["pub_dt"], now)
    return 1.2 * math.log(impressions + 1) + 0.5 * math.log(replies + 1) - math.log(ah + 2)


def heat_news(item: dict[str, Any], now: datetime | None = None) -> float:
    # heat = 8.0 + source_weight*2.0 - 0.08*age_hours  (clamp >= 5)
    w = float(item.get("source_weight") or 1.0)
    ah = age_hours(item["pub_dt"], now)
    return max(5.0, 8.0 + w * 2.0 - 0.08 * ah)


def heat_reddit(item: dict[str, Any], now: datetime | None = None) -> float:
    # heat = 8.5 - 0.06*(rank) - 0.02*age_hours
    rank = int(item.get("reddit_rank") or 1)
    ah = age_hours(item["pub_dt"], now)
    return 8.5 - 0.06 * rank - 0.02 * ah


def apply_heat(item: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    src = item.get("source")
    if item.get("aggregate_source") in {"techmeme", "vqv", "chinese_x"}:
        # Editorial source rank + freshness; missing social metrics are not zeros.
        base = {"techmeme": 11.3, "vqv": 10.55, "chinese_x": 10.3}[item["aggregate_source"]]
        score = base - 0.05 * (item["source_rank"] - 1) - 0.08 * age_hours(item["pub_dt"], now)
    elif src == "x":
        score = heat_x(item, now)
    elif src == "news":
        score = heat_news(item, now)
    elif src == "reddit":
        score = heat_reddit(item, now)
    else:
        score = 0.0
    item["heat_score"] = round(float(score), 4)
    return item
