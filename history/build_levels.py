"""Every bank's savings rate on each BOJ decision day -> who responded to each hike, and by how much.

announcements.csv only holds banks that announced a change, so banks that did nothing are invisible
there. Here each bank's rate is pinned down from dated observations: archived pages, the daily
collection, and notices (old rate the day before the effective date, new rate on it).
An archived page also proves its rate for the "as of" date it prints. A level counts as known on
day D only if the nearest observations on both sides agree; otherwise it is left blank, not guessed.

Output  data/history/savings_levels.csv   bank, type, hike, level_before, level_next, change
        (level_next = on the next hike's decision day; for the latest hike, the latest collection day)

Run:  .pyenv/bin/python3 history/build_levels.py   (after build_wayback.py and build_notices.py)
"""
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
H = ROOT / "data" / "history"


def main():
    day = pd.Timedelta(days=1)
    live = pd.read_csv(ROOT / "data" / "rates.csv", parse_dates=["date"])
    live = live[live["product"] == "futsu"]
    types = live.drop_duplicates("bank").set_index("bank").bank_type
    w = pd.read_csv(H / "wayback_rates.csv", dtype={"snapshot": str})
    w = w[w["product"] == "futsu"]
    w["date"] = (pd.to_datetime(w.snapshot, format="%Y%m%d%H%M%S") + pd.Timedelta(hours=9)).dt.normalize()
    asof = w.assign(date=pd.to_datetime(w.as_of)).dropna(subset=["date"])
    asof = asof[asof.date <= pd.to_datetime(asof.snapshot.str[:8]) + day]
    a = pd.read_csv(H / "announcements.csv", parse_dates=["effective"]).dropna(subset=["effective"])
    a = a[a["product"] == "futsu"]
    obs = pd.concat([live[["bank", "date", "rate"]], w[["bank", "date", "rate"]], asof[["bank", "date", "rate"]],
                     pd.DataFrame({"bank": a.bank, "date": a.effective - day, "rate": a.old}),
                     pd.DataFrame({"bank": a.bank, "date": a.effective, "rate": a.new})])
    clash = obs.groupby(["bank", "date"]).rate.nunique()
    if (clash > 1).any():
        print("conflicting observations on one day:\n", clash[clash > 1])
    ev = pd.read_csv(H / "policy_events.csv", parse_dates=["decision_date"])
    hikes = list(ev[(ev.status == "held") & (ev.decision == "change")].decision_date)

    def level(g, d):
        lo, hi = g[g.date <= d].rate, g[g.date >= d].rate
        if len(lo) and len(hi) and abs(lo.iloc[-1] - hi.iloc[0]) < 1e-9:
            return hi.iloc[0]
        return float("nan")

    rows = []
    for bank, g in obs.sort_values(["date", "rate"]).groupby("bank"):
        marks = [level(g, d) for d in hikes] + [g.rate.iloc[-1]]
        for d, p, q in zip(hikes, marks, marks[1:]):
            rows.append([bank, types.get(bank, ""), d.date(), p, q, round(q - p, 4)])
    out = pd.DataFrame(rows, columns=["bank", "type", "hike", "level_before", "level_next", "change"])
    out.to_csv(H / "savings_levels.csv", index=False)
    print(out.pivot(index="bank", columns="hike", values="change").to_string())
    print(out.groupby("hike").change.agg(["count", "mean", "median", "min", "max"]))
    print("no change:", out[out.change == 0][["bank", "hike"]].values.tolist())


if __name__ == "__main__":
    main()
