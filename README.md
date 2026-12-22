# rate-passthrough

How far and how fast do BOJ policy-rate changes pass through to other Japanese
interest rates? Focus: bank posted deposit rates around the 2026-12-17/18 BOJ meeting.
See `proposal.pdf`.

## Layout

```
collector/banks.toml   bank registry: URLs, bank type, robots/terms check results
collector/fetch.py     daily raw fetcher (robots-aware, 1 request/page/day)
collector/parse.py     raw pages -> data/rates.csv (rebuilds all days; issues -> data/parse_issues.csv)
systemd/               user timer: runs fetch.py daily at ~10:00 JST
data/raw/YYYY-MM-DD/   raw page bytes per bank/source   (gitignored: not redistributable)
data/fetch_log.csv     one row per fetch attempt: status, HTTP code, size, sha256
data/rates.csv         date, bank, bank_type, product (futsu|teiki), term_m, rate, as_of
history/fetch_history.py   official series downloads (BOJ API, MOF, JBA TIBOR, JHF Flat35, BOJ meetings)
history/build_history.py   -> data/history/{official,policy_events,policy_changes}.csv (+ restricted/)
history/fetch_notices.py   bank news lists -> candidate rate-change notices
history/build_notices.py   -> data/history/announcements.csv (announced, effective, old, new) + notice_issues.csv
history/fetch_wayback.py   archived copies of the same rate pages (Internet Archive, since 2023-12)
history/build_wayback.py   -> data/history/wayback_{rates,changes,issues}.csv; independent check on the notices
history/build_levels.py    -> data/history/savings_levels.csv: each bank's savings rate at every BOJ decision
PROGRESS.json          task list shown on the home-server dashboard (~/code_box/dashboard)
env.nix                Python env (bs4, lxml, pandas, matplotlib, statsmodels, pdfplumber)
```

Fetching and parsing are separate on purpose: raw pages are saved every day, so a
parser bug or a page redesign never loses data — parsers can be fixed and re-run
over all saved days.

## Setup (already done on the home server)

```sh
nix-build env.nix -o .pyenv                       # Python env (+ GC root)
ln -sf $PWD/systemd/rate-fetch.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rate-fetch.timer
```

Check: `systemctl --user list-timers rate-fetch.timer`, `tail data/fetch_log.csv`,
`journalctl --user -u rate-fetch`.

**Note:** user timers run only while the user's systemd instance is alive (i.e. logged
in). To run even when logged out: `sudo loginctl enable-linger tomoya`.
`Persistent=true` catches up a missed run at the next start.

## Collection ethics

- Only banks whose robots.txt allows the page and whose site terms don't forbid
  automated access (checked 2026-12-09; see `tos` in `banks.toml`).
- Banks that block automated clients (みずほ, りそな, イオン) are excluded; no
  browser-UA spoofing.
- Identifying User-Agent, one request per page per day, ≥6 s between requests.
- Raw pages are not published; only derived rate figures and code.

## Historical official data (`data/history/`)

Downloaded by `history/fetch_history.py` and tidied by `history/build_history.py`; both run
after the daily bank fetch (see `systemd/rate-fetch.service`) and can be re-run any time.

| file | contents | source / terms |
|---|---|---|
| `official.csv` | long format `source,series,label,freq,date,value`: BOJ basic loan rate (daily), uncollateralized O/N call rate (daily), average posted deposit rates by term (weekly 2007-10..2022-03, monthly 2022-04..), new time-deposit rates by term (monthly, 1993..), new-loan rates by bank category (monthly, 1993..); MOF JGB yields 1–40y (daily, 2000..) | 出典：日本銀行「時系列統計データ」(non-commercial reuse with credit); 財務省「国債金利情報」(PDL1.0) |
| `policy_events.csv` | every BOJ policy meeting since 2024: decision date, change/hold, statement titles, basic loan rate and call rate around it; upcoming meetings as `scheduled` | 日本銀行 公表文・決定会合日程 |
| `policy_changes.csv` | days the basic loan rate changed since 2000 (effective dates, the business day after the decision) | derived from BOJ |
| `restricted/tibor.csv` | JBA Japanese Yen TIBOR, daily 2014-04.. | **全銀協TIBOR運営機関: private use / quotation only — gitignored, never publish** |
| `restricted/flat35.csv` | Flat35/20/50 min, max and most common rate, monthly from 2026-12 | **住宅金融支援機構: private use / quotation only — gitignored** |

Notes
- BOJ posted-rate averages are across all banks (no split by bank category); our scraped
  `data/rates.csv` is the only per-bank / per-type view.
- Flat35's history is published only as charts (values recoverable to about ±0.02 pt), so it
  is recorded monthly from 2026-12 instead.
- Policy rate since 2024-03 = basic loan rate − 0.25 (e.g. 1.25% before the 2026-12-18 meeting).

## Report (Japanese, MyST Markdown)

`report/index.md` is the text; every table, figure and most numbers come from `report/build_stats.py`.

```sh
nix-build report/env.nix -o report/.env                      # once
nix-build '<nixpkgs>' -A ipaexfont -o report/.font           # once (Japanese font for figures)
.pyenv/bin/python3 report/build_stats.py
report/.env/bin/sphinx-build -b html report report/_build    # open report/_build/index.html
```
