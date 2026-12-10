#!/usr/bin/env python3
"""Publish an RSS file without exposing its destination in stdout or stderr."""
import argparse
import os
import re
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

ID_ENV = {"overseas": "OVERSEAS_GIST_ID", "ithome": "ITHOME_GIST_ID"}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--feed", choices=ID_ENV, required=True)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        xml = args.file.read_text(encoding="utf-8")
        rss = ET.fromstring(xml)
    except (OSError, UnicodeError, ET.ParseError):
        print("Feed is unreadable or not valid XML.", file=sys.stderr)
        return 1
    items = rss.findall("./channel/item")
    if rss.tag != "rss" or not items:
        print("Expected nonempty RSS; not publishing.", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"Validated {len(items)} items; no request sent.")
        return 0
    gist_id = os.environ.get(ID_ENV[args.feed], "").strip()
    token = os.environ.get("GITHUB_GIST_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", gist_id) or not token:
        print("Gist ID or write token missing or invalid; not publishing.", file=sys.stderr)
        return 2
    url = "https://api.github.com/gists/" + gist_id
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    for attempt in range(3):
        try:
            result = requests.patch(
                url, headers=headers, json={"files": {"feed.xml": {"content": xml}}},
                timeout=(5, 15), allow_redirects=False,
            )
            status = result.status_code
        except requests.RequestException:
            status = None
        if status == 200:
            print(f"Published {len(items)} items.")
            return 0
        if attempt < 2 and (status is None or status in {429, 500, 502, 503, 504}):
            time.sleep(2 ** (attempt + 1))
            continue
        print("Publish failed: " + ("network error" if status is None else f"HTTP {status}"), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
