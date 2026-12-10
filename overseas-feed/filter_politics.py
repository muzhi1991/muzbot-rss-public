"""Soft political filter: drop partisan/war politics unless China-related."""
from __future__ import annotations

from typing import Any


def is_china_related(text: str, china_keywords: list[str]) -> bool:
    low = text.lower()
    return any(k.lower() in low for k in china_keywords)


def is_political_drop(text: str, drop_keywords: list[str]) -> bool:
    low = text.lower()
    return any(k.lower() in low for k in drop_keywords)


def keep_item(item: dict[str, Any], drop_kw: list[str], china_kw: list[str]) -> bool:
    blob = f"{item.get('title','')} {item.get('description','')}"
    if is_china_related(blob, china_kw):
        return True
    if is_political_drop(blob, drop_kw):
        return False
    return True
