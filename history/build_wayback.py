"""Archived rate pages (fetch_wayback.py) -> past posted rates and rate-change events.

Uses the SAME per-bank parsers as the daily collector (collector/parse.py), so archived and live
numbers are comparable. A parser can fail on an old page layout; those snapshots are listed in
wayback_issues.csv rather than guessed.

Outputs (facts extracted from public pages; publishable):
  data/history/wayback_rates.csv    snapshot, bank, type, product, term_m, rate, as_of
  data/history/wayback_changes.csv  one row per change of a bank's posted rate:
      bank, type, product, term_m, old, new, last_seen_old, first_seen_new, as_of_new
      The change took effect between last_seen_old and first_seen_new (snapshot dates, JST);
      as_of_new is the page's own "as of" date on the first snapshot showing the new rate
      (often the effective date, sometimes just the page-update date).
  data/history/wayback_issues.csv   snapshots the parser could not read

Run:  .pyenv/bin/python3 history/build_wayback.py
"""
import bisect
import csv
import datetime as dt
import gzip
import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
from parse import PARSERS, p_generic, FUTSU_ONLY, STD_TERMS  # noqa: E402

RAW = ROOT / "data" / "history" / "raw" / "wayback"
OUT = ROOT / "data" / "history"
RATE_SOURCE = {"mufg": "data"}  # its page is only a template; the rates are in data.js
SANE = (0.0, 5.0)  # posted yen deposit rates outside this are parse errors


def read(path: pathlib.Path) -> bytes:
    """The archive replays some originals still gzip-compressed."""
    raw = path.read_bytes()
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def snapshots(bank: str):
    """Yield (ts, files) — for every snapshot time of any source, each source's latest copy at or
    before that time (or its earliest copy if none is older)."""
    by_src: dict[str, list[tuple[str, pathlib.Path]]] = {}
    for f in sorted((RAW / bank).glob("*__*")):
        ts, _, src = f.stem.partition("__")
        by_src.setdefault(src, []).append((ts, f))
    main = RATE_SOURCE.get(bank)  # date a snapshot by the file that holds the rates
    times = sorted({ts for src, v in by_src.items() if main in (None, src) for ts, _ in v})
    for t in times:
        files = {}
        for src, v in by_src.items():
            i = bisect.bisect_right([ts for ts, _ in v], t) - 1
            files[src] = read(v[max(i, 0)][1])
        yield t, files


def day(ts: str) -> str:
    """Archive timestamps are UTC; bank dates are Japanese, so convert (+9 h) before comparing."""
    return (dt.datetime.strptime(ts, "%Y%m%d%H%M%S") + dt.timedelta(hours=9)).date().isoformat()


def main() -> int:
    banks = {b["id"]: b for b in tomllib.loads((ROOT / "collector" / "banks.toml").read_text())["bank"]}
    rows, issues = [], []
    for bank in sorted(banks):
        if not (RAW / bank).is_dir():
            continue
        parser = PARSERS.get(bank, p_generic)
        for ts, files in snapshots(bank):
            try:
                futsu, teiki, as_of = parser(files)
            except Exception as e:
                issues.append([ts, bank, f"parser error: {e!r}"[:200]])
                continue
            vals = ([("futsu", "", futsu)] if futsu is not None else []) + [("teiki", t, v) for t, v in teiki.items()]
            vals = [v for v in vals if SANE[0] <= v[2] <= SANE[1]]
            if not vals:
                issues.append([ts, bank, "no rates found"])
                continue
            if futsu is None:
                issues.append([ts, bank, "futsu not found"])
            if bank not in FUTSU_ONLY and STD_TERMS - teiki.keys():
                issues.append([ts, bank, f"teiki terms missing: {sorted(STD_TERMS - teiki.keys())}"])
            for prod, term, v in vals:
                rows.append({"snapshot": ts, "bank": bank, "type": banks[bank]["type"], "product": prod,
                             "term_m": term, "rate": v, "as_of": as_of})

    fields = ["snapshot", "bank", "type", "product", "term_m", "rate", "as_of"]
    with (OUT / "wayback_rates.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    # changes: walk each (bank, product, term) series in time order
    series: dict[tuple, list[dict]] = {}
    for r in rows:
        series.setdefault((r["bank"], r["product"], r["term_m"]), []).append(r)
    changes = []
    for (bank, prod, term), rs in sorted(series.items(), key=lambda kv: (kv[0][0], kv[0][1], str(kv[0][2]).zfill(4))):
        rs.sort(key=lambda r: r["snapshot"])
        for a, b in zip(rs, rs[1:]):
            if abs(a["rate"] - b["rate"]) > 1e-9:
                changes.append({"bank": bank, "type": a["type"], "product": prod, "term_m": term,
                                "old": a["rate"], "new": b["rate"], "last_seen_old": day(a["snapshot"]),
                                "first_seen_new": day(b["snapshot"]), "as_of_new": b["as_of"]})
    with (OUT / "wayback_changes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(changes[0]) if changes else ["bank"])
        w.writeheader()
        w.writerows(changes)
    with (OUT / "wayback_issues.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["snapshot", "bank", "issue"])
        w.writerows(issues)
    print(f"wayback_rates.csv   {len(rows):>6} rows ({len({r['bank'] for r in rows})} banks)")
    print(f"wayback_changes.csv {len(changes):>6} rows")
    print(f"wayback_issues.csv  {len(issues):>6} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
