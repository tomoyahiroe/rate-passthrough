"""Download official historical series (raw files only; see build_history.py for parsing).

Sources (all checked 2026-12-10):
  BOJ   stat-search API          reuse OK with credit (non-commercial)   -> data/history/raw/boj/
  MOF   JGB yield CSVs           PDL1.0 (CC BY compatible)               -> data/history/raw/mof/
  JBA   TIBOR yearly PDFs        private use / quotation only            -> data/history/raw/tibor/
  JHF   Flat35 monthly rate page private use / quotation only            -> data/history/raw/flat35/
data/history/raw/ is gitignored; TIBOR/Flat35 outputs are too (see .gitignore).

Re-runnable: past-year TIBOR PDFs and past months' Flat35 pages are skipped once saved (they no
longer change); BOJ/MOF and the current-year TIBOR PDF are refreshed every run.
robots.txt is checked before every request; >= 3 s between requests.

Run:  .pyenv/bin/python3 history/fetch_history.py
"""
import datetime as dt
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "history" / "raw"
UA = "rate-passthrough-research/0.1 (academic study; 1 request/day per page)"
PAUSE = 3
JST = dt.timezone(dt.timedelta(hours=9))

BOJ_API = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
# (file name, db, start YYYYMM, [codes]) — one request per group; codes in a group share a frequency
BOJ = [
    ("policy_daily", "IR01", "200001", ["MADR1Z@D"]),             # basic loan rate (daily)
    ("call_daily", "FM01", "200001", ["STRDCLUCON"]),             # uncollateralized O/N call rate
    ("posted_monthly", "IR02", "202204", [                        # posted rates, < 3M yen, avg of banks
        "DLDR121N", "DLDR43TL61MN", "DLDR43TL63MN", "DLDR43TL66MN", "DLDR43TL61YN",
        "DLDR43TL62YN", "DLDR43TL63YN", "DLDR43TL65YN", "DLDR43TL610YN"]),
    ("posted_weekly", "IR02", "200710", [                         # same, weekly, until 2022-03
        "DLDR120N", "DLDR43TL31MN", "DLDR43TL33MN", "DLDR43TL36MN", "DLDR43TL31YN",
        "DLDR43TL32YN", "DLDR43TL33YN", "DLDR43TL35YN", "DLDR43TL310YN"]),
    ("newdep_monthly", "IR03", "199310", [                        # new time deposits, < 3M yen, by term
        "DLDRK_DLDR442DBKT", "DLDRK_DLDR442DBKT1", "DLDRK_DLDR442DBKT3", "DLDRK_DLDR442DBKT4",
        "DLDRK_DLDR442DBKT5", "DLDRK_DLDR442DBKT6", "DLDRK_DLDR442DBKT7", "DLDRK_DLDR442DBKT9",
        "DLDRK_DLDR442DBKT95"]),
    ("loans_monthly", "IR04", "199310", [                         # new loans by bank type; stock total
        "DLLR2CIDBNL1", "DLLR2CICBNL1", "DLLR2CIRBNL1", "DLLR2CIMBNL1",
        "DLLR2CIDBNL2", "DLLR2CIDBNL3", "DLLR2CIDBST1"]),
]
MOF = {"jgbcm_all.csv": "https://www.mof.go.jp/jgbs/reference/interest_rate/data/jgbcm_all.csv",
       "jgbcm.csv": "https://www.mof.go.jp/jgbs/reference/interest_rate/jgbcm.csv"}
BOJ_STATEMENTS = "https://www.boj.or.jp/mopo/mpmdeci/state_{y}/index.htm"   # decisions per year
BOJ_SCHEDULE = "https://www.boj.or.jp/mopo/mpmsche_minu/index.htm"         # upcoming meetings
TIBOR_YEARS = range(2014, dt.date.today().year + 1)
TIBOR_URL = "https://www.jbatibor.or.jp/rate/pdf/JAPANESEYEN{y}.pdf"   # 2014 file is "...20142.pdf"
# Flat35: the history PDFs are charts without numbers (values only recoverable to ~±0.02 pt), so
# instead the official monthly rate page is saved each month (rates change on the 1st business day).
FLAT35_PAGE = "https://www.simulation.jhf.go.jp/flat35/kinri/index.php/rates/top"

_robots: dict = {}
_last = 0.0


def get(url: str) -> bytes:
    global _last
    p = urlsplit(url)
    origin = f"{p.scheme}://{p.netloc}"
    if origin not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(_raw(origin + "/robots.txt").decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise
            rp.parse([])
        _robots[origin] = rp
    if not _robots[origin].can_fetch(UA, url):
        raise PermissionError("robots.txt disallows " + url)
    return _raw(url)


def _raw(url: str) -> bytes:
    global _last
    wait = PAUSE - (time.time() - _last)
    if wait > 0:
        time.sleep(wait)
    _last = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def boj(name, db, start, codes):
    pages, pos = [], None
    while True:
        url = f"{BOJ_API}?format=json&lang=jp&db={db}&code={','.join(codes)}&startDate={start}"
        if pos:
            url += f"&startPosition={pos}"
        d = json.loads(get(url))
        if d.get("STATUS") != 200:
            raise RuntimeError(f"BOJ {name}: {d.get('MESSAGEID')} {d.get('MESSAGE')}")
        pages.append(d)
        pos = d.get("NEXTPOSITION")
        if not pos:
            break
    out = RAW / "boj" / f"{name}.json"
    out.write_text(json.dumps(pages, ensure_ascii=False))
    n = sum(len(r["VALUES"]["SURVEY_DATES"]) for p in pages for r in p["RESULTSET"])
    return f"{len(pages)} page(s), {n} values"


def main() -> int:
    for sub in ("boj", "boj_statements", "mof", "tibor", "flat35"):
        (RAW / sub).mkdir(parents=True, exist_ok=True)
    this_year = dt.date.today().year
    jobs = [(f"boj/{n}", lambda a=(n, db, s, c): boj(*a)) for n, db, s, c in BOJ]
    for y in range(2024, this_year + 1):
        path = RAW / "boj_statements" / f"{y}.html"
        if not (path.exists() and y < this_year):
            jobs.append((f"boj_statements/{y}.html", lambda p=path, u=BOJ_STATEMENTS.format(y=y): _save(p, get(u))))
    jobs.append(("boj_statements/schedule.html", lambda: _save(RAW / "boj_statements" / "schedule.html", get(BOJ_SCHEDULE))))
    for fname, url in MOF.items():
        jobs.append((f"mof/{fname}", lambda f=fname, u=url: _save(RAW / "mof" / f, get(u))))
    for y in TIBOR_YEARS:
        path = RAW / "tibor" / f"{y}.pdf"
        if path.exists() and y < this_year:
            continue
        url = TIBOR_URL.format(y="20142" if y == 2014 else y)
        jobs.append((f"tibor/{y}.pdf", lambda p=path, u=url: _save(p, get(u))))
    month = dt.datetime.now(JST).strftime("%Y-%m")
    path = RAW / "flat35" / f"{month}.html"
    if not path.exists():
        jobs.append((f"flat35/{month}.html", lambda p=path: _save(p, get(FLAT35_PAGE))))

    fails = 0
    for label, job in jobs:
        try:
            print(f"{label:32} {job()}", flush=True)
        except Exception as e:
            fails += 1
            print(f"{label:32} FAILED {e!r}"[:200], flush=True)
    (RAW / "fetched_at.txt").write_text(dt.datetime.now(JST).isoformat(timespec="seconds") + "\n")
    return 1 if fails else 0


def _save(path: pathlib.Path, body: bytes) -> str:
    path.write_bytes(body)
    return f"{len(body):,} bytes"


if __name__ == "__main__":
    sys.exit(main())
