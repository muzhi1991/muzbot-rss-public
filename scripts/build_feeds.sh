#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:?Provide an output directory}"
mode="${2:-}"
mkdir -p "$out"
python scripts/fetch_x.py --config overseas-feed/config.yaml --out "$out/x_posts.json"
if [[ "$mode" == "--skip-translate" ]]; then
    python overseas-feed/generate_feed.py --x-json "$out/x_posts.json" --out "$out/overseas.xml" --skip-translate
    python ithome-feed/generate_feed.py --out "$out/ithome.xml" --skip-translate
else
    # Keep the original translation by default. Cap delays from the free translation services.
    translate_or_fallback() {
        local rc=0
        timeout 240s python "$@" || rc=$?
        if [[ "$rc" == 124 ]]; then
            printf '%s\n' 'Translation timed out; rebuilding this feed without translation.'
            python "$@" --skip-translate
        elif [[ "$rc" != 0 ]]; then
            return "$rc"
        fi
    }
    translate_or_fallback overseas-feed/generate_feed.py --x-json "$out/x_posts.json" --out "$out/overseas.xml"
    translate_or_fallback ithome-feed/generate_feed.py --out "$out/ithome.xml"
fi
python scripts/push_gist.py --feed overseas --file "$out/overseas.xml" --dry-run
python scripts/push_gist.py --feed ithome --file "$out/ithome.xml" --dry-run
python - "$out" <<'PY'
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
root = Path(sys.argv[1])
def entries(name):
    return ET.parse(root / name).findall("./channel/item")
overseas, ithome = entries("overseas.xml"), entries("ithome.xml")
if not any(i.findtext("source") == "x" for i in overseas):
    raise SystemExit("Overseas preview contains no X posts.")
if not any(i.findtext("publisher") == "IT之家·24h热榜" for i in ithome):
    raise SystemExit("IT Home preview has no 24-hour rankings.")
if not any(i.findtext("publisher") == "IT之家" for i in ithome):
    raise SystemExit("IT Home preview has no regular entries.")
print(f"RSS checks passed: overseas {len(overseas)} items; IT Home {len(ithome)} items.")
PY
