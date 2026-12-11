#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:?Provide an output directory}"
mode="${2:-}"
aggregate_mode="${3:-}"
chinese_mode="${4:-}"
mkdir -p "$out"
if [[ "$aggregate_mode" == "--aggregate-preview" ]]; then
    [[ "$mode" == "--skip-translate" ]] || { echo 'Aggregate mode is confined to no-write preview.' >&2; exit 1; }
    overseas_args=(--aggregate-preview)
    if [[ "$chinese_mode" == "--chinese-preview" ]]; then
        overseas_args+=(--chinese-preview)
    else
        [[ -z "$chinese_mode" ]] || { echo 'Unrecognized mode.' >&2; exit 1; }
    fi
else
    [[ -z "$aggregate_mode" && -z "$chinese_mode" ]] || { echo 'Unrecognized mode.' >&2; exit 1; }
    python scripts/fetch_x.py --config overseas-feed/config.yaml --out "$out/x_posts.json"
    overseas_args=(--x-json "$out/x_posts.json")
fi
if [[ "$mode" == "--skip-translate" ]]; then
    python overseas-feed/generate_feed.py "${overseas_args[@]}" --out "$out/overseas.xml" --skip-translate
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
    translate_or_fallback overseas-feed/generate_feed.py "${overseas_args[@]}" --out "$out/overseas.xml"
    translate_or_fallback ithome-feed/generate_feed.py --out "$out/ithome.xml"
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
    raise SystemExit("Overseas preview contains no X posts.")
if sys.argv[2] == "--aggregate-preview":
    counts = {publisher: sum(i.findtext("publisher") == publisher for i in overseas)
              for publisher in ("Techmeme", "VQV · X")}
    if not (1 <= counts["Techmeme"] <= 10 and 1 <= counts["VQV · X"] <= 6):
        raise SystemExit("Aggregate preview did not preserve source bounds.")
    if any(i.find("heat/impressions") is not None or i.find("heat/replies") is not None
           for i in overseas if i.findtext("publisher") == "VQV · X"):
        raise SystemExit("Aggregate preview reported invented post metrics.")
    chinese = [i for i in overseas if i.findtext("publisher") == "中文 X 精选"]
    from collections import Counter
    authors = Counter(i.findtext("author").lower() for i in chinese)
    if len(chinese) > 6 or any(n > 2 for n in authors.values()):
        raise SystemExit("Chinese aggregate preview exceeded item/author bounds.")
    print(f"Verified aggregate representation: {counts}; Chinese X: {len(chinese)}; {dict(authors)}")
if not any(i.findtext("publisher") == "IT之家·24h热榜" for i in ithome):
    raise SystemExit("IT Home preview has no 24-hour rankings.")
if not any(i.findtext("publisher") == "IT之家" for i in ithome):
    raise SystemExit("IT Home preview has no regular entries.")
print(f"RSS checks passed: overseas {len(overseas)} items; IT Home {len(ithome)} items.")
PY
