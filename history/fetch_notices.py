"""Find deposit-rate change notices on the banks' own news lists.

Reads each bank's news-list page(s) in START, plus linked year/page archives under the same path
(at most MAX_PAGES per bank), and keeps links whose text is about deposit rates changing.
Each list page is downloaded once and reused on re-runs (raw: data/history/raw/notices/, gitignored).
robots.txt is checked before every request (collector/fetch.py rules: same UA, >= 6 s apart).

Output: data/history/notice_candidates.csv  (bank, listed_date, title, url, list_page)
These are CANDIDATES: dates and titles still need checking against the notices themselves.
A bank with no rows means "nothing found in the pages read", not "no change".

Run:  .pyenv/bin/python3 history/fetch_notices.py [bank ...]
"""
import csv
import hashlib
import pathlib
import re
import sys
import time
import unicodedata
import urllib.request
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
from fetch import PAUSE, UA, robots_allows  # noqa: E402

RAW = ROOT / "data" / "history" / "raw" / "notices"
OUT = ROOT / "data" / "history" / "notice_candidates.csv"
MAX_PAGES = 25
START = {  # news lists linked from each bank's home page (2026-12-10)
    "mufg": ["https://www.bk.mufg.jp/news/index.html", "https://www.bk.mufg.jp/info/sonota.html",
             "https://www.bk.mufg.jp/news/back_no.html"],
    "smbc": ["https://www.smbc.co.jp/backnumber.html"],
    "jpbank": ["https://www.jp-bank.japanpost.jp/news/2026/news_2026.html",
               "https://www.jp-bank.japanpost.jp/aboutus/press/2026/abt_prs_2026.html"],
    "rakuten": ["https://www.rakuten-bank.co.jp/info/", "https://www.rakuten-bank.co.jp/press/"],
    "paypay": ["https://www.paypay-bank.co.jp/news/index.html", "https://www.paypay-bank.co.jp/company/press.html"],
    "jibun": ["https://www.jibunbank.co.jp/announcement/", "https://www.jibunbank.co.jp/corporate/news/"],
    "gmoa": ["https://gmo-aozora.com/news/"],
    "hokuyo": ["https://www.hokuyobank.co.jp/announcement/", "https://www.hokuyobank.co.jp/newsrelease/"],
    "fukuoka": ["https://www.fukuokabank.co.jp/announcement/personal/y2026/",
                "https://www.fukuokabank.co.jp/announcement/newsrelease/y2026/"],
    "kyoto": ["https://www.kyotobank.co.jp/news/2026/index.html", "https://www.kyotobank.co.jp/oshirase/2026/index.html"],
    "chugin": ["https://www.chugin.co.jp/news/"],
    "shiga": ["https://www.shigagin.com/news/service/", "https://www.shigagin.com/news/topix/"],
    "hyakugo": ["https://www.hyakugo.co.jp/whats_new/", "https://www.hyakugo.co.jp/news/"],
    "juroku": ["https://www.juroku.co.jp/news/", "https://www.juroku.co.jp/release/"],
    "yamagata": ["https://www.yamagatabank.co.jp/individual/news/"],
    "ikedasenshu": ["https://www.sihd-bk.jp/CGI/fresh_news/fresh_news.cgi?mode=back&category_cd=3"],
    "oita": ["https://www.oitabank.co.jp/csv/news.csv"],
    "miyazaki": ["https://www.miyagin.co.jp/topics/news-release/"],
    "ashikaga": ["https://www.ashikagabank.co.jp/oshirase/", "https://www.ashikagabank.co.jp/news/"],
    "kagin": ["https://www.kagin.co.jp/kojin/newsrelease.html", "https://www.kagin.co.jp/important.html"],
    "okinawa": ["https://www.okinawa-bank.co.jp/news_release/"],
    "kiyo": ["https://www.kiyobank.co.jp/personal/backnum_n.php", "https://www.kiyobank.co.jp/personal/backnum_i.php"],
    "daiwa": ["https://www.bank-daiwa.co.jp/info/"],
    "higo": ["https://www.higobank.co.jp/newsrelease/", "https://www.higobank.co.jp/info/"],
    "chibakogyo": ["https://www.chibakogyo-bank.co.jp/news/info/", "https://www.chibakogyo-bank.co.jp/news/topics/",
                   "https://www.chibakogyo-bank.co.jp/news/important/"],
    # not linked from the (script-built) home page; tried at the usual address
    "gogin": ["https://www.gogin.co.jp/news/"],
    "chiba": ["https://www.chibabank.co.jp/news/"],
    "uibank": ["https://www.uibank.co.jp/news/"],
}
CHANGE = re.compile(r"改定|引き?上げ|変更|見直し")
DEPOSIT = re.compile(r"預金|貯金|短期プライムレート")
DATE = re.compile(r"(20\d\d)\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})")
_last = 0.0


def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


def page(bank, url):
    global _last
    path = RAW / bank / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".html")
    if path.exists():
        return path.read_bytes()
    if not robots_allows(url):
        raise PermissionError("robots.txt disallows")
    time.sleep(max(0, PAUSE - (time.time() - _last)))
    _last = time.time()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
        body = r.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return body


def date_near(a):
    """Date in the link text, else in the closest enclosing element that holds only a few links."""
    el = a
    for _ in range(4):
        m = DATE.search(norm(el.get_text(" ")))
        if m:
            return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}"
        prev = el.find_previous_sibling()
        m = DATE.search(norm(prev.get_text(" "))) if prev else None
        if m:
            return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}"
        el = el.parent
        if el is None or len(el.find_all("a")) > 3:
            return ""
    return ""


def context(a):
    """Link text, or the text of its row when the title sits beside the link instead of inside it."""
    text, el = norm(a.get_text(" ")), a
    for _ in range(3):
        el = el.parent
        if el is None or len({x["href"] for x in el.find_all("a", href=True)}) > 1:
            break
        t = norm(el.get_text(" "))
        if len(t) > 200:
            break
        text = t
    return text


def csv_as_html(raw):
    """Oita's columns: id, year, month, day, title, link, ..."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932", "replace")
    rows = [r for r in csv.reader(text.splitlines()) if len(r) > 5 and r[1].isdigit()]
    return "".join(f'<p><a href="{r[5]}">{r[1]}.{r[2]}.{r[3]} {r[4]}</a></p>' for r in rows).encode()


def main(argv):
    rows = []
    for bank, starts in START.items():
        if argv and bank not in argv:
            continue
        host = urlsplit(starts[0]).netloc
        # archive pages live under the list's path with any year/file part removed
        bases = [re.sub(r"(y?20\d\d/.*|[^/]*)$", "", urlsplit(u).path) for u in starts]
        queue, seen, n, found, errs = list(starts), set(starts), 0, {}, []
        while queue and n < MAX_PAGES:
            url = queue.pop(0)
            n += 1
            try:
                raw = page(bank, url)
                if url.endswith(".csv"):  # Oita: the page builds its list from this file
                    raw = csv_as_html(raw)
                soup = BeautifulSoup(raw, "lxml")
            except Exception as e:
                errs.append(f"{url}: {e!r}"[:140])
                continue
            for a in soup.find_all("a", href=True):
                u, text, row = urldefrag(urljoin(url, a["href"]))[0], norm(a.get_text(" ")), context(a)
                p = urlsplit(u)
                if "金利" in row and DEPOSIT.search(row) and CHANGE.search(row):
                    found.setdefault(u, {"bank": bank, "listed_date": date_near(a), "title": (text if "金利" in text else row)[:160],
                                         "url": u, "list_page": url})
                label = re.fullmatch(r"(20(2[4-6]))\s*年?度?.{0,12}|\d{1,2}|次へ?|次の.*", text)
                if label and p.netloc == host and any(b != "/" and p.path.startswith(b) for b in bases) and u not in seen:
                    seen.add(u)
                    queue.append(u)
            for o in soup.find_all("option", value=True):  # year menus
                v = o["value"]
                u = urljoin(url, v)
                if (re.match(r"202[4-6]\s*年", norm(o.get_text())) and re.search(r"[/?]", v)
                        and urlsplit(u).netloc == host and u not in seen):
                    seen.add(u)
                    queue.append(u)
        rows += found.values()
        print(f"{bank:12} {n:2} pages, {len(found):3} candidates, {len(queue)} pages left unread"
              + "".join("\n    " + e for e in errs), flush=True)
    if argv:
        for r in rows:
            print(r["bank"], r["listed_date"], r["title"], r["url"])
        return 0
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["bank", "listed_date", "title", "url", "list_page"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["bank"], r["listed_date"])))
    print(f"{len(rows)} candidates from {len({r['bank'] for r in rows})} banks")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
