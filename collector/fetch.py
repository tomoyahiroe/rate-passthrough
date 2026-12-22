"""Daily raw fetcher for bank posted-rate pages.

For every enabled source in banks.toml:
  - checks robots.txt (skips if disallowed),
  - downloads it once (with one retry),
  - saves the raw bytes to data/raw/YYYY-MM-DD/<bank>__<source>.<ext>,
  - appends one row to data/fetch_log.csv (success or failure).

Saving raw bytes means parsing can be fixed or redone later without losing days.
Run:  .pyenv/bin/python3 collector/fetch.py
"""
import csv
import datetime as dt
import hashlib
import pathlib
import sys
import time
import tomllib
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "collector" / "banks.toml"
RAW = ROOT / "data" / "raw"
LOG = ROOT / "data" / "fetch_log.csv"
LOG_FIELDS = ["date", "fetched_at", "bank", "source", "url", "status",
              "http", "bytes", "sha256", "file", "error"]

UA = "rate-passthrough-research/0.1 (academic study; 1 request/day per page)"
JST = dt.timezone(dt.timedelta(hours=9))
TIMEOUT = 30
PAUSE = 6  # seconds between requests (>= strictest Crawl-delay seen: 5)

_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def robots_allows(url: str) -> bool:
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(origin + "/robots.txt", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                rp.parse(r.read().decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            # 4xx: no robots.txt -> allowed. 5xx: be conservative.
            if e.code >= 500:
                _robots[origin] = None
                return False
            rp.parse([])
        except Exception:
            rp.parse([])
        _robots[origin] = rp
    rp = _robots[origin]
    return rp is not None and rp.can_fetch(UA, url)


def fetch(url: str) -> tuple[int, bytes, str]:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "ja,en;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.status, r.read(), r.headers.get_content_type()


def ext_for(url: str, ctype: str) -> str:
    path = urlsplit(url).path
    for e in (".js", ".json", ".pdf", ".csv"):
        if path.endswith(e):
            return e
    return {"application/json": ".json", "application/pdf": ".pdf",
            "text/csv": ".csv", "application/javascript": ".js"}.get(ctype, ".html")


def main() -> int:
    banks = tomllib.loads(REGISTRY.read_text())["bank"]
    # Optional: --only id1,id2  (e.g. to collect newly added banks without re-fetching the rest)
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
        banks = [b for b in banks if b["id"] in only]
    now = dt.datetime.now(JST)
    day = now.date().isoformat()
    outdir = RAW / day
    outdir.mkdir(parents=True, exist_ok=True)

    new_log = not LOG.exists()
    ok = fail = 0
    with LOG.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new_log:
            w.writeheader()
        first = True
        for bank in banks:
            if not bank.get("enabled", True):
                continue
            for src in bank["source"]:
                if not first:
                    time.sleep(PAUSE)
                first = False
                row = {"date": day, "bank": bank["id"], "source": src["name"], "url": src["url"],
                       "http": "", "bytes": "", "sha256": "", "file": "", "error": ""}
                if not robots_allows(src["url"]):
                    row.update(status="skipped_robots",
                               fetched_at=dt.datetime.now(JST).isoformat(timespec="seconds"))
                    w.writerow(row); fail += 1
                    continue
                body = ctype = None
                code, err = "", None
                for attempt in range(2):
                    try:
                        code, body, ctype = fetch(src["url"])
                        err = None
                        break
                    except urllib.error.HTTPError as e:
                        code, err = e.code, f"HTTP {e.code}"
                    except Exception as e:  # network errors, timeouts
                        code, err = "", repr(e)
                    if attempt == 0:
                        time.sleep(30)
                row["fetched_at"] = dt.datetime.now(JST).isoformat(timespec="seconds")
                if body is not None:
                    name = f"{bank['id']}__{src['name']}{ext_for(src['url'], ctype)}"
                    (outdir / name).write_bytes(body)
                    row.update(status="ok", http=code, bytes=len(body),
                               sha256=hashlib.sha256(body).hexdigest(),
                               file=str((outdir / name).relative_to(ROOT)))
                    ok += 1
                else:
                    row.update(status="error", http=code, error=err)
                    fail += 1
                w.writerow(row)
                f.flush()

    print(f"{day}: {ok} ok, {fail} failed/skipped")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
