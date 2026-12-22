"""One-off survey of candidate banks (not part of the daily job).

For each host: robots.txt is checked BEFORE every request; the homepage is fetched,
rate-page links are followed (max ~4 pages per bank), the generic parser is tried,
and the site-terms page is scanned for bans on automated access.
Writes data/survey/<date>/<host>.json and prints a summary.

Run:  .pyenv/bin/python3 collector/survey.py host1 host2 ...
"""
import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import parse as P  # noqa: E402

UA = "rate-passthrough-research/0.1 (academic study; 1 request/day per page)"
ROOT = pathlib.Path(__file__).resolve().parent.parent
PAUSE = 3

RATE_LINK = r"円預金金利|預金金利|金利一覧|金利・手数料|金利のご案内|店頭金利|^金利$|金利情報"
TERMS_LINK = r"当サイト|本サイト|サイトのご利用|ご利用にあたって|サイトポリシー|ホームページのご利用|ウェブサイトのご利用|利用規約"
BAN = r"スクレイピング|クローラ|クローリング|自動的に(?:取得|収集|アクセス)|機械的(?:に|な)(?:取得|収集|アクセス)|ロボット(?!アドバイザー)|ボット|プログラム(?:を用いて|により|等により|等を用いて)(?:取得|収集|アクセス)|過度な負荷|負荷をかける"


class Fetcher:
    def __init__(self):
        self.robots = {}
        self.last = 0.0
        self.log = []

    def allowed(self, url):
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                raw = self._get(origin + "/robots.txt")[1]
                rp.parse(raw.decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                if e.code >= 500:
                    self.robots[origin] = None
                    return False
                rp.parse([])
            except Exception:
                self.robots[origin] = None  # unreachable: treat as not allowed
                return False
            self.robots[origin] = rp
        rp = self.robots[origin]
        return rp is not None and rp.can_fetch(UA, url)

    def _get(self, url):
        wait = PAUSE - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja"})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.geturl(), r.read()

    def get(self, url):
        """robots-checked GET. Returns (final_url, bytes) or raises."""
        if not self.allowed(url):
            self.log.append(("robots_disallow", url))
            raise PermissionError("robots.txt disallows " + url)
        final, body = self._get(url)
        if final != url and not self.allowed(final):
            self.log.append(("robots_disallow_after_redirect", final))
            raise PermissionError("robots.txt disallows redirect target " + final)
        self.log.append(("ok", url))
        return final, body


def links(base, raw, pattern):
    soup = BeautifulSoup(re.sub(rb"<noscript\b.*?</noscript>", b"", raw, flags=re.S | re.I), "lxml")
    out = []
    for a in soup.find_all("a", href=True):
        t = P.norm(a.get_text(" ", strip=True))
        if t and len(t) < 30 and re.search(pattern, t) and not re.search(r"外貨|ローン|為替|投資|保険|カード", t):
            u = urljoin(base, a["href"]).split("#")[0]
            if u.startswith("http") and u not in out:
                out.append(u)
    return out


def try_parse(raw):
    try:
        futsu, teiki, as_of = P.p_generic({"page": raw})
    except Exception:
        return None
    if futsu is None and not teiki:
        return None
    return {"futsu": futsu, "teiki": {str(k): v for k, v in sorted(teiki.items())}, "as_of": as_of,
            "std_terms": len(teiki.keys() & P.STD_TERMS)}


def survey(host):
    f = Fetcher()
    res = {"host": host, "status": "", "rate_url": "", "parsed": None, "terms_url": "", "terms_hits": [], "notes": []}
    home = f"https://{host}/"
    try:
        home_final, raw = f.get(home)
    except PermissionError:
        res["status"] = "robots_disallows_home"; return res, f.log
    except Exception as e:
        res["status"] = f"home_error: {e!r}"[:120]; return res, f.log
    if len(raw) < 2000 and b"Access Denied" in raw:
        res["status"] = "blocked (Access Denied)"; return res, f.log

    # site terms
    for u in links(home_final, raw, TERMS_LINK)[:2]:
        try:
            _, tr = f.get(u)
        except Exception as e:
            res["notes"].append(f"terms fetch failed {u}: {e!r}"[:150]); continue
        txt = P.norm(BeautifulSoup(tr, "lxml").get_text(" "))
        hits = [txt[max(0, m.start() - 60): m.end() + 40] for m in re.finditer(BAN, txt)]
        res["terms_url"] = res["terms_url"] or u
        res["terms_hits"] += hits[:3]
        if hits:
            break

    # rate page: BFS over rate links, max 4 page fetches
    queue = links(home_final, raw, RATE_LINK)[:4]
    seen, fetched = set(), 0
    best = None
    while queue and fetched < 4:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        try:
            fu, pr = f.get(u)
        except Exception as e:
            res["notes"].append(f"rate fetch failed {u}: {e!r}"[:150]); continue
        fetched += 1
        p = try_parse(pr)
        if p and (best is None or (p["std_terms"], p["futsu"] is not None) > (best[1]["std_terms"], best[1]["futsu"] is not None)):
            best = (fu, p)
            if p["std_terms"] >= 6 and p["futsu"] is not None:
                break
        for nu in links(fu, pr, r"円預金|預金金利|円預金金利|普通預金|定期預金"):
            if nu not in seen and urlsplit(nu).netloc.endswith(host.split("www.")[-1]):
                queue.append(nu)
    if best:
        res["rate_url"], res["parsed"] = best
        res["status"] = "ok" if best[1]["std_terms"] >= 6 and best[1]["futsu"] is not None else "partial"
    else:
        res["status"] = "no_rate_page_found"
    return res, f.log


def main():
    day = dt.date.today().isoformat()
    out = ROOT / "data" / "survey" / day
    out.mkdir(parents=True, exist_ok=True)
    for host in sys.argv[1:]:
        res, log = survey(host)
        res["requests"] = log
        (out / f"{host}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        p = res["parsed"] or {}
        t = p.get("teiki", {})
        print(f"{host:32} {res['status']:24} futsu={p.get('futsu')} 1y={t.get('12')} 3y={t.get('36')} 5y={t.get('60')} "
              f"terms_hits={len(res['terms_hits'])} reqs={len(log)}\n{'':32} {res['rate_url']}", flush=True)


if __name__ == "__main__":
    main()
