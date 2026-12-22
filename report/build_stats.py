"""Compute every number, table and figure used by index.md (writes report/_generated/).

Run from the project root:  .pyenv/bin/python3 report/build_stats.py
(F6 needs data/intraday/restricted/, which only exists on the collection machine.)
"""
import json
import pathlib
import tomllib

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
GEN = ROOT / "report" / "_generated"
GEN.mkdir(exist_ok=True)
D = ROOT / "data"
CS = "2026-12-17"          # cross-section day: last collection before the 2026-12-18 decision
SINCE = "2024-01-01"       # window for the noise s.d. behind z (meeting list starts 2024-01; YCC era excluded)
DEC = pd.Timestamp("2026-12-18")
TYPES = {"megabank": "メガバンク", "regional": "地方銀行等", "net": "ネット銀行", "other": "ゆうちょ銀行"}
COLOR = {"megabank": "#2a78d6", "net": "#eb6834", "regional": "#1baf7a", "other": "#eda100"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
font_manager.fontManager.addfont(ROOT / "report/.font/share/fonts/truetype/ipaexg.ttf")
plt.rcParams.update({"font.family": "IPAexGothic", "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#9a9893", "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID,
                     "text.color": INK, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
                     "figure.dpi": 200, "font.size": 9.5, "legend.fontsize": 8.5})
V = {}
f3 = "{:.3f}".format


def term(t):
    return "普通預金" if pd.isna(t) else f"定期{int(t)}か月" if t < 12 else f"定期{int(t) // 12}年"


def table(df, name, align=None):
    align = align or ["l"] + ["r"] * (len(df.columns) - 1)
    sep = {"l": ":--", "r": "--:", "c": ":-:"}
    head = "| " + " | ".join(df.columns) + " |\n|" + "|".join(sep[a] for a in align) + "|\n"
    body = "".join("| " + " | ".join("" if (isinstance(x, float) and np.isnan(x)) else str(x) for x in r) + " |\n"
                   for r in df.itertuples(index=False))
    (GEN / name).write_text(head + body)


def save(fig, name):
    fig.savefig(GEN / name, bbox_inches="tight"); plt.close(fig)


# ============================================================ bank registry and daily posted rates
reg = tomllib.loads((ROOT / "collector" / "banks.toml").read_text())["bank"]
NAME = {b["id"]: b["name"].removesuffix("銀行") or b["name"] for b in reg}
NAME.update(jpbank="ゆうちょ", jibun="auじぶん", gmoa="GMOあおぞら", daiwa="大和ネクスト")
r = pd.read_csv(D / "rates.csv")
log = pd.read_csv(D / "fetch_log.csv")
now = r[r.date == CS]
V.update(cs=CS, latest=r.date.max(), first=r.date.min(), n_days=int(r.date.nunique()), n_banks=int(now.bank.nunique()),
         n_rows=f"{len(r):,}", n_rows_cs=f"{len(now):,}",
         fetch_ok=f"{(log.status == 'ok').mean():.1%}", fetch_n=f"{len(log):,}")
bad = log[(log.status != "ok") & (log.date >= "2026-12-11")]
V.update(fail_banks="、".join(sorted({NAME[b] for b in bad.bank})) or "なし", fail_n=len(bad))
fk = log[(log.bank == "fukuoka") & (log.status != "ok")]
V.update(fukuoka_since=fk.date.min() if len(fk) else "", fukuoka_days=int(fk.date.nunique()))
fok = log[(log.bank == "fukuoka") & (log.status == "ok") & (log.date > V["fukuoka_since"])]
V["fukuoka_back"] = f"{fok.date.min()}に取得が再開した" if len(fok) else "現在も取得できていない"

# ============================================================ official series
o = pd.read_csv(D / "history" / "official.csv", dtype={"date": str})
V["n_official"] = f"{len(o):,}"
o_d = o[o.freq == "daily"].assign(t=lambda x: pd.to_datetime(x.date))
o_m = o[o.freq == "monthly"].assign(t=lambda x: pd.to_datetime(x.date + "-01"))
OFFICIAL = [  # (label, series, frequency)
    ("無担保コール翌日物", "STRDCLUCON", "d"), ("国債1年", "JGB1Y", "d"), ("国債2年", "JGB2Y", "d"),
    ("国債5年", "JGB5Y", "d"), ("国債10年", "JGB10Y", "d"),
    ("普通預金(全国平均)", "DLDR121N", "m"), ("定期預金1年(全国平均)", "DLDR43TL61YN", "m"),
    ("貸出約定平均金利(新規・総合)", "DLLR2CIDBNL1", "m")]


def series(code, f):
    x = (o_d if f == "d" else o_m)
    return x[x.series == code].set_index("t").value.sort_index()


# ============================================================ policy events, hikes
ev = pd.read_csv(D / "history" / "policy_events.csv")
held = ev[ev.status == "held"]
hk = held[held.decision == "change"].copy()
hk["d"] = pd.to_datetime(hk.decision_date)
hk["step"] = hk.call_rate_after - hk.call_rate_before
TARGET = {"2024-03-19": "−0.1 → 0~0.1", "2024-07-31": "0~0.1 → 0.25", "2025-01-24": "0.25 → 0.5",
          "2025-12-19": "0.5 → 0.75", "2026-06-16": "0.75 → 1.0", "2026-09-18": "1.0 → 1.25", "2026-12-18": "1.25 → 1.5"}
assert set(hk.decision_date) == set(TARGET), "new policy change: update TARGET"
past = hk[hk.d < DEC]
V.update(n_meet=len(held), n_hike=len(hk), n_hike_past=len(past), period_from=held.decision_date.min())

# ---------- T4: levels just before each hike, latest level, cumulative change and pass-through (official series)
SHORT = {"STRDCLUCON": "コール翌日物", "JGB1Y": "国債1年", "JGB2Y": "国債2年", "JGB5Y": "国債5年", "JGB10Y": "国債10年",
         "DLDR121N": "普通預金", "DLDR43TL61YN": "定期1年", "DLLR2CIDBNL1": "貸出(新規)"}


def before(code, f, d):  # daily: last value before the decision day; monthly: the month before the decision month
    x = series(code, f)
    if f == "d":
        return x[x.index < d].iloc[-1]
    m = x[x.index < d.to_period("M").to_timestamp()]
    return m.iloc[-1]


rows, lv0, lv1 = [], {}, {}
for _, e in hk.iterrows():
    rows.append([f"{e.d:%Y-%m-%d} の直前"] + [f3(before(c, f, e.d)) for _, c, f in OFFICIAL])
for _, c, f in OFFICIAL:
    x = series(c, f)
    lv0[c], lv1[c] = before(c, f, hk.d.iloc[0]), before(c, f, DEC)  # the 6 completed hikes
rows.append(["**累積の変化(%pt)**"] + [f"**{lv1[c] - lv0[c]:+.3f}**" for _, c, _ in OFFICIAL])
dcall = lv1["STRDCLUCON"] - lv0["STRDCLUCON"]
rows.append(["累積の転嫁率"] + [f"{(lv1[c] - lv0[c]) / dcall:.2f}" for _, c, _ in OFFICIAL])
table(pd.DataFrame(rows, columns=["時点"] + [SHORT[c] for _, c, _ in OFFICIAL]), "t4_levels.md")
V.update(cum_call=f"{dcall:+.3f}", cum_futsu=f"{lv1['DLDR121N'] - lv0['DLDR121N']:+.3f}",
         cum_teiki=f"{lv1['DLDR43TL61YN'] - lv0['DLDR43TL61YN']:+.3f}",
         cum_pass_futsu=f"{(lv1['DLDR121N'] - lv0['DLDR121N']) / dcall:.2f}",
         cum_pass_teiki=f"{(lv1['DLDR43TL61YN'] - lv0['DLDR43TL61YN']) / dcall:.2f}",
         cum_pass_j2=f"{(lv1['JGB2Y'] - lv0['JGB2Y']) / dcall:.2f}", cum_pass_j10=f"{(lv1['JGB10Y'] - lv0['JGB10Y']) / dcall:.2f}",
         cum_pass_loan=f"{(lv1['DLLR2CIDBNL1'] - lv0['DLLR2CIDBNL1']) / dcall:.2f}")

# ---------- T5: summary statistics of posted rates across banks on CS
COLS = ["商品", "銀行数", "平均", "標準偏差", "最小", "第1四分位", "中央値", "第3四分位", "最大"]


def stats(x):
    return [len(x), f3(x.mean()), f3(x.std()), f3(x.min()), f3(x.quantile(.25)), f3(x.median()), f3(x.quantile(.75)), f3(x.max())]


KEYS = [float("nan"), 1, 3, 6, 12, 24, 36, 60, 120]


def pick(df, t):
    return df[df["product"] == "futsu"] if pd.isna(t) else df[(df["product"] == "teiki") & (df.term_m == t)]


rows = [[term(t)] + stats(pick(now, t).rate) for t in KEYS]
table(pd.DataFrame(rows, columns=COLS), "t5_summary.md")
fu = now[now["product"] == "futsu"].rate
V.update(futsu_mode=f"{fu.mode()[0]:.2f}", futsu_n_mode=int((fu == fu.mode()[0]).sum()), futsu_sd=f3(fu.std()),
         t1y_med=f3(pick(now, 12).rate.median()), t1y_sd=f3(pick(now, 12).rate.std()),
         t5y_med=f3(pick(now, 60).rate.median()), t5y_sd=f3(pick(now, 60).rate.std()))
hi = now[(now["product"] == "futsu") & (now.rate != fu.mode()[0])].sort_values("rate")
V["futsu_other"] = "、".join(f"{NAME[b]}({x:.2f}%)" for b, x in zip(hi.bank, hi.rate))
call_now = series("STRDCLUCON", "d")
V.update(call_cs=f"{call_now[call_now.index <= CS].iloc[-1]:.3f}")

# ---------- T5: by bank type
rows = []
for k, ja in TYPES.items():
    g = now[now.bank_type == k]
    row = [ja, g.bank.nunique()]
    for t in (float("nan"), 3, 12, 36, 60):
        x = pick(g, t).rate
        row.append("—" if x.empty else f"{x.median():.3f}" + (f" ({x.min():.3f}~{x.max():.3f})" if x.min() != x.max() else ""))
    rows.append(row)
table(pd.DataFrame(rows, columns=["業態", "銀行数", "普通預金", "定期3か月", "定期1年", "定期3年", "定期5年"]), "t6_type.md")

# ---------- T2: sample composition
a_all = pd.read_csv(D / "history" / "announcements.csv", parse_dates=["announced", "effective"])
nb = set(a_all.bank)
unver = {b["id"] for b in reg if "not found" in b.get("tos", "")}
rows = []
for k, ja in TYPES.items():
    ids = [b["id"] for b in reg if b["type"] == k and b.get("enabled", True)]
    teiki = now[(now.bank_type == k) & (now["product"] == "teiki")].bank.nunique()
    rows.append([ja, len(ids), teiki, sum(i in nb for i in ids), sum(i in unver for i in ids)])
tot = pd.DataFrame(rows).iloc[:, 1:].sum()
rows.append(["**合計**"] + [f"**{v}**" for v in tot])
table(pd.DataFrame(rows, columns=["業態", "対象銀行数", "うち定期預金を取得", "うち改定のお知らせを取得", "うち利用規約を確認できず"]),
      "t2_sample.md")
V.update(n_notice_banks=len(nb), n_notice_rows=f"{len(a_all):,}", n_unver=len(unver),
         unver_names="、".join(NAME[i] for i in sorted(unver, key=lambda i: [b["id"] for b in reg].index(i))))

# ---------- T6: policy changes and daily surprises
sp = pd.read_csv(D / "history" / "surprises.csv").set_index("decision_date")
rows = []
for _, e in hk.iterrows():
    s = sp.loc[e.decision_date]
    rows.append([e.decision_date, TARGET[e.decision_date], "—" if pd.isna(e.step) else f"{e.step:+.3f}",
                 f"{s.d_1Y:+.3f}", f"{s.d_2Y:+.3f}", f"{s.z_2Y:+.1f}", f"{s.d_10Y:+.3f}", f"{s.z_10Y:+.1f}"])
table(pd.DataFrame(rows, columns=["決定日", "誘導目標(%)", "コールレート変化(%pt)", "国債1年 Δ", "国債2年 Δ", "z(2年)",
                                  "国債10年 Δ", "z(10年)"]), "t7_events.md")
sd = {}
for t in ("1Y", "2Y", "10Y"):
    x = series(f"JGB{t}", "d")
    ch = x.diff()[(x.index >= SINCE) & ~x.index.isin(pd.to_datetime(held.decision_date))]
    sd[t] = ch.std()
V.update(sd_2y=f"{sd['2Y']:.3f}", sd_10y=f"{sd['10Y']:.3f}", sp_jul=f"{sp.loc['2024-07-31'].d_2Y:+.3f}",
         sp_jul_z=f"{sp.loc['2024-07-31'].z_2Y:.1f}", sp_dec=f"{sp.loc['2026-12-18'].d_2Y:+.3f}",
         sp_dec_z=f"{sp.loc['2026-12-18'].z_2Y:.1f}", sp_mar=f"{sp.loc['2024-03-19'].d_2Y:+.3f}",
         sp_may=f"{sp.loc['2025-05-01'].d_2Y:+.3f}", sp_may_z=f"{sp.loc['2025-05-01'].z_2Y:.1f}")
hz = sp.loc[sp.decision == "hold", "z_2Y"].abs()
V.update(hold_big=int((hz >= 2).sum()), hold_n=len(hz))

# ---------- TA3: daily changes of JGB yields, decision days vs other days (same window as surprises.csv; basis of z)
mdays = pd.to_datetime(held.decision_date)
rows = []
for t in ("1Y", "2Y", "5Y", "10Y"):
    x = series(f"JGB{t}", "d")
    ch = x.diff()[x.index >= SINCE].dropna()
    on, off = ch[ch.index.isin(mdays)], ch[~ch.index.isin(mdays)]
    rows.append([f"国債{t.replace('Y', '年')}", len(off), f"{off.mean():+.4f}", f3(off.std()), f3(off.abs().max()),
                 len(on), f"{on.mean():+.4f}", f3(on.std()), f3(on.abs().max()), f"{on.std() / off.std():.1f}"])
table(pd.DataFrame(rows, columns=["系列", "会合のない日 N", "平均", "標準偏差", "絶対値の最大", "決定日 N", "平均",
                                  "標準偏差", "絶対値の最大", "標準偏差の比"]), "ta3_daily.md")

# ---------- T7: banks' response to past hikes (notices)
a = pd.merge_asof(a_all.sort_values("announced"), past[["d", "step"]], left_on="announced", right_on="d").dropna(subset=["d"])
a["chg"], a["lag_a"], a["lag_e"] = a.new - a.old, (a.announced - a.d).dt.days, (a.effective - a.d).dt.days
s = a[a["product"] == "futsu"]
assert not s.duplicated(["bank", "d"]).any(), "two savings changes for one bank and hike"


def rng(x, fmt="{:.0f}"):
    return f"{fmt.format(x.median())} ({fmt.format(x.min())}~{fmt.format(x.max())})"


rows = [["**A. 普通預金**"] + [""] * 6]
for d, g in s.groupby("d"):
    rows.append([d.date(), f"{g.step.iloc[0]:+.3f}", len(g), rng(g.lag_a), rng(g.lag_e), rng(g.chg, "{:+.3f}"),
                 f"{g.chg.median() / g.step.iloc[0]:.2f}"])
y = a[(a["product"] == "teiki") & (a.term_m == 12)]
b = y.groupby(["d", "bank"]).agg(chg=("chg", "sum"), step=("step", "first"), lag_a=("lag_a", "min"), lag_e=("lag_e", "min")).reset_index()
rows.append(["**B. 定期預金1年(次の利上げまでの改定幅の合計)**"] + [""] * 6)
for d, g in b.groupby("d"):
    rows.append([d.date(), f"{g.step.iloc[0]:+.3f}", len(g), rng(g.lag_a), rng(g.lag_e), rng(g.chg, "{:+.3f}"),
                 f"{g.chg.median() / g.step.iloc[0]:.2f}"])
table(pd.DataFrame(rows, columns=["決定日", "コールレート変化(%pt)", "銀行数", "発表まで(日)", "適用まで(日)",
                                  "改定幅(%pt)", "転嫁率(中央値)"]), "t8_response.md")
late = s[s.d >= "2025-01-01"]
V.update(f_lag_a=f"{late.lag_a.median():.0f}", f_lag_e=f"{late.lag_e.median():.0f}",
         f_pass=f"{(late.chg / late.step).median():.2f}", f_n=len(s),
         t_pass_lo=f"{min(g.chg.median() / g.step.iloc[0] for _, g in b.groupby('d')):.2f}",
         t_pass_hi=f"{max(g.chg.median() / g.step.iloc[0] for _, g in b.groupby('d')):.2f}")
dec = s[s.d == "2025-12-19"]
V.update(dec_n=len(dec), dec_first=str(dec.effective.min().date()), dec_min=int(dec.lag_e.min()), dec_by42=int((dec.lag_e <= 42).sum()))

# ---------- data quality: chain consistency, archive check, unchanged banks, outliers
ok = n = 0
for _, g in a_all.sort_values("announced").groupby(["bank", "product", "term_m"], dropna=False):
    p, q = g.new.to_numpy()[:-1], g.old.to_numpy()[1:]
    ok, n = ok + int((abs(p - q) < 1e-6).sum()), n + len(p)
V.update(chain_ok=ok, chain_n=n, chain_pct=f"{ok / n:.0%}")
w = pd.read_csv(D / "history" / "wayback_rates.csv", dtype={"snapshot": str})
w["day"] = (pd.to_datetime(w.snapshot, format="%Y%m%d%H%M%S") + pd.Timedelta(hours=9)).dt.normalize()  # UTC -> JST
pages = {k: g.sort_values("day") for k, g in w.assign(term_m=w.term_m.fillna(0)).groupby(["bank", "product", "term_m"])}
ann = a_all.dropna(subset=["effective"])
ok = n = 0
used = set()
for k, g in ann.assign(term_m=ann.term_m.fillna(0)).groupby(["bank", "product", "term_m"]):
    if k not in pages:
        continue
    g, pg = g.sort_values("effective"), pages[k]
    edge = [pd.Timestamp("2023-01-01"), *g.effective, pd.Timestamp("2099-01-01")]
    for i, (old, new) in enumerate(zip(g.old, g.new), 1):  # only snapshots between neighbouring changes
        before = pg[(pg.day >= edge[i - 1]) & (pg.day < edge[i])].rate
        after = pg[(pg.day >= edge[i]) & (pg.day < edge[i + 1])].rate
        for seen, said in ((before.iloc[-1:], old), (after.iloc[:1], new)):
            if len(seen):
                n, ok = n + 1, ok + int(abs(seen.iloc[0] - said) < 1e-6)
                used.add(k[0])
V.update(arc_ok=ok, arc_n=n, arc_pct=f"{ok / n:.1%}", arc_banks=len(used), n_snap=f"{w.snapshot.nunique():,}")
lv = pd.read_csv(D / "history" / "savings_levels.csv").dropna(subset=["change"])
V.update(lv_n=len(lv), lv_up=int((lv.change > 0).sum()), lv_same=int((lv.change == 0).sum()))
assert set(lv[lv.change == 0].bank) == {"uibank"}, "index.md names UI Bank as the only one; update the text"

rows = []
for t in KEYS[1:]:
    g = pick(now, t)
    q1, q3 = g.rate.quantile([.25, .75])
    lo, hi_ = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
    out = g[(g.rate < lo) | (g.rate > hi_)].sort_values("rate")
    rows.append([term(t), V["n_banks"] - len(g), f"{lo:.3f}~{hi_:.3f}",
                 "、".join(f"{NAME[b]} {x:.3f}" for b, x in zip(out.bank, out.rate)) or "なし"])
table(pd.DataFrame(rows, columns=["預入期間", "掲示のない銀行数", "外れ値でない範囲", "外れ値(銀行名と金利)"]), "ta2_outlier.md",
      align=["l", "r", "r", "l"])

# ---------- TA1: bank list
TICK = {"mufg": "8306", "smbc": "8316", "jpbank": "7182", "rakuten": "5838", "hokuyo": "8524", "fukuoka": "8354",
        "kyoto": "5844", "chiba": "8331", "chugin": "5832", "shiga": "8366", "hyakugo": "8368", "juroku": "7380",
        "gogin": "8381", "yamagata": "8344", "oita": "8392", "miyazaki": "8393", "ashikaga": "7167", "higo": "7180",
        "kagin": "7180", "okinawa": "7350", "chibakogyo": "8337"}
cnt = a_all.groupby("bank").size()
rows = []
for k in TYPES:
    for bk in [b for b in reg if b["type"] == k]:
        i = bk["id"]
        prods = "普通・定期" if (now[now.bank == i]["product"] == "teiki").any() else "普通のみ"
        rows.append([bk["name"], TYPES[k], prods, "未確認" if i in unver else "確認済", int(cnt.get(i, 0)), TICK.get(i, "—")])
table(pd.DataFrame(rows, columns=["銀行", "業態", "日次の取得", "利用規約", "お知らせの改定件数", "株価コード(図6)"]), "ta1_banks.md",
      align=["l", "l", "l", "l", "r", "r"])

# ============================================================ figures
# ---------- F1: policy rate, JGB, national averages
fig, ax = plt.subplots(figsize=(7.4, 3.6))
for code, f, c, lab, lw in (("STRDCLUCON", "d", "#2a78d6", "無担保コール翌日物", 1.8), ("JGB2Y", "d", "#8a63d2", "国債2年", 1.1),
                            ("DLDR43TL61YN", "m", "#eb6834", "定期預金1年(全国平均)", 1.8), ("DLDR121N", "m", "#1baf7a", "普通預金(全国平均)", 1.8)):
    x = series(code, f)
    x = x[x.index >= "2023-07-01"]
    (ax.step if code == "STRDCLUCON" else ax.plot)(x.index, x.values, color=c, lw=lw, label=lab, **({"where": "post"} if code == "STRDCLUCON" else {}))
    ax.annotate(f"{x.iloc[-1]:.2f}", (x.index[-1], x.iloc[-1]), xytext=(4, 0), textcoords="offset points", va="center", fontsize=8, color=c)
for d in hk.d:
    ax.axvline(d, color=MUTED, lw=.7, ls=":", zorder=0)
ax.set_ylabel("年率(%)"); ax.grid(axis="x", visible=False); ax.legend(frameon=False, loc="upper left")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y/%m"))
save(fig, "f1_official.png")

# ---------- F0: how the BOJ moves the call rate: interest on reserves (floor) and complementary lending rate (ceiling)
# Rate applied to excess reserves (補完当座預金制度の適用利率), from the BOJ statements; since 2024-03 it equals the target.
# Effective dates = first business day the new call level applies (the day after the decision; 2026-09: after holidays).
IOER = [("2023-07-01", -0.1), ("2024-03-21", 0.1), ("2024-08-01", 0.25), ("2025-01-27", 0.5), ("2025-12-22", 0.75),
        ("2026-06-17", 1.0), ("2026-09-24", 1.25), ("2026-12-21", 1.5)]
call = series("STRDCLUCON", "d")
blr = series("MADR1Z@D", "d")
io = pd.Series([v for _, v in IOER], index=pd.to_datetime([d for d, _ in IOER]))
days = call.index[call.index >= "2023-12-01"]
grid = pd.date_range("2023-12-01", days[-1])  # stop at the last call observation (the 12/21 change is not in the data yet)
fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.6, 3.3), gridspec_kw={"width_ratios": [1.7, 1]})
a1.step(grid, blr.reindex(grid, method="ffill"), where="post", color="#8a63d2", lw=1.2, label="上限:基準貸付利率(補完貸付)")
a1.step(grid, io.reindex(grid, method="ffill"), where="post", color="#c8102e", lw=1.2, ls="--", label="下限:超過準備への付利")
a1.plot(days, call[days], color="#2a78d6", lw=1.6, label="無担保コール翌日物(実績)")
a1.set_ylabel("年率(%)"); a1.grid(axis="x", visible=False); a1.legend(frameon=False, loc="upper left", fontsize=7.5)
a1.xaxis.set_major_locator(mdates.MonthLocator((1, 7))); a1.xaxis.set_major_formatter(mdates.DateFormatter("%Y/%m"))
a1.tick_params(axis="x", labelsize=7.5)
a1.set_title("(a) 金利のコリドーとコールレート", fontsize=9.5)
pal7 = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b"]
gaps, lag1 = [], []
for c, (_, e) in zip(pal7, hk.iterrows()):
    pos = call.index.searchsorted(e.d)          # index of decision day (or the next business day)
    w = call.iloc[max(pos - 5, 0): pos + 6]
    k = np.arange(len(w)) - (pos - max(pos - 5, 0))
    if pos + 5 >= len(call):
        continue                                # 2026-12: not enough days after the decision yet
    old, fin = call.iloc[pos], call.iloc[pos + 5]
    a2.plot(k, (w.values - old) / (fin - old), color=c, lw=1.4, marker="o", ms=2.5, label=f"{e.d:%Y/%m}")
    lag1.append(abs(call.iloc[pos + 1] - fin) < .01)
after = call[call.index >= "2024-08-01"]
gaps = after - io.reindex(after.index, method="ffill")
a2.axvline(0, color=INK, lw=.8, ls="--"); a2.set_xticks(range(-5, 6))
a2.set_xlabel("決定日からの営業日数"); a2.set_ylabel("5営業日後までの変化に対する割合")
a2.set_title("(b) 決定日前後の変化", fontsize=9.5); a2.legend(frameon=False, fontsize=7, loc="upper left")
fig.tight_layout()
save(fig, "f0_corridor.png")
V.update(io_gap=f"{gaps.median():+.3f}", io_gap_lo=f"{gaps.min():+.3f}", io_gap_hi=f"{gaps.max():+.3f}",
         io_n=len(lag1), io_next=int(sum(lag1)))

# ---------- F2: posted rates by term (cross-section)
fig, ax = plt.subplots(figsize=(7.4, 3.6))
ts = [None, 1, 3, 6, 12, 24, 36, 60]
for j, k in enumerate(TYPES):
    for i, t in enumerate(ts):
        g = pick(now[now.bank_type == k], float("nan") if t is None else t)
        ax.scatter(np.full(len(g), i + (j - 1.5) * .17), g.rate, s=30, color=COLOR[k], edgecolor="#fff", lw=.7, zorder=3,
                   label=f"{TYPES[k]}({now[now.bank_type == k].bank.nunique()}行)" if i == 0 else None)
for i, t in enumerate(ts):
    m = pick(now, float("nan") if t is None else t).rate.median()
    ax.plot([i - .4, i + .4], [m, m], color=INK, lw=1.1, zorder=2, label="中央値" if i == 0 else None)
cr = call_now[call_now.index <= CS].iloc[-1]
ax.axhline(cr, color="#c8102e", lw=1.3, ls="--", zorder=1, label=f"コールレート({cr:.3f}%)")
ax.set_xticks(range(len(ts)), [term(float("nan") if t is None else t).removeprefix("定期") for t in ts])
ax.set_ylabel("店頭金利(年率 %)"); ax.grid(axis="x", visible=False); ax.set_ylim(0)
ax.legend(frameon=False, loc="lower right", ncols=3)
save(fig, "f2_term.png")
cs_r = now[now.term_m.isin(ts[1:]) | (now["product"] == "futsu")]
V.update(n_above_call=int((cs_r.rate > cr).sum()), n_cs_rates=len(cs_r),
         above_banks="、".join(sorted({NAME[b] for b in cs_r[cs_r.rate > cr].bank}, key=lambda n: n)))

# ---------- F3: pass-through heatmap (official series x hike x horizon)
HEAT = [("国債1年", "JGB1Y", "d"), ("国債2年", "JGB2Y", "d"), ("国債10年", "JGB10Y", "d"), ("普通預金", "DLDR121N", "m"),
        ("定期預金1年", "DLDR43TL61YN", "m"), ("貸出(新規)", "DLLR2CIDBNL1", "m")]
H = (1, 3, 6)
ds = list(past.d)
nxt = dict(zip(ds, ds[1:] + [DEC]))
M = np.full((len(H), len(HEAT), len(ds)), np.nan)
cross = np.zeros((len(H), len(ds)), bool)
for hi_, h in enumerate(H):
    for j, d in enumerate(ds):
        end = d + pd.DateOffset(months=h)
        cross[hi_, j] = end >= nxt[d]
        step = past.set_index("d").step[d]
        for i, (_, code, f) in enumerate(HEAT):
            x = series(code, f)
            if f == "d":
                b0, b1 = x[x.index < d], x[x.index <= end]
                if len(b0) and b1.index[-1] >= end - pd.Timedelta(days=5):
                    M[hi_, i, j] = (b1.iloc[-1] - b0.iloc[-1]) / step
            else:
                m0, m1 = d.to_period("M") - 1, end.to_period("M")
                xm = x.copy(); xm.index = xm.index.to_period("M")
                if m0 in xm.index and m1 in xm.index:
                    M[hi_, i, j] = (xm[m1] - xm[m0]) / step
fig, axs = plt.subplots(1, 3, figsize=(7.6, 3.1), sharey=True)
cmap = plt.get_cmap("Blues")
for hi_, (ax, h) in enumerate(zip(axs, H)):
    ax.imshow(np.clip(M[hi_], 0, 1.2), cmap=cmap, vmin=0, vmax=1.2, aspect="auto")
    for i in range(len(HEAT)):
        for j in range(len(ds)):
            v = M[hi_, i, j]
            txt = "—" if np.isnan(v) else f"{v:.2f}" + ("†" if cross[hi_, j] else "")
            ax.text(j, i, txt, ha="center", va="center", fontsize=6.8,
                    color="#fff" if not np.isnan(v) and v > .7 else INK)
    ax.set_xticks(range(len(ds)), [d.strftime("%y/%m") for d in ds], rotation=90, fontsize=7.5)
    ax.set_title(f"{h}か月後", fontsize=9.5); ax.grid(False)
    for sp_ in ax.spines.values():
        sp_.set_visible(False)
axs[0].set_yticks(range(len(HEAT)), [h[0] for h in HEAT])
fig.tight_layout()
save(fig, "f3_heatmap.png")
mH = {h: M[k] for k, h in enumerate(H)}
V.update(h3_futsu=f"{np.nanmedian(mH[3][3]):.2f}", h3_teiki=f"{np.nanmedian(mH[3][4]):.2f}",
         h3_futsu_lo=f"{np.nanmin(mH[3][3]):.2f}", h3_futsu_hi=f"{np.nanmax(mH[3][3]):.2f}",
         h3_teiki_lo=f"{np.nanmin(mH[3][4]):.2f}", h3_teiki_hi=f"{np.nanmax(mH[3][4]):.2f}",
         h1_dep_max=f"{np.nanmax(mH[1][3:5]):.2f}", h1_j1=f"{np.nanmedian(mH[1][0]):.2f}")

# ---------- F4: cumulative share of (raising) banks that announced / applied, by days since decision
fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.2), sharey=True)
pal = ["#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b"]
for ax, col, ttl in ((axs[0], "lag_a", "発表"), (axs[1], "lag_e", "新金利の適用")):
    for c, (d, g) in zip(pal, s.groupby("d")):
        x = np.sort(g[col].to_numpy())
        ax.step(np.r_[0, x], np.r_[0, np.arange(1, len(x) + 1) / len(x)], where="post", color=c, lw=1.6,
                label=f"{d:%Y/%m}({len(x)}行)")
    ax.axvline(42, color=INK, lw=.8, ls="--")
    ax.set_title(ttl, fontsize=9.5); ax.set_xlabel("決定日からの日数"); ax.set_xlim(0, 100)
axs[1].annotate("42日(1/29に相当)", (42, .3), xytext=(60, .3), fontsize=7.5, va="center", arrowprops=dict(arrowstyle="-", color=MUTED, lw=.6))
axs[0].set_ylabel("累積割合(普通預金を引き上げた銀行=1)")
axs[0].legend(frameon=False, loc="lower right", fontsize=7.5)
fig.tight_layout()
save(fig, "f4_speed.png")

# ---------- F5: daily posted rates around the 2026-12 meeting
fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.2))
r["t"] = pd.to_datetime(r.date)
for ax, (t, ttl) in zip(axs, ((float("nan"), "普通預金"), (12, "定期預金1年"))):
    g = pick(r, t)
    for (bk, k), x in g.groupby(["bank", "bank_type"]):
        ax.step(x.t, x.rate, where="post", color=COLOR[k], lw=1.2, alpha=.85)
    ax.axvline(DEC, color=INK, lw=.8, ls="--")
    ax.set_title(ttl, fontsize=9.5); ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
    ax.set_ylabel("店頭金利(年率 %)")
for k in TYPES:
    axs[1].plot([], [], color=COLOR[k], label=TYPES[k])
axs[1].legend(frameon=False, fontsize=7.5, loc="upper left")
fig.tight_layout()
save(fig, "f5_daily.png")
chg = r.sort_values("date").groupby(["bank", "product", "term_m"], dropna=False).rate.agg(lambda x: x.nunique() > 1)
post = r[r.date > "2026-12-18"]
V.update(n_post_days=int(post.date.nunique()), n_changed=int(chg.sum()))
assert not any(k[1] == "futsu" for k in chg[chg].index), "a savings rate changed: update section 3.4"
parts = []
for bk, g in r[r.set_index(["bank", "product", "term_m"]).index.isin(chg[chg].index)].sort_values("date").groupby("bank"):
    items, day = [], None
    for (_, t), x in g.groupby(["product", "term_m"]):
        first = x.rate.iloc[0]
        d1 = x[x.rate != first].date.iloc[0]
        day = d1 if day is None else min(day, d1)
        items.append(f"{term(t).removeprefix('定期')} {first:.3f}→{x.rate.iloc[-1]:.3f}")
    parts.append(f"{NAME[bk]}銀行({day[5:7].lstrip('0')}月{day[8:].lstrip('0')}日、定期{'、'.join(items)})")
V.update(post_list="、".join(parts), post_nbanks=len(parts))
jb = pick(r[r.bank == "jibun"], 12).sort_values("date")
V.update(jb_old=f"{jb.rate.iloc[0]:.2f}", jb_new=f"{jb.rate.iloc[-1]:.2f}", jb_day=jb[jb.rate != jb.rate.iloc[0]].date.iloc[0])

# ---------- F6: intraday market reaction on 2026-12-18 (Yahoo Finance 1-minute bars; restricted, not published)
IR = D / "intraday" / "restricted"
ANN = pd.Timestamp("2026-12-18 11:53", tz="Asia/Tokyo")


def bars(tk):
    x = pd.read_csv(IR / f"{tk}.csv", index_col=0)
    x.index = pd.to_datetime(x.index, utc=True).tz_convert("Asia/Tokyo")
    return x[x.index.normalize() == ANN.normalize()]


def lunch_ret(tk):  # morning close (11:30 auction) -> 5 minutes after the afternoon open (announcement fell in the lunch break)
    x = bars(tk)
    am, pm = x[x.index <= ANN.replace(hour=11, minute=30)], x[x.index <= ANN.replace(hour=12, minute=34)]
    return (pm.Close.iloc[-1] / am.Close.iloc[-1] - 1) * 100


if IR.exists():
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.4, 4.4), sharex=True, gridspec_kw={"height_ratios": [1.4, 1]})
    for tk, lab, c in (("1615.T", "TOPIX銀行業ETF", "#1baf7a"), ("1306.T", "TOPIX ETF", "#2a78d6")):
        x = bars(tk)
        base = x[x.index <= ANN.replace(hour=11, minute=30)].Close.iloc[-1]
        y_ = (x.Close / base - 1) * 100
        y_[(y_.index > ANN.replace(hour=11, minute=30)) & (y_.index < ANN.replace(hour=12, minute=30))] = np.nan
        y_ = y_.reindex(pd.date_range(y_.index[0], y_.index[-1], freq="1min"))  # gaps (lunch) break the line
        a1.plot(y_.index, y_.values, color=c, lw=1.2, label=lab)
    fx = bars("JPY_X")
    fx = fx[(fx.index >= ANN.replace(hour=9)) & (fx.index <= ANN.replace(hour=15, minute=30))]
    a2.plot(fx.index, fx.Close, color="#eb6834", lw=1.1, label="ドル円(円/ドル)")
    for ax in (a1, a2):
        ax.axvline(ANN, color=INK, lw=.8, ls="--")
        ax.axvspan(ANN.replace(hour=11, minute=30), ANN.replace(hour=12, minute=30), color=GRID, alpha=.6, lw=0)
        ax.legend(frameon=False, loc="upper right", fontsize=8)
    a1.set_ylabel("前場終値からの変化(%)"); a2.set_ylabel("円/ドル")
    a1.text(ANN, a1.get_ylim()[1], " 11:53 公表", fontsize=8, va="top")
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=ANN.tz))
    fig.tight_layout()
    save(fig, "f6_intraday.png")
    mega = [lunch_ret(t) for t in ("8306.T", "8316.T", "8411.T")]
    regl = [lunch_ret(t) for t in ("8331.T", "5832.T", "8368.T", "8392.T", "8524.T", "8344.T", "8381.T", "8337.T", "7167.T",
                                   "7180.T", "7380.T", "8354.T", "5844.T", "8366.T", "8393.T", "7350.T")]
    f0 = fx[fx.index < ANN].Close.iloc[-1]
    f1 = fx[(fx.index >= ANN) & (fx.index <= ANN + pd.Timedelta(minutes=10))].Close
    V.update(ir_bank=f"{lunch_ret('1615.T'):+.2f}", ir_topix=f"{lunch_ret('1306.T'):+.2f}",
             ir_mega=f"{np.median(mega):+.2f}", ir_reg=f"{np.median(regl):+.2f}", ir_nreg=len(regl),
             ir_fx0=f"{f0:.2f}", ir_fx1=f"{f1.max():.2f}", ir_fx=f"{(f1.max() / f0 - 1) * 100:+.2f}",
             ir_fx20=f"{fx[fx.index <= ANN + pd.Timedelta(minutes=20)].Close.iloc[-1]:.2f}",
             ir_fx_close=f"{fx.Close.iloc[-1]:.2f}")

(GEN / "values.json").write_text(json.dumps({k: str(v) for k, v in V.items()}, ensure_ascii=False, indent=1))
print(json.dumps(V, ensure_ascii=False, indent=0))
