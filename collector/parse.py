"""Parse saved raw pages (data/raw/YYYY-MM-DD/*) into data/rates.csv.

Output: one row per (date, bank, product, term) — long format:
  date        collection date (JST) of the raw page
  bank        bank id (banks.toml)
  bank_type   megabank / net / regional / other
  product     futsu  = standard ordinary deposit (普通預金, standard rate)
              teiki  = standard time deposit (スーパー定期 / net time deposit, < ¥3M tier)
  term_m      term in months (blank for futsu)
  rate        % per year, pre-tax, as posted
  as_of       "as of" date printed on the page, if any (YYYY-MM-DD)

Re-runnable: always rebuilds rates.csv from every saved day, so fixing a parser
fixes history too. Failures are reported per (date, bank), never silently dropped.

Run:  .pyenv/bin/python3 collector/parse.py
"""
import csv
import json
import pathlib
import re
import sys
import tomllib
import unicodedata

from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "rates.csv"
ISSUES = ROOT / "data" / "parse_issues.csv"
FIELDS = ["date", "bank", "bank_type", "product", "term_m", "rate", "as_of"]
STD_TERMS = {1, 3, 6, 12, 24, 36, 60}  # terms we require for "teiki" when posted
FUTSU_ONLY = {"rakuten"}


# ---------------------------------------------------------------- helpers

def norm(s: str) -> str:
    """NFKC (full-width → ASCII), collapse whitespace."""
    return " ".join(unicodedata.normalize("NFKC", s).split())


def term_months(label: str) -> int | None:
    s = norm(label)
    m = re.match(r"^(\d+)\s*(?:ヵ月|カ月|ヶ月|か月|ケ月|箇月|月)", s)
    if m:
        return int(m.group(1))
    m = re.match(r"^(\d+)\s*年", s)
    if m:
        return int(m.group(1)) * 12
    return None


RATE_RE = re.compile(r"(\d+\.\d+)\s*[%％]?")


def rate_of(cell: str) -> float | None:
    m = RATE_RE.search(norm(cell))
    return float(m.group(1)) if m else None


def as_of_date(text: str) -> str:
    t = norm(text)
    m = re.search(r"(?:適用期間|金利適用日)\s*[:：]?\s*(20\d{2})年(\d{1,2})月(\d{1,2})日", t)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(20\d{2})\s*[年/.]\s*(\d{1,2})\s*[月/.]\s*(\d{1,2})\s*日?\s*(?:現在|時点)", norm(text))
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def soup_of(raw: bytes) -> BeautifulSoup:
    # Strip <noscript> blocks before parsing: a GTM <noscript><iframe> (e.g. Chiba)
    # otherwise makes the parser swallow the rest of the page as iframe text.
    raw = re.sub(rb"<noscript\b.*?</noscript>", b"", raw, flags=re.S | re.I)
    s = BeautifulSoup(raw, "lxml")
    for t in s(["script", "style", "noscript"]):
        t.decompose()
    return s


def grid(table) -> list[list[str]]:
    """Table → rows of normalized cell texts, expanding colspan and rowspan."""
    rows: list[list[str]] = []
    pending: dict[tuple[int, int], str] = {}
    for r, tr in enumerate(table.find_all("tr")):
        row: list[str] = []
        c = 0
        cells = tr.find_all(["th", "td"], recursive=False) or tr.find_all(["th", "td"])
        for cell in cells:
            while (r, c) in pending:
                row.append(pending.pop((r, c))); c += 1
            txt = norm(cell.get_text(" ", strip=True))
            cs = int(cell.get("colspan", 1) or 1)
            rs = int(cell.get("rowspan", 1) or 1)
            for k in range(cs):
                row.append(txt)
                for dr in range(1, rs):
                    pending[(r + dr, c + k)] = txt
            c += cs
        while (r, c) in pending:
            row.append(pending.pop((r, c))); c += 1
        rows.append(row)
    return rows


def term_table(table, col_pick=None) -> dict[int, float]:
    """Rows = terms (first cell), columns = tiers. col_pick(header_cells) -> column index."""
    g = grid(table)
    col = 1
    if col_pick:
        for row in g[:3]:
            idx = col_pick(row)
            if idx is not None:
                col = idx
                break
    out = {}
    for row in g:
        if len(row) > col:
            t = term_months(row[0])
            v = rate_of(row[col])
            if t is not None and v is not None:
                out.setdefault(t, v)
    return out


def pick_header(pattern: str, exclude: str | None = None):
    def f(cells):
        for i, c in enumerate(cells):
            if i and re.search(pattern, c) and not (exclude and re.search(exclude, c)):
                return i
        return None
    return f


def tables_with(soup, pattern: str):
    return [t for t in soup.find_all("table") if re.search(pattern, norm(t.get_text(" ")))]


def text_rate_after(text: str, anchor: str, window: int = 120) -> float | None:
    i = norm(text).find(anchor)
    if i < 0:
        return None
    return rate_of(norm(text)[i + len(anchor): i + len(anchor) + window])


# ---------------------------------------------------------------- per-bank parsers
# Each returns (futsu_rate | None, {term_months: rate}, as_of)

def p_mufg(files):
    js = files["data"].decode("utf-8", "replace")
    d = dict(re.findall(r'"(\w\d{3})":"([^"]*)"', js))
    page = BeautifulSoup(files["page"], "lxml")
    table = page.find(id="K001").find_parent("table")
    teiki = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) >= 2 and cells[1].get("id"):
            t = term_months(cells[0].get_text())
            v = rate_of(d.get(cells[1]["id"], ""))
            if t and v is not None:
                teiki[t] = v
    as_of = as_of_date(d.get("E023", "") + "現在")
    return rate_of(d.get("K060", "")), teiki, as_of


def p_smbc(files):
    s = soup_of(files["page"])
    t = tables_with(s, r"スーパー定期")[0]
    teiki = term_table(t, pick_header(r"300万円未満"))
    futsu = text_rate_after(s.get_text(" "), "普通預金(標準金利)")
    return futsu, teiki, as_of_date(s.get_text(" "))


def p_jpbank(files):
    s = soup_of(files["page"])
    t = [t for t in tables_with(s, r"定期貯金") if not re.search(r"定額貯金", norm(t.get_text(" ")))][0]
    teiki = term_table(t, pick_header(r"^定期貯金$"))
    # The rate must follow the label directly: between a hike's announcement and its effective date
    # the page adds "※…「通常貯金」…金利改定を実施いたします(改定後利率:0.300%)" above the current rate.
    m = re.search(r"通常貯金 (\d+\.\d+)%", norm(s.get_text(" ")))
    futsu = float(m.group(1)) if m else None
    return futsu, teiki, as_of_date(s.get_text(" "))


def p_rakuten(files):
    # Time-deposit rates live in an iframe on rbweb.rakuten-bank.co.jp, whose
    # robots.txt disallows everything -> savings rate only.
    s = soup_of(files["page"])
    text = norm(s.get_text(" "))
    return text_rate_after(text, "普通預金の商品詳細説明書へ )"), {}, as_of_date(text)


def p_paypay(files):
    # The page holds two tabs: div#user = personal customers, div#userBA = business. Rates differ.
    s = soup_of(files["page"])
    text = norm((s.find(id="user") or s).get_text(" "))
    i = text.find("定期預金(ネット定期)")
    head = text[:i] if i >= 0 else text
    m = re.search(r"通常金利 (\d+\.\d+)", head) or re.search(r"現在 (?:\(単位:%\) 残高 )?金利 (?:100万円未満 )?(\d+\.\d+)", head)
    futsu = float(m.group(1)) if m else None
    teiki = {}
    if i >= 0:
        for lab, v in re.findall(r"(\d+(?:ヶ月|年)) (\d+\.\d+) ?%", text[i:i + 600]):
            teiki.setdefault(term_months(lab), float(v))
    return futsu, teiki, as_of_date(text[max(i, 0):max(i, 0) + 200])


def p_jibun(files):
    s = soup_of(files["page"])
    text = norm(s.get_text(" "))
    futsu = text_rate_after(text, "円普通預金 通常")
    i = text.find("円普通預金 円定期預金 1ヶ月")
    teiki = {}
    if i >= 0:
        seg = text[i:i + 300]
        for lab, v in re.findall(r"(\d+(?:ヶ月|年)) (\d+\.\d+) ?%", seg):
            teiki.setdefault(term_months(lab), float(v))
        return futsu, teiki, as_of_date(seg)
    return futsu, teiki, ""


def p_gmoa(files):
    s = soup_of(files["page"])
    text = norm(s.get_text(" "))
    futsu = text_rate_after(text, "円普通預金 ※")
    teiki = {}
    for t in s.find_all("table"):
        g = grid(t)
        # transposed: a header row of term labels followed by a row of rates
        for a, b in zip(g, g[1:]):
            for lab, v in zip(a, b):
                tm, r = term_months(lab), rate_of(v)
                if tm and r is not None and not term_months(v):
                    teiki.setdefault(tm, r)
    return futsu, teiki, as_of_date(text)


def p_regional_table(futsu_anchor):
    def f(files):
        s = soup_of(files["page"])
        text = norm(s.get_text(" "))
        t = tables_with(s, r"スーパー ?定期")[0]  # Hokuyo's older pages: "スーパー 定期 (300万円 未満)"
        teiki = term_table(t, pick_header(r"スーパー ?定期.*300万円 ?未満|^\(?300万円未満|300万円未満", exclude=r"以上"))
        futsu = text_rate_after(text, futsu_anchor)
        return futsu, teiki, as_of_date(text)
    return f


def p_chiba(files):
    s = soup_of(files["page"])
    text = norm(s.get_text(" "))
    ts = tables_with(s, r"スーパー定期")
    teiki = term_table(ts[0], pick_header(r"300万円未満", exclude=r"以上")) if ts else {}
    futsu = None
    for t in tables_with(s, r"普通預金"):
        for row in grid(t):
            if row and row[0] == "普通預金" and len(row) > 1:
                futsu = rate_of(row[1]); break
        if futsu is not None:
            break
    return futsu, teiki, as_of_date(text)


def p_generic(files):
    """Default for banks without a custom parser.

    teiki: the table whose rows are terms; among tables mentioning スーパー定期 prefer the
           "300万円未満" column (else the first rate column).
    futsu: a table row whose first cell is 普通預金, else the first rate shortly after
           "普通預金" in the text.
    Sanity bounds reject obviously wrong picks (returns None / {} instead).
    """
    s = soup_of(files["page"])
    text = norm(s.get_text(" "))
    teiki: dict[int, float] = {}
    tables = [t for t in s.find_all("table")
              if not re.search(r"定額|外貨|ローン|積金|財形|中途解約", norm(t.get_text(" ")))]
    tables.sort(key=lambda t: "スーパー定期" not in norm(t.get_text(" ")))
    for t in tables:
        tt = term_table(t, pick_header(r"300万円未満", exclude=r"以上"))
        if len(tt.keys() & STD_TERMS) >= 4:
            teiki = tt
            break
    futsu = None
    for t in s.find_all("table"):
        for row in grid(t):
            if len(row) > 1 and re.fullmatch(r"普通預金(\s*\(.*\))?", row[0]):
                futsu = rate_of(row[1])
                if futsu is not None:
                    break
        if futsu is not None:
            break
    if futsu is None:
        futsu = text_rate_after(text, "普通預金", window=40)
    if futsu is not None and not (0.0 <= futsu <= 1.5):
        futsu = None
    if teiki and not all(0.0 <= v <= 3.0 for v in teiki.values()):
        teiki = {}
    return futsu, teiki, as_of_date(text)


def row_table(soup, row_re: str) -> dict[int, float]:
    """Transposed tables: a header row of terms, then a row whose first cell matches row_re."""
    for t in soup.find_all("table"):
        terms = None
        for row in grid(t):
            ms = [term_months(c) for c in row[1:]]
            if sum(m is not None for m in ms) >= 4:
                terms = ms
            elif terms and row and re.fullmatch(row_re, row[0]):
                out = {m: rate_of(c) for m, c in zip(terms, row[1:]) if m is not None and rate_of(c) is not None}
                if len(out.keys() & STD_TERMS) >= 4:
                    return out
    return {}


def heading_table(soup, heading: str):
    """Tables whose nearest preceding <h1>-<h6> text equals heading."""
    for t in soup.find_all("table"):
        h = t.find_previous(re.compile(r"^h[1-6]$"))
        if h is not None and norm(h.get_text(" ", strip=True)) == heading:
            yield t


def p_tuned(futsu=None, heading=None, row=None, as_of=None):
    """p_generic plus per-bank overrides (all optional, all hand-checked against the page):
    futsu   regex; the savings rate is the first rate within 40 chars after its match
    heading time-deposit table = the one under this heading (300万円未満 column)
    row     transposed time-deposit table: row label regex (see row_table)
    as_of   regex with (year)(month)(day) groups
    """
    def parser(files):
        g_futsu, g_teiki, g_as_of = p_generic(files)
        s = soup_of(files["page"])
        text = norm(s.get_text(" "))
        f, teiki, d = g_futsu, g_teiki, g_as_of
        if futsu:
            m = re.search(futsu, text)
            f = rate_of(text[m.end(): m.end() + 40]) if m else None
        if heading:
            teiki = {}
            for t in heading_table(s, heading):
                teiki = term_table(t, pick_header(r"300万円未満", exclude=r"以上"))
                if teiki:
                    break
        if row:
            teiki = row_table(s, row)
        if as_of:
            m = re.search(as_of, text)
            d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
        if f is not None and not (0.0 <= f <= 1.5):
            f = None
        if teiki and not all(0.0 <= v <= 3.0 for v in teiki.values()):
            teiki = {}
        return f, teiki, d
    return parser


PARSERS = {
    "mufg": p_mufg,
    "smbc": p_smbc,
    "jpbank": p_jpbank,
    "rakuten": p_rakuten,
    "paypay": p_paypay,
    "jibun": p_jibun,
    "gmoa": p_gmoa,
    "hokuyo": p_regional_table("普通預金・納税準備預金・通知預金 普通預金"),
    "fukuoka": p_regional_table("普通預金商品概要説明書 普通預金"),
    "kyoto": p_regional_table("普通預金 (年利)"),
    "chiba": p_chiba,
    # added 2026-12-10 (generic parser + overrides)
    "daiwa": p_tuned(futsu=r"円普通預金金利 円普通預金金利", row=r"円定期預金"),  # first table = individuals
    "ashikaga": p_tuned(futsu=r"店頭表示金利〉.*?現在[^普]*普通預金"),
    "higo": p_tuned(futsu=r"普通預金\(WEB口座含む\)",
                    as_of=r"預金金利のご案内 (20\d\d)年(\d+)月(\d+)日 ?~"),
    "kagin": p_tuned(futsu=r"総合口座の利率\(%\) 普通預金", row=r"スーパー ?定期"),
    "yamagata": p_tuned(futsu=r"普通預金(?= (?:金利 )?\d+\.\d+%)"),  # skip the menu's "総合口座 (普通預金)"
    "okinawa": p_tuned(futsu=r"普通預金 適用金利"),
    "chibakogyo": p_tuned(futsu=r"普通預金 ちばコーギー支店 普通預金 通知預金 納税準備預金 適用金利"),
    "kiyo": p_tuned(futsu=r"(?<!外貨)普通預金(?= [\d.]+%)",heading="スーパー定期"),
}


# ---------------------------------------------------------------- main

def main() -> int:
    banks = {b["id"]: b for b in tomllib.loads((ROOT / "collector" / "banks.toml").read_text())["bank"]}
    rows, issues = [], []
    for day_dir in sorted(p for p in RAW.iterdir() if p.is_dir()):
        by_bank: dict[str, dict[str, bytes]] = {}
        for f in day_dir.iterdir():
            bank, _, src = f.stem.partition("__")
            by_bank.setdefault(bank, {})[src] = f.read_bytes()
        for bank, files in sorted(by_bank.items()):
            parser = PARSERS.get(bank, p_generic)
            try:
                futsu, teiki, as_of = parser(files)
            except Exception as e:
                issues.append((day_dir.name, bank, f"parser error: {e!r}")); continue
            btype = banks.get(bank, {}).get("type", "")
            if futsu is None:
                issues.append((day_dir.name, bank, "futsu not found"))
            else:
                rows.append([day_dir.name, bank, btype, "futsu", "", futsu, as_of])
            missing = sorted(STD_TERMS - teiki.keys())
            if missing and bank not in FUTSU_ONLY:
                issues.append((day_dir.name, bank, f"teiki terms missing: {missing}"))
            for t in sorted(teiki):
                rows.append([day_dir.name, bank, btype, "teiki", t, teiki[t], as_of])

    with OUT.open("w", newline="") as f:
        w = csv.writer(f); w.writerow(FIELDS); w.writerows(rows)
    with ISSUES.open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["date", "bank", "issue"]); w.writerows(issues)
    print(f"{len(rows)} rate rows → {OUT.relative_to(ROOT)}; {len(issues)} issue(s)")
    for i in issues:
        print("  ", *i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
