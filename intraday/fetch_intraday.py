"""Rolling archive of 1-minute bars from Yahoo Finance (via yfinance) around BOJ meetings.

Yahoo only serves 1m bars for roughly the last 7 days, so this runs daily and merges
new bars into data/intraday/restricted/<ticker>.csv (deduplicated by timestamp).

Use: market reaction to BOJ announcements (bank stocks vs. the market, yen).
Data terms: yfinance is unofficial and Yahoo data is for personal use, so the
files stay under restricted/ (gitignored) and are never published; only derived
statistics go into the report.

Run:  intraday/.env/bin/python3 intraday/fetch_intraday.py
"""
import pathlib
import sys
import time

import pandas as pd
import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "intraday" / "restricted"

TICKERS = {
    # market / sector
    "1306.T": "TOPIX ETF",
    "1321.T": "Nikkei 225 ETF",
    "1615.T": "TOPIX Banks ETF",
    "JPY=X": "USD/JPY",
    # banks in the deposit-rate sample (listed parent where the bank itself is not listed)
    "8306.T": "MUFG",
    "8316.T": "SMFG",
    "8411.T": "Mizuho FG",
    "7182.T": "Japan Post Bank",
    "5838.T": "Rakuten Bank",
    "8331.T": "Chiba Bank",
    "5832.T": "Chugin FG (Chugoku Bank)",
    "8368.T": "Hyakugo Bank",
    "8392.T": "Oita Bank",
    "8524.T": "North Pacific Bank (Hokuyo)",
    "8344.T": "Yamagata Bank",
    "8381.T": "San-in Godo Bank",
    "8337.T": "Chiba Kogyo Bank",
    "7167.T": "Mebuki FG (Ashikaga)",
    "7180.T": "Kyushu FG (Higo, Kagoshima)",
    "7380.T": "Juroku FG",
    "8354.T": "Fukuoka FG",
    "5844.T": "Kyoto FG",
    "8366.T": "Shiga Bank",
    "8393.T": "Miyazaki Bank",
    "7350.T": "Okinawa FG",
}


def merge(path: pathlib.Path, new: pd.DataFrame) -> int:
    if path.exists():
        old = pd.read_csv(path, index_col=0, parse_dates=True)
        new = pd.concat([old, new])
    new = new[~new.index.duplicated(keep="last")].sort_index()
    new.to_csv(path)
    return len(new)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    fail = []
    for t, name in TICKERS.items():
        try:
            df = yf.Ticker(t).history(period="7d", interval="1m", auto_adjust=False, prepost=False)
        except Exception as e:  # network / Yahoo errors
            df, err = None, repr(e)
        if df is None or df.empty:
            fail.append(t)
            print(f"{t:8} {name:28} no data")
        else:
            df.index = df.index.tz_convert("Asia/Tokyo")
            df = df[["Open", "High", "Low", "Close", "Volume"]]
            n = merge(OUT / f"{t.replace('=', '_')}.csv", df)
            print(f"{t:8} {name:28} {len(df):>5} new bars ({df.index[0]:%m-%d %H:%M}–{df.index[-1]:%m-%d %H:%M}), {n} total")
        time.sleep(2)  # be gentle
    print(f"{len(TICKERS) - len(fail)} ok, {len(fail)} without data: {' '.join(fail)}")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
