"""Daily-window monetary policy surprises for each BOJ decision (Kuttner 2001 style).

surprise = JGB yield on the decision day - yield on the previous business day,
using MOF's daily (end-of-day) yields in data/history/official.csv.
BOJ statements usually come out around midday, so the decision-day yield already
reflects the announcement. A one-day window also picks up other news that day,
so treat these as noisy proxies, not clean shocks.

z_<tenor> = change / s.d. of daily changes on non-decision days (same period),
a quick signal-to-noise check.

Output: data/history/surprises.csv
"""
import csv
import pathlib
import statistics

ROOT = pathlib.Path(__file__).resolve().parent.parent
HIST = ROOT / "data" / "history"
TENORS = ["1Y", "2Y", "5Y", "10Y"]
SINCE = "2024-01-01"  # sd window for z-scores: same period as the meeting list (2016-23 YCC pinned yields, understating noise)


def load_yields():
    y = {t: {} for t in TENORS}
    with (HIST / "official.csv").open() as f:
        for r in csv.DictReader(f):
            if r["source"] == "MOF" and r["series"].removeprefix("JGB") in y and r["value"]:
                y[r["series"].removeprefix("JGB")][r["date"]] = float(r["value"])
    return y


def main():
    y = load_yields()
    days = sorted(y["2Y"])  # business days with MOF quotes
    prev = dict(zip(days[1:], days))
    with (HIST / "policy_events.csv").open() as f:
        events = [e for e in csv.DictReader(f) if e["status"] == "held"]
    dec_days = {e["decision_date"] for e in events}

    sd = {}
    for t in TENORS:
        ch = [y[t][d] - y[t][prev[d]] for d in days[1:]
              if d >= SINCE and d not in dec_days and d in y[t] and prev[d] in y[t]]
        sd[t] = statistics.stdev(ch)

    rows = []
    for e in events:
        d = e["decision_date"]
        p = prev.get(d)
        row = {"decision_date": d, "decision": e["decision"], "prev_date": p or ""}
        cb, ca = e["call_rate_before"], e["call_rate_after"]
        row["call_change"] = round(float(ca) - float(cb), 3) if cb and ca else ""
        for t in TENORS:
            if p and d in y[t] and p in y[t]:
                v = round(y[t][d] - y[t][p], 3)
                row[f"d_{t}"], row[f"z_{t}"] = v, round(v / sd[t], 2)
            else:
                row[f"d_{t}"] = row[f"z_{t}"] = ""
        rows.append(row)

    with (HIST / "surprises.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"surprises.csv      {len(rows):>6} rows  (sd of non-decision daily changes, %pt: "
          + ", ".join(f"{t} {sd[t]:.3f}" for t in TENORS) + ")")


if __name__ == "__main__":
    main()
