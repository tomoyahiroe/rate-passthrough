"""Raw official downloads -> tidy CSVs (re-runnable; rebuilds everything from data/history/raw/).

Outputs
  data/history/official.csv        BOJ + MOF series, long format       (publishable, with credit)
      source, series, label, freq, date, value
      date: YYYY-MM-DD for daily/weekly series, YYYY-MM for monthly ones
  data/history/policy_changes.csv  days the BOJ basic loan rate changed (from BOJ daily series)
  data/history/policy_events.csv   BOJ policy meetings since 2024: decision date, change/hold, rates
  data/history/restricted/tibor.csv     JBA TIBOR daily           (NOT publishable: gitignored)
  data/history/restricted/flat35.csv    Flat35 monthly rates      (NOT publishable: gitignored)

Run:  .pyenv/bin/python3 history/build_history.py
"""
import csv
import json
import pathlib
import re
import unicodedata

import pdfplumber
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "history" / "raw"
OUT = ROOT / "data" / "history"
FIELDS = ["source", "series", "label", "freq", "date", "value"]
ERA = {"M": 1867, "T": 1911, "S": 1925, "H": 1988, "R": 2018}
MOF_FROM = "2000-01-01"  # older yields aren't needed and would triple the file


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


def boj_rows():
    for f in sorted((RAW / "boj").glob("*.json")):
        for page in json.loads(f.read_text()):
            for r in page["RESULTSET"]:
                freq = r["FREQUENCY"].split("(")[0].lower()          # daily / weekly / monthly
                v = r["VALUES"]
                for d, x in zip(v["SURVEY_DATES"], v["VALUES"]):
                    if x is None:
                        continue
                    d = str(d)
                    date = f"{d[:4]}-{d[4:6]}" if len(d) == 6 else f"{d[:4]}-{d[4:6]}-{d[6:8]}"
                    yield {"source": "BOJ", "series": r["SERIES_CODE"], "label": norm(r["NAME_OF_TIME_SERIES_J"]),
                           "freq": freq, "date": date, "value": x}


def era_date(s: str) -> str | None:
    m = re.fullmatch(r"([MTSHR])(\d+)\.(\d+)\.(\d+)", s.strip())
    if not m:
        return None
    return f"{ERA[m.group(1)] + int(m.group(2))}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"


def mof_rows():
    seen = set()
    for name in ("jgbcm.csv", "jgbcm_all.csv"):          # current month first; it wins on overlap
        p = RAW / "mof" / name
        if not p.exists():
            continue
        lines = list(csv.reader(p.read_bytes().decode("cp932").splitlines()))
        head = next(l for l in lines if l and l[0] == "基準日")
        tenors = [norm(h) for h in head[1:]]
        for l in lines:
            date = era_date(l[0]) if l else None
            if not date or date < MOF_FROM or date in seen:
                continue
            seen.add(date)
            for t, x in zip(tenors, l[1:]):
                if x.strip() in ("", "-"):
                    continue
                yrs = t.replace("年", "")
                yield {"source": "MOF", "series": f"JGB{yrs}Y", "label": f"国債金利 {t}",
                       "freq": "daily", "date": date, "value": float(x)}


def tibor_rows():
    for f in sorted((RAW / "tibor").glob("*.pdf")):
        with pdfplumber.open(f) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables():
                    head = next((r for r in table if r and "1WEEK" in (r[1] or "")), None)
                    if not head:
                        continue
                    for r in table[table.index(head) + 1:]:
                        dates = (r[0] or "").split("\n")
                        cols = {h: (c or "").split("\n") for h, c in zip(head[1:], r[1:]) if h}
                        for i, d in enumerate(dates):
                            if not re.fullmatch(r"\d{4}/\d{2}/\d{2}", d):
                                continue
                            for tenor, vals in cols.items():
                                if i < len(vals) and re.fullmatch(r"-?\d+\.\d+", vals[i]):
                                    yield {"source": "JBATA", "series": f"TIBOR_{tenor}", "label": f"全銀協日本円TIBOR {tenor}",
                                           "freq": "daily", "date": d.replace("/", "-"), "value": float(vals[i])}


def flat35_rows():
    for f in sorted((RAW / "flat35").glob("*.html")):
        t = norm(BeautifulSoup(f.read_bytes().decode("euc-jp", "replace"), "lxml").get_text(" "))
        m = re.search(r"借入金利水準\((\d{4})年(\d+)月\)", t)
        if not m:
            continue
        month = f"{m.group(1)}-{int(m.group(2)):02d}"
        # e.g. "【フラット35】 借入期間:21年以上35年以下 融資率 金利の範囲 最も多い金利 9割以下 年3.850%~年5.770% 年3.850%"
        for prod in ("フラット35", "フラット20", "フラット50"):
            seg = re.search(rf"【{prod}】 借入期間.*?9割以下 年?([\d.]+)%[~〜～]年?([\d.]+)% 年([\d.]+)%", t)
            if seg:
                for kind, val in zip(("min", "max", "mode"), seg.groups()):
                    yield {"source": "JHF", "series": f"{prod.replace('フラット', 'FLAT')}_{kind}",
                           "label": f"【{prod}】 融資率9割以下 {kind}", "freq": "monthly", "date": month, "value": float(val)}


def policy_events(boj):
    """One row per BOJ policy meeting since 2024 (decision day = statement date), plus scheduled
    future meetings. decision: change if a statement announces a change of the operating
    target / framework, else hold. basic_loan_rate_after: BOJ daily series 7 days later."""
    lr = {r["date"]: r["value"] for r in boj if r["series"] == "MADR1Z@D"}
    call = {r["date"]: r["value"] for r in boj if r["series"] == "STRDCLUCON"}
    meetings: dict[str, list[str]] = {}
    for f in sorted((RAW / "boj_statements").glob("20*.html")):
        s = BeautifulSoup(f.read_bytes(), "lxml")
        for tr in s.find_all("tr"):
            c = [norm(td.get_text(" ", strip=True)) for td in tr.find_all(["td", "th"])]
            m = re.fullmatch(r"(\d{4})年 ?(\d+)月 ?(\d+)日", c[0]) if len(c) > 1 else None
            if m and not c[1].startswith("("):
                d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                meetings.setdefault(d, []).append(re.sub(r" \[PDF.*", "", c[1]))
    import datetime as dt

    def near(series, d, days):  # first value on/after d+days (within 10 days)
        x = dt.date.fromisoformat(d) + dt.timedelta(days=days)
        for i in range(10):
            k = (x + dt.timedelta(days=i)).isoformat()
            if k in series:
                return series[k]
        return ""

    rows = []
    for d, titles in sorted(meetings.items()):
        chg = any(re.search(r"調節方針の変更|枠組みの見直し", t) for t in titles)
        rows.append({"decision_date": d, "status": "held", "decision": "change" if chg else "hold",
                     "statements": " / ".join(titles), "basic_loan_rate_after": near(lr, d, 7),
                     "call_rate_before": near(call, d, -7), "call_rate_after": near(call, d, 7)})
    sched = RAW / "boj_statements" / "schedule.html"
    if sched.exists():
        t = norm(BeautifulSoup(sched.read_bytes(), "lxml").get_text(" "))
        last = max(meetings) if meetings else ""
        # upcoming meetings appear as "2026年 ... 12月17日(木)・18日(金)" without a statement link yet
        for blk in re.finditer(r"(\d{4})年(.*?)(?=\d{4}年|$)", t):
            year = blk.group(1)
            for mm, d1, d2 in re.findall(r"(\d+)月 ?(\d+)日\([月火水木金]\)・(\d+)日\([月火水木金]\)", blk.group(2)):
                d = f"{year}-{int(mm):02d}-{int(d2):02d}"  # decision on the meeting's last day
                if d > last and d not in {r["decision_date"] for r in rows}:
                    rows.append({"decision_date": d, "status": "scheduled", "decision": "", "statements": "",
                                 "basic_loan_rate_after": "", "call_rate_before": "", "call_rate_after": ""})
    return sorted(rows, key=lambda r: r["decision_date"])


def write(path: pathlib.Path, rows) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: (r["source"], r["series"], r["date"]))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main():
    boj = list(boj_rows())
    official = boj + list(mof_rows())
    print(f"official.csv      {write(OUT / 'official.csv', official):>7} rows")

    # basic loan rate (= policy rate + 0.25 since Mar 2024) change days
    lr = sorted((r["date"], r["value"]) for r in boj if r["series"] == "MADR1Z@D")
    changes = [{"date": d, "old": p, "new": v} for (_, p), (d, v) in zip(lr, lr[1:]) if v != p]
    with (OUT / "policy_changes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "old", "new"])
        w.writeheader()
        w.writerows(changes)
    print(f"policy_changes.csv {len(changes):>6} rows")

    ev = policy_events(boj)
    with (OUT / "policy_events.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ev[0]))
        w.writeheader()
        w.writerows(ev)
    print(f"policy_events.csv  {len(ev):>6} rows")

    print(f"restricted/tibor.csv  {write(OUT / 'restricted' / 'tibor.csv', tibor_rows()):>5} rows")
    print(f"restricted/flat35.csv {write(OUT / 'restricted' / 'flat35.csv', flat35_rows()):>5} rows")

    import build_surprise  # needs official.csv + policy_events.csv written above
    build_surprise.main()


if __name__ == "__main__":
    main()
