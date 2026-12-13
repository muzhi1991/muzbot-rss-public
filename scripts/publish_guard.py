#!/usr/bin/env python3
"""Keep serialized scheduled and fallback runs from publishing a fresh or mismatched pair."""

import argparse
import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

MIN_REFRESH = timedelta(minutes=25)
MAX_PAIR_SKEW = timedelta(minutes=8)
MAX_FUTURE_SKEW = timedelta(minutes=2)
SEAL = re.compile(rb"\n<!-- muzbot-rss-pair-v1:([0-9a-f]{64}) -->\n\Z")
FEEDS = {
    "overseas": ("OVERSEAS_GIST_ID", "境外数据源汇总订阅"),
    "ithome": ("ITHOME_GIST_ID", "IT之家汇总订阅"),
}


class UnsafePair(ValueError):
    """Sensitive errors are reported by kind only."""


def build_date(xml, title):
    root = ET.fromstring(xml)
    if root.tag != "rss" or root.findtext("./channel/title") != title or not root.findall("./channel/item"):
        raise UnsafePair("invalid feed contents")
    date = parsedate_to_datetime(root.findtext("./channel/lastBuildDate"))
    if date is None or date.utcoffset() is None:
        raise UnsafePair("missing build timestamp")
    return date.astimezone(timezone.utc)


def pair_due(dates, now):
    if len(dates) != 2 or any(d > now + MAX_FUTURE_SKEW for d in dates):
        raise UnsafePair("invalid build timestamps")
    if abs(dates[0] - dates[1]) > MAX_PAIR_SKEW:
        raise UnsafePair("existing feeds may be from different builds")
    return max(dates) <= now - MIN_REFRESH


def read_pair(env, session):
    ids = {k: env.get(setting, "").strip().lower() for k, (setting, _) in FEEDS.items()}
    token = env.get("RSS_GIST_TOKEN", "").strip()
    if len(set(ids.values())) != 2 or not token or not all(re.fullmatch(r"[0-9a-f]{32}", v) for v in ids.values()):
        raise UnsafePair("invalid destinations")
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Cache-Control": "no-cache",
    }
    pair = {}
    for name, gid in ids.items():
        response = session.get(
            "https://api.github.com/gists/" + gid,
            headers=headers, timeout=(5, 12), allow_redirects=False,
        )
        if response.status_code != 200:
            raise UnsafePair("Gist readback failed")
        data = response.json()
        if data["id"] != gid or data["owner"]["login"] != "muzhi1991":
            raise UnsafePair("unexpected destination")
        feed = data["files"]["feed.xml"]
        if feed["truncated"] or not isinstance(feed["content"], str) or not feed["content"]:
            raise UnsafePair("incomplete feed readback")
        pair[name] = feed["content"].encode("utf-8")
    return pair


READ_ERRORS = (ValueError, TypeError, AttributeError, KeyError, OSError, requests.RequestException, ET.ParseError)


def fingerprint(pair):
    # Bind each digest to its feed name, independent of input map order.
    digest = hashlib.sha256(b"muzbot-rss-pair-v1\0")
    for name in FEEDS:
        digest.update(name.encode("ascii") + b"\0")
        digest.update(hashlib.sha256(pair[name]).digest())
    return digest.hexdigest()


def validate_generation(pair, legacy=""):
    markers = {name: SEAL.search(pair[name]) for name in FEEDS}
    if not any(markers.values()):
        if re.fullmatch(r"[0-9a-f]{64}", legacy) and hmac.compare_digest(fingerprint(pair), legacy):
            return
        raise UnsafePair("unverified legacy RSS pair")
    if not all(markers.values()):
        raise UnsafePair("only one feed has a pair marker")
    unmarked = {name: pair[name][:markers[name].start()] for name in FEEDS}
    expected = fingerprint(unmarked).encode("ascii")
    if any(not hmac.compare_digest(marker.group(1), expected) for marker in markers.values()):
        raise UnsafePair("feeds do not match the same verified pair")


def read_built(directory):
    return {k: (directory / (k + ".xml")).read_bytes() for k in FEEDS}


def validate_dates(pair, now):
    return pair_due([build_date(pair[k], title) for k, (_, title) in FEEDS.items()], now)


def seal_built(directory):
    pair = read_built(directory)
    if validate_dates(pair, datetime.now(timezone.utc)):
        raise UnsafePair("prepared RSS pair is stale")
    if any(SEAL.search(xml) for xml in pair.values()):
        raise UnsafePair("unexpected pre-existing marker")
    marker = b"\n<!-- muzbot-rss-pair-v1:" + fingerprint(pair).encode("ascii") + b" -->\n"
    marked = {name: xml + marker for name, xml in pair.items()}
    validate_generation(marked)
    for name, xml in marked.items():
        (directory / (name + ".xml")).write_bytes(xml)
    print("Prepared a matching generation for both RSS files.")


def check_due(baseline_path):
    mode = os.environ.get("CHECK_RSS_DUE")
    if mode not in {"true", "false"}:
        raise UnsafePair("missing automatic publish mode")
    with requests.Session() as session:
        pair = read_pair(os.environ, session)
    validate_generation(pair, os.environ.get("RSS_LEGACY_PAIR_FINGERPRINT", "").strip())
    due = validate_dates(pair, datetime.now(timezone.utc)) or mode == "false"
    if due:
        baseline_path.write_text(fingerprint(pair), encoding="ascii")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        out.write("due=" + str(due).lower() + "\n")
    if not due:
        print("Both feeds are recent; no update is needed.")


def recheck_before_write(baseline_path):
    baseline = baseline_path.read_text(encoding="ascii")
    with requests.Session() as session:
        pair = read_pair(os.environ, session)
    if not hmac.compare_digest(fingerprint(pair), baseline):
        raise UnsafePair("live pair changed during build")


def verify_written(directory):
    expected = read_built(directory)
    validate_generation(expected)
    with requests.Session() as session:
        for attempt in range(3):
            try:
                if read_pair(os.environ, session) == expected:
                    print("Verified exact contents of both updated Gists.")
                    return
            except READ_ERRORS:
                pass
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
    raise UnsafePair("unable to confirm both writes")


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path, metavar="BASELINE_FILE")
    mode.add_argument("--seal", type=Path, metavar="BUILD_DIR")
    mode.add_argument("--recheck", type=Path, metavar="BASELINE_FILE")
    mode.add_argument("--verify", type=Path, metavar="BUILD_DIR")
    args = p.parse_args()
    try:
        if args.check:
            check_due(args.check)
        elif args.seal:
            seal_built(args.seal)
        elif args.recheck:
            recheck_before_write(args.recheck)
        else:
            verify_written(args.verify)
    except READ_ERRORS:
        print("Could not verify a safe RSS pair. No automatic retry of a possibly partial write.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
