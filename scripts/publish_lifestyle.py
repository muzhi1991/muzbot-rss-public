"""Publish only to the isolated lifestyle Gist, and verify the actual subscriber URLs."""
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import json, os, re, sys, time
from lifestyle_rss import SOURCES

LABEL = "MuzBot RSS - 中文生活科技订阅"

def contents(blob):
    return [(node.tag, node.text, node.attrib) for item in ET.fromstring(blob).findall("./channel/item") for node in item.iter()]

def read(url, token=None, payload=None):
    h={"User-Agent":"MuzBot RSS", "Accept":"application/vnd.github+json"}
    if token:
        h["Authorization"]="Bearer "+token
    if payload is not None:
        h["Content-Type"]="application/json"
    with urlopen(Request(url,headers=h,data=payload,method="PATCH" if payload is not None else "GET"),timeout=20) as r:
        return r.read(4_000_000)

def main(folder):
    gid, a, b = (os.environ.get(k,"").strip().lower()
                 for k in ("LIFESTYLE_GIST_ID","OVERSEAS_GIST_ID","ITHOME_GIST_ID"))
    token = os.environ.get("RSS_GIST_TOKEN","").strip()
    if not token or len({gid,a,b}) != 3 or not all(re.fullmatch(r"[0-9a-f]{32}",v) for v in (gid,a,b)):
        raise ValueError("Gist configuration")
    url = "https://api.github.com/gists/" + gid
    meta = json.loads(read(url,token))
    names = {key+".xml" for key in SOURCES}
    if (meta.get("description") != LABEL or meta.get("public") is not False
            or meta.get("owner",{}).get("login") != "muzhi1991"
            or set(meta.get("files",{})) != names):
        raise ValueError("not the isolated lifestyle Gist")
    existing = {n: meta["files"][n]["content"] for n in names}
    builds = {p.name:p.read_text(encoding="utf-8") for p in folder.glob("*.xml")}
    if not builds or set(builds)-names or any(not contents(x) for x in builds.values()):
        raise ValueError("invalid build")
    patch = {n:{"content":v} for n,v in builds.items() if contents(v) != contents(existing[n])}
    expected = dict(existing)
    expected.update({n:v["content"] for n,v in patch.items()})
    if patch:
        # Never blindly retry a PATCH. Read back after an ambiguous outcome instead.
        try:
            read(url,token,json.dumps({"files":patch},ensure_ascii=False).encode())
        except OSError:
            print("PATCH outcome uncertain; checking live contents.")
    for attempt in range(4):
        try:
            meta = json.loads(read(url,token))
            matches = all(meta["files"][n]["content"] == v and
                read(f"https://gist.githubusercontent.com/muzhi1991/{gid}/raw/{quote(n)}?verify={time.time_ns()}").decode() == v
                for n,v in expected.items())
            if matches:
                print(f"Verified {len(expected)} subscription files; changed {len(patch)}, retained {len(names-builds.keys())} unavailable.")
                if names-builds.keys():
                    sys.exit("Some upstream feeds unavailable; previous XML preserved.")
                return
        except (OSError, KeyError, ValueError):
            pass
        if attempt < 3:
            time.sleep(4)
    raise ValueError("subscriber readback did not match")

if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except (OSError,KeyError,ValueError,ET.ParseError):
        sys.exit("Lifestyle publish or readback failed; no secrets printed.")
