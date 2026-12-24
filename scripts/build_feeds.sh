#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:?Provide an output directory}"
mode="${2:-}"
aggregate_mode="${3:-}"
[[ $# -le 3 ]] || { echo "Unexpected build flags." >&2; exit 1; }
[[ -z "$mode" || "$mode" == "--skip-translate" ]] || { echo "Unknown translation mode." >&2; exit 1; }
mkdir -p "$out"
if [[ "$aggregate_mode" == "--aggregates" ]]; then
    overseas_args=(--aggregates)
elif [[ -z "$aggregate_mode" ]]; then
    python scripts/fetch_x.py --config overseas-feed/config.yaml --out "$out/x_posts.json"
    overseas_args=(--x-json "$out/x_posts.json")
else
    echo "Unknown source mode." >&2
    exit 1
fi
if [[ "$mode" == "--skip-translate" ]]; then
    python overseas-feed/generate_feed.py "${overseas_args[@]}" --out "$out/overseas.xml" --skip-translate
    python ithome-feed/generate_feed.py --require-both --out "$out/ithome.xml" --skip-translate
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
    if [[ "$aggregate_mode" == "--aggregates" ]]; then
        # Don't replace the previous pair with an unverified English-only build.
        timeout 240s python overseas-feed/generate_feed.py "${overseas_args[@]}" --out "$out/overseas.xml"
    else
        translate_or_fallback overseas-feed/generate_feed.py "${overseas_args[@]}" --out "$out/overseas.xml"
    fi
    translate_or_fallback ithome-feed/generate_feed.py --require-both --out "$out/ithome.xml"
fi
python scripts/push_gist.py --feed overseas --file "$out/overseas.xml" --dry-run
python scripts/push_gist.py --feed ithome --file "$out/ithome.xml" --dry-run
python - "$out" "$aggregate_mode" <<'PY'
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
root = Path(sys.argv[1])
def entries(name):
    return ET.parse(root / name).findall("./channel/item")
overseas, ithome = entries("overseas.xml"), entries("ithome.xml")
if not any(i.findtext("source") == "x" for i in overseas):
    raise SystemExit("Overseas build contains no X posts.")
if sys.argv[2] == "--aggregates":
    counts = {publisher: sum(i.findtext("publisher") == publisher for i in overseas)
              for publisher in ("Techmeme", "VQV · X")}
    if not (1 <= counts["Techmeme"] <= 10 and 1 <= counts["VQV · X"] <= 6):
        raise SystemExit("Aggregate build did not preserve source bounds.")
    if any(i.find("heat/impressions") is not None or i.find("heat/replies") is not None
           for i in overseas if i.findtext("publisher") == "VQV · X"):
        raise SystemExit("Aggregate build reported invented post metrics.")
    chinese = [i for i in overseas if i.findtext("publisher") == "中文 X 精选"]
    from collections import Counter
    authors = Counter(i.findtext("author").lower() for i in chinese)
    if any(i.find("heat/impressions") is not None or i.find("heat/replies") is not None for i in chinese):
        raise SystemExit("Chinese aggregate build reported invented post metrics.")
    if len(chinese) > 6 or any(n > 2 for n in authors.values()):
        raise SystemExit("Chinese aggregate build exceeded item/author bounds.")
    print(f"Verified aggregate representation: {counts}; Chinese X: {len(chinese)}; {dict(authors)}")
if not any(i.findtext("publisher") == "IT之家·24h热榜" for i in ithome):
    raise SystemExit("IT Home build has no 24-hour rankings.")
if not any(i.findtext("publisher") == "IT之家" for i in ithome):
    raise SystemExit("IT Home build has no regular entries.")
print(f"RSS checks passed: overseas {len(overseas)} items; IT Home {len(ithome)} items.")
PY
