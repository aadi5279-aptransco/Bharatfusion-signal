"""Point-in-time public filings and corporate context from the uploaded Market Lab."""
import re
import time
import urllib.parse
import pandas as pd
from . import market as M

NSE = "https://www.nseindia.com/api"
MACRO_SYMS = {"oil": "BZ=F", "inr": "USDINR=X", "metals": "HG=F", "us": "^GSPC"}
_MACRO = {"t": 0, "v": {}}


def _num(x):
    return M.number(x)


def quarters(sym):
    """Last 8 quarters from NSE's integrated filings, in Rs crore (NSE reports Rs lakh). Consolidated when filed."""
    rows = M.get_json(f"{NSE}/NextApi/apiClient/GetQuoteApi?functionName=getIntegratedFilingData&symbol={urllib.parse.quote(sym)}", 20) or []
    by = {}
    for r in rows if isinstance(rows, list) else (rows.get("data") or []):
        q = r.get("gfrQuaterEnded")
        if not q:
            continue
        kind = r.get("gfrConsolidated") or ""
        cur = by.get(q)
        if cur is None or (kind == "Consolidated" and cur["kind"] != "Consolidated" and _num(r.get("gfrNetProLoss")) is not None):
            by[q] = {"q": q, "kind": kind, "income": _num(r.get("gfrTotalIncome")), "pbt": _num(r.get("gfrProBefTax")),
                     "profit": _num(r.get("gfrNetProLoss")), "eps": _num(r.get("gfrErnPerShare"))}
    out = []
    for q, v in by.items():
        try:
            d = pd.Timestamp(q)
        except Exception:
            continue
        out.append({**v, "date": str(d.date()), "label": d.strftime("%b %y"),
                    **{k: (v[k] / 100 if v[k] is not None else None) for k in ("income", "pbt", "profit")}})
    return sorted(out, key=lambda x: x["date"])[-8:]


def balance(sym):
    """Debt/equity and interest cover from NSE's results-comparison filing (older but the only free source)."""
    try:
        d = M.get_json(f"{NSE}/results-comparision?symbol={urllib.parse.quote(sym)}", 20)
        r = (d.get("resCmpData") or [{}])[0]
        return {"de": _num(r.get("re_debt_eqt_rat")), "icr": _num(r.get("re_int_ser_cov")), "as_of": r.get("re_to_dt")} if r else {}
    except Exception:
        return {}


def wiki(name):
    """Two or three sentences about the company from Wikipedia."""
    if not name:
        return None
    short = re.sub(r"\b(limited|ltd\.?)$", "", name.strip(), flags=re.I).strip()
    try:
        s = M.get_json("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=3&srsearch=" +
                       urllib.parse.quote(f'{short} company India'), 15)
        for hit in s.get("query", {}).get("search", []):
            title = hit["title"]
            words = [w for w in re.findall(r"[a-z]+", short.lower()) if len(w) > 2][:3]
            if not any(w in title.lower() for w in words):
                continue
            p = M.get_json("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_")), 15)
            ext = p.get("extract") or ""
            if ext:
                sent = re.split(r"(?<=[.!?])\s+", ext)
                return {"text": " ".join(sent[:3]), "url": (p.get("content_urls") or {}).get("desktop", {}).get("page"), "title": title}
    except Exception:
        return None
    return None


def macro():
    """3-month change of crude, the dollar-rupee, copper and the S&P 500 (cached 6 hours)."""
    if time.time() - _MACRO["t"] < 6 * 3600 and _MACRO["v"]:
        return _MACRO["v"]
    out = {}
    for k, y in MACRO_SYMS.items():
        try:
            d = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval=1d&range=6mo", 15)["chart"]["result"][0]
            c = [x for x in d["indicators"]["quote"][0]["close"] if x]
            out[k] = {"now": round(c[-1], 2), "chg3m": round((c[-1] / c[-64] - 1) * 100, 1) if len(c) > 64 else None}
        except Exception:
            pass
    _MACRO.update(t=time.time(), v=out)
    return out
