"""Past copies of each bank's rate page from the Internet Archive (Wayback Machine).

Why: the daily collector only starts on 2026-12-09. Archived copies of the SAME pages let the
existing parsers (collector/parse.py) rebuild each bank's posted rates around the 2024-2026 BOJ
hikes, including the page's own "as of" (effective) date.

Steps (re-runnable; snapshots already saved are never fetched again):
  1. CDX index per source URL since FROM (status 200, one entry per distinct content digest)
     -> data/history/raw/wayback/index/<bank>__<source>.json
  2. download each listed snapshot in original form (".../<ts>id_/<url>")
     -> data/history/raw/wayback/<bank>/<ts>__<source>.<ext>
Parsing is done by build_wayback.py.

Politeness: identifying UA, >= 5 s between requests, up to 4 tries on 429/5xx/timeouts with
1, 2, 3 min back-off. web.archive.org has no robots.txt (404); the archive applies site owners'
exclusions itself, and each bank's own robots.txt allows our UA for these pages (checked daily).

Run:  .pyenv/bin/python3 history/fetch_wayback.py [--index-only] [bank ...]
"""
import json
import pathlib
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "history" / "raw" / "wayback"
UA = "rate-passthrough-research/0.1 (academic study; 1 request/day per page)"
FROM = "20231201"  # a few months before the first hike (2024-03-19)
PAUSE = 5
TRIES = 4
CDX = "https://web.archive.org/cdx/search/cdx"
_last = 0.0


def get(url: str) -> bytes:
    global _last
    for attempt in range(1, TRIES + 1):
        wait = PAUSE - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if attempt < TRIES and (e.code == 429 or e.code >= 500):
                time.sleep(60 * attempt)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt < TRIES:
                time.sleep(60 * attempt)
                continue
            raise
    raise RuntimeError("unreachable")


def ext_of(url: str) -> str:
    suf = pathlib.PurePosixPath(urllib.parse.urlsplit(url).path).suffix
    return suf if suf in (".html", ".htm", ".js", ".json", ".php") else ".html"


def index(bank: str, src: str, url: str) -> list[str]:
    path = OUT / "index" / f"{bank}__{src}.json"
    if path.exists():
        return json.loads(path.read_text())
    q = urllib.parse.urlencode({"url": url, "from": FROM, "output": "json", "fl": "timestamp,statuscode,digest",
                                "filter": "statuscode:200", "collapse": "digest"})
    rows = json.loads(get(f"{CDX}?{q}") or b"[]")
    stamps = [r[0] for r in rows[1:]]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stamps))
    return stamps


def main(argv: list[str]) -> int:
    index_only = "--index-only" in argv
    only = {a for a in argv if not a.startswith("--")}
    banks = tomllib.loads((ROOT / "collector" / "banks.toml").read_text())["bank"]
    plan = []
    for b in banks:
        if not b.get("enabled", True) or (only and b["id"] not in only):
            continue
        for s in b["source"]:
            try:
                stamps = index(b["id"], s["name"], s["url"])
            except Exception as e:
                print(f"{b['id']:12} {s['name']:6} index FAILED {e!r}"[:200], flush=True)
                continue
            print(f"{b['id']:12} {s['name']:6} {len(stamps):3} snapshots", flush=True)
            plan += [(b["id"], s["name"], s["url"], ts) for ts in stamps]
    todo = [p for p in plan if not (OUT / p[0] / f"{p[3]}__{p[1]}{ext_of(p[2])}").exists()]
    print(f"{len(plan)} snapshots listed, {len(todo)} to download (~{len(todo) * PAUSE // 60} min)", flush=True)
    if index_only:
        return 0
    fails = 0
    for i, (bank, src, url, ts) in enumerate(todo, 1):
        dest = OUT / bank / f"{ts}__{src}{ext_of(url)}"
        try:
            body = get(f"https://web.archive.org/web/{ts}id_/{url}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
            msg = f"{len(body):,} bytes"
        except Exception as e:
            fails += 1
            msg = f"FAILED {e!r}"[:160]
        print(f"[{i}/{len(todo)}] {bank} {ts} {src} {msg}", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
