"""Open each candidate notice (fetch_notices.py) and extract effective date + old/new rates.

Output
  data/history/announcements.csv   bank, type, announced, effective, product, term_m, old, new, url
  data/history/notice_issues.csv   notices where the date or the rates could not be read (check by hand)
Nothing is guessed: a notice that states only the new rate, or no date, goes to notice_issues.csv.
Savings rows are taken only from lines/sections about 普通預金 (ordinary savings).
Documents are downloaded once (raw/notices/, gitignored), robots.txt checked, >= 6 s apart.

Run:  .pyenv/bin/python3 history/build_notices.py [--offline]
"""
import csv
import datetime as dt
import io
import pathlib
import re
import sys
import tomllib
import unicodedata
from urllib.parse import urljoin

import pdfplumber
from bs4 import BeautifulSoup

import fetch_notices as N

ROOT = N.ROOT
OUT = ROOT / "data" / "history"
SINCE = "2024-01-01"
NUM = r"(?<![\d.])(\d\.\d{2,4})(?![\d.])"
DATE = r"(20\d\d)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
SKIP = re.compile(r"外貨|米ドル|住宅ローン|カードローン|キャンペーン|期限前解約|譲渡性|ハビト|最大金利|金利 ?最大|岡三|各預金商品")
NOT_POSTED = re.compile(r"税引後|税引き後|優遇|プレミアム|デビュー|最大|キャンペーン|退職金|相続|サイフ|BANK|Bank|大口定期預金\)")  # not the posted rate
AFTER, BEFORE = r"(?:変更|改定|引き?上げ)後|新金利|新利率|新店頭", r"(?:変更|改定|引き?上げ)前|現行|現在|旧"


def lines_of(raw: bytes) -> list[str]:
    if raw[:4] == b"%PDF":
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    else:
        s = BeautifulSoup(raw, "lxml")
        for x in s(["script", "style", "noscript", "header", "footer", "nav"]):
            x.decompose()
        for tr in s.find_all("tr"):  # keep each table row on one line
            tr.replace_with("\n" + " ".join(c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])) + "\n")
        text = s.get_text("\n")
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(令和)\s*(\d+)\s*年", lambda m: f"{2018 + int(m[2])}年", text)
    return [re.sub(r"\s+", " ", l).strip() for l in text.split("\n") if l.strip()]


def effective(lines: list[str], announced: str) -> str:
    t = " ".join(lines)
    a = dt.date.fromisoformat(announced)

    def ok(m):
        try:
            d = dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
        return d.isoformat() if -7 <= (d - a).days <= 120 else None

    for pat in (r"(?:改定日|適用開始日|適用日|変更日|実施日|実施時期|引き?上げ日|改定実施日)[^年]{0,20}?" + DATE,
                DATE + r"\s*(?:\([^)]{1,5}\))?\s*(?:より|から|以降|付|に|適用|実施)", DATE):
        hits = [d for d in map(ok, re.finditer(pat, t)) if d]
        hits = [d for d in hits if d != announced] or (hits if pat != DATE else [])
        if hits:
            return hits[0]
    return ""


def rates(lines: list[str], title: str):
    """-> (futsu (old, new) | None, {term: (old, new)})"""
    futsu, teiki, section, pending, new_first, side = None, {}, "", None, False, ""
    tiers = compared = False
    if "普通" in title and "定期" not in title:
        section = "futsu"
    elif "定期" in title and "普通" not in title:
        section = "teiki"
    for l in lines:
        hb, ha = re.search(BEFORE, l), re.search(AFTER, l)
        if hb and ha:  # header row: some banks print the new rate first
            new_first, tiers = ha.start() < hb.start(), False
        elif re.search(r"万円未満.*万円以上", l) and not re.search(NUM, l) and not compared:
            tiers = True  # columns are deposit sizes, not old/new: such a table gives the new rate only
        compared = compared or bool(hb and ha)
        l = re.sub(r"\(税引き?後[^)]*\)", "", l)
        if not re.search(NUM, l) and bool(hb) != bool(ha):  # "before" / "after" on its own line
            side = "old" if hb else "new"
        if re.search(r"スーパー定期預金・大口", l):
            l = l.replace("・大口定期預金)", ")")
        if NOT_POSTED.search(l):
            continue
        nums = [float(x) for x in re.findall(NUM, re.sub(r"[+＋▲△-]\s*\d\.\d+", " ", l))]
        step = re.search(r"[+＋]\s*(\d\.\d+)", l)
        if len(nums) == 1 and step:  # only "new rate, +change" is printed
            nums = [round(nums[0] - float(step[1]), 4), nums[0]]
        elif len(nums) >= 2 and new_first:
            nums = [nums[1], nums[0]]
        if "普通預金" in l or "通常貯金" in l:
            section = "futsu"
        elif re.search(r"^[■【].*法人", l) and "個人のお客さま" not in l:
            section = "other"  # a table for business customers only
        elif re.search(r"定期預金|スーパー定期|定期貯金", l):
            section = "teiki"
        elif re.search(r"定額貯金|プライムレート|貯蓄預金|納税準備|通知預金|当座", l):
            section = "other"
        if tiers:
            continue
        m = re.search(r"(?<!\d)(\d{1,2})\s*(年|[かカヵケヶ箇]\s?月)", l)
        if section == "teiki" and m and len(nums) >= 2:
            t = int(m[1]) * (12 if m[2] == "年" else 1)
            if t in (1, 3, 6, 12, 24, 36, 48, 60, 84, 120):
                teiki.setdefault(t, (nums[0], nums[1]))
        elif section == "futsu" and futsu is None:
            if len(nums) >= 2:
                futsu = (nums[0], nums[1])
            elif len(nums) == 1 and side == "old" and pending is None and "普通預金" in l:
                pending = nums[0]
            elif len(nums) == 1 and side == "new" and pending is not None and "普通預金" in l:
                futsu = (pending, nums[0])
            elif len(nums) == 1 and re.search(r"(改定|変更|引き?上げ)前|現行", l):
                pending = nums[0]
            elif len(nums) == 1 and re.search(r"(改定|変更|引き?上げ)後|新", l) and pending is not None:
                futsu = (pending, nums[0])
            elif len(nums) == 1 and re.fullmatch(r"(年)?\s*\d\.\d+\s*%?", l):  # HTML cells on separate lines
                if pending is None:
                    pending = nums[0]
                else:
                    futsu = (pending, nums[0])
    return futsu, teiki


def main(argv) -> int:
    if "--offline" in argv:
        def no_net(url):
            raise RuntimeError("offline: not downloaded yet")
        N.robots_allows = no_net
    types = {b["id"]: b["type"] for b in tomllib.loads((ROOT / "collector" / "banks.toml").read_text())["bank"]}
    cands = [c for c in csv.DictReader(N.OUT.open()) if c["listed_date"] >= SINCE and not SKIP.search(c["title"])]
    rows, issues = [], []
    for c in cands:
        url, bank = c["url"], c["bank"]
        try:
            raw = N.page(bank, url)
            lines = lines_of(raw)
            futsu, teiki = rates(lines, c["title"])
            if raw[:4] != b"%PDF" and not (futsu or teiki):  # page that only links to the PDF
                for a in BeautifulSoup(raw, "lxml").find_all("a", href=re.compile(r"\.pdf($|\?)")):
                    if re.search(r"金利|詳し|こちら|ホームページ|PDF", N.norm(a.get_text(" "))) and "方針" not in a.get_text():
                        url = urljoin(url, a["href"])
                        lines = lines_of(N.page(bank, url))
                        futsu, teiki = rates(lines, c["title"])
                        break
        except Exception as e:
            issues.append([bank, c["listed_date"], c["title"], url, f"not read: {e!r}"[:150]])
            continue
        eff = effective(lines, c["listed_date"])
        vals = ([("futsu", "", *futsu)] if futsu else []) + [("teiki", t, *v) for t, v in sorted(teiki.items())]
        bad = [v for v in vals if not (0 <= v[2] < 3 and 0 <= v[3] < 3 )]
        vals = [v for v in vals if v not in bad and v[2] != v[3]]  # unchanged terms are not changes
        if bad:
            issues.append([bank, c["listed_date"], c["title"], url, f"dropped odd values: {bad}"[:150]])
        if not eff:
            issues.append([bank, c["listed_date"], c["title"], url, "no effective date"])
        if not vals:
            issues.append([bank, c["listed_date"], c["title"], url, "no old/new rates"])
        for prod, term, old, new in vals:
            rows.append([bank, types.get(bank, ""), c["listed_date"], eff, prod, term, old, new, url])
    first = {}  # the same change is often announced twice (release + notice): keep the earliest
    for r in sorted(rows, key=lambda r: r[2]):
        first.setdefault((r[0], *r[4:8]), r)  # same bank, product, term, old and new rate
    rows = sorted(first.values(), key=lambda r: (r[0], r[4], r[5] or 0, r[2]))
    for name, head, data in (
            ("announcements.csv", ["bank", "type", "announced", "effective", "product", "term_m", "old", "new", "url"], rows),
            ("notice_issues.csv", ["bank", "announced", "title", "url", "issue"], issues)):
        with (OUT / name).open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(data)
    print(f"{len(cands)} notices -> {len(rows)} rate rows, {len({r[0] for r in rows})} banks; {len(issues)} issues")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
