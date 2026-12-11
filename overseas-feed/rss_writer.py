"""Write RSS 2.0 XML matching the gist feed format."""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any
from xml.sax.saxutils import escape as xml_escape


def rfc2822(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return format_datetime(dt.astimezone(timezone.utc))


def _esc(s: str) -> str:
    return xml_escape(s or "", {"'": "&apos;", '"': "&quot;"})


def _item_xml(item: dict[str, Any]) -> str:
    lines = [
        "    <item>",
        f"      <title>{_esc(item.get('title', ''))}</title>",
        f"      <link>{_esc(item.get('link', ''))}</link>",
        f'      <guid isPermaLink="true">{_esc(item.get("link", ""))}</guid>',
        f"      <pubDate>{rfc2822(item['pub_dt'])}</pubDate>",
        f"      <author>{_esc(item.get('author', ''))}</author>",
        f"      <publisher>{_esc(item.get('publisher', ''))}</publisher>",
        f"      <source>{_esc(item.get('source', ''))}</source>",
        f"      <description>{_esc(item.get('description', ''))}</description>",
        "      <heat>",
        f"        <heat_score>{item.get('heat_score', 0)}</heat_score>",
    ]
    src = item.get("source")
    if src == "x" and not item.get("aggregate_source"):
        lines += [
            f"        <impressions>{int(item.get('impressions') or 0)}</impressions>",
            f"        <likes>{int(item.get('likes') or 0)}</likes>",
            f"        <reposts>{int(item.get('reposts') or 0)}</reposts>",
            f"        <replies>{int(item.get('replies') or 0)}</replies>",
            f"        <quotes>{int(item.get('quotes') or 0)}</quotes>",
        ]
    elif src == "news":
        w = item.get("source_weight", 1.0)
        lines.append(f"        <source_weight>{w}</source_weight>")
    elif src == "reddit":
        lines.append(f"        <reddit_rank>{int(item.get('reddit_rank') or 0)}</reddit_rank>")
    lines += [
        "      </heat>",
        "    </item>",
    ]
    return "\n".join(lines)


def write_feed(channel: dict, items: list[dict[str, Any]], now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "  <channel>",
        f"    <title>{_esc(channel.get('title', ''))}</title>",
        f"    <link>{_esc(channel.get('link', ''))}</link>",
        f"    <description>{_esc(channel.get('description', ''))}</description>",
        f"    <language>{_esc(channel.get('language', 'zh-cn'))}</language>",
        f"    <lastBuildDate>{rfc2822(now)}</lastBuildDate>",
    ]
    for it in items:
        parts.append(_item_xml(it))
    parts += [
        "  </channel>",
        "</rss>",
        "",
    ]
    return "\n".join(parts)
