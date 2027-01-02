"""Who owns a company, from its own quarterly shareholding filings at NSE (public XBRL files): promoters and their pledges, mutual funds and how many
of them, insurers, pension funds, foreign funds, small holders. Every quarter has the moment it became public, so the past can be read as it was known.

The company is known by the ISIN inside each filing: the one in NSE's list is missing or years old for one share in three (Reliance, Aurobindo Pharma, Bank of Baroda; found on
2 January 2027).

The newest filings give percentages as fractions, older ones in per cent, and the category names changed: shares are divided by the total here."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from urllib.parse import quote
from urllib.request import Request, build_opener

from insights.alpha.nse_evidence import PublicRedirect, SourceError

LIST = 'https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&symbol='
LIMIT = 15_000_000
MONTH = dict(JAN=1, FEB=2, MAR=3, APR=4, MAY=5, JUN=6, JUL=7, AUG=8, SEP=9, OCT=10, NOV=11, DEC=12)
# category -> its names in the filings (lower case, without the ending)
NAMES = dict(total=('shareholdingpattern',), promoters=('shareholdingofpromoterandpromotergroup',), mf=('mutualfundsoruti',), insurance=('insurancecompanies',),
             aif=('alternativeinvestmentfunds',), pension=('providentfundsorpensionfunds',), banks=('banks', 'indianfinancialinstitutionsorbanks'),
             domestic=('institutionsdomestic',), foreign=('institutionsforeign',),
             small=('residentindividualshareholdersholdingnominalsharecapitaluptorstwolakh',))
_WHERE = {n: k for k, v in NAMES.items() for n in v}
_ISIN = re.compile(r'<in-bse-shp:ISIN\b[^>]*>\s*(INE[A-Z0-9]{9})\s*<')
_FACT = re.compile(r'<in-bse-shp:(NumberOfShareholders|NumberOfShares|PledgedOrEncumberedNumberOfShares|NumberOfSharesEncumberedUnderPledged|NameOfTheShareholder)\b[^>]*?'
                   r'contextRef="([^"]+)"[^>]*>([^<]*)<')


def read(url):
    request = Request(url, headers={'User-Agent': 'BharatSignal/1.0 (personal research)', 'Accept': 'application/json, application/xml, */*'})
    try:
        with build_opener(PublicRedirect()).open(request, timeout=20) as r:
            raw = r.read(LIMIT+1)
    except OSError as exc:
        code = getattr(exc, 'code', None)
        raise SourceError(f'NSE returned HTTP {code}' if code else 'NSE could not be reached.') from None
    if not raw or len(raw) > LIMIT:
        raise SourceError('The exchange answer was empty or too large.')
    return raw


def day(text):
    """'30-SEP-2026' or '16-OCT-2026 16:27:53' -> date, or None."""
    m = re.match(r'(\d{1,2})-([A-Za-z]{3})-(\d{4})', str(text or ''))
    try:
        return date(int(m.group(3)), MONTH[m.group(2).upper()], int(m.group(1))) if m else None
    except (KeyError, ValueError):
        return None


def quarter_end(d):
    return d.month in (3, 6, 9, 12) and (d+timedelta(days=1)).day == 1


def listing(raw):
    """Newest first: dict(quarter, published, url) of every quarter-end filing (not the extra ones after a deal)."""
    try:
        rows = json.loads(raw)
    except ValueError as exc:
        raise SourceError('NSE did not send the list of filings.') from exc
    out = {}
    for r in rows if isinstance(rows, list) else rows.get('data', []):
        q, p, url = day(r.get('date')), day(r.get('broadcastDate')), str(r.get('xbrl') or '')
        if q and p and quarter_end(q) and re.match(r'https://nsearchives\.nseindia\.(in|com)/corporate/xbrl/[\w.\-]+\.xml$', url) and (q not in out or p > date.fromisoformat(out[q]['published'])):
            out[q] = dict(quarter=str(q), published=str(p), url=url)
    return [out[q] for q in sorted(out, reverse=True)]


def parse(raw):
    """The categories of one filing in per cent of all shares, the number of holders, pledged promoter shares and the funds named (1% and more)."""
    text = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw
    shares, holders, named, pledged = {}, {}, {}, None
    for fact, where, value in _FACT.findall(text):
        m = re.match(r'(D_)?([A-Za-z]+?)(?:_ContextI|I|_Context(\d+)|(\d+))$', where)
        if not m:
            continue
        key, row = _WHERE.get(m.group(2).lower()), m.group(3) or m.group(4)
        if key is None:
            continue
        value = value.strip()
        if row:                                               # one named holder inside the category
            if key == 'mf':
                named.setdefault(row, {})[fact] = value
            continue
        try:
            n = float(value)
        except ValueError:
            continue
        if fact == 'NumberOfShares':
            shares[key] = shares.get(key, 0)+n if key == 'banks' else n
        elif fact == 'NumberOfShareholders':
            holders[key] = holders.get(key, 0)+int(n) if key == 'banks' else int(n)
        elif key == 'promoters':
            pledged = n
    total = shares.get('total')
    if not total:
        raise SourceError('The filing has no total number of shares.')
    pct = {k: round(100*v/total, 3) for k, v in shares.items() if k != 'total'}
    if pct and max(pct.values()) > 100.5:
        raise SourceError('The filing does not add up.')
    funds = []
    for x in named.values():
        try:
            n = float(x.get('NumberOfShares') or 0)
        except ValueError:
            continue
        if x.get('NameOfTheShareholder') and n:
            funds.append(dict(name=' '.join(x['NameOfTheShareholder'].split())[:90], pct=round(100*n/total, 2)))
    isin = _ISIN.search(text)
    return dict(issuer=isin.group(1)[:7] if isin else None, shares=total, pct=pct, holders=holders, pledged=round(100*pledged/shares['promoters'], 2) if pledged is not None and shares.get('promoters') else None,
                funds=sorted(funds, key=lambda f: -f['pct']))


class Filings:
    """Filings of a company, kept for good under fundamentals/holders; the list of filings is asked at most once a day."""
    def __init__(self, home, fetch=read):
        self.home, self.fetch = home, fetch

    def _path(self, symbol):
        p = self.home/'holders'/f'{symbol}.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def get(self, symbol, today, want=(0, 1, 4)):
        """The quarters wanted (0 the newest, 4 a year before), newest first."""
        path = self._path(symbol)
        try:
            kept = json.loads(path.read_text('utf-8'))
        except (OSError, ValueError):
            kept = dict(day=None, list=[], read={})
        if kept['day'] != str(today):
            try:
                kept.update(list=listing(self.fetch(LIST+quote(symbol, safe=''))), day=str(today))
            except SourceError:
                if not kept['list']:
                    raise
        out = []
        for i in want:
            if i >= len(kept['list']):
                continue
            f = kept['list'][i]
            have = kept['read'].get(f['quarter'])
            if not have or have.get('url') != f['url']:
                try:
                    have = dict(parse(self.fetch(f['url'])), **f)
                except SourceError:
                    continue
                kept['read'][f['quarter']] = have
            out.append(have)
        path.write_text(json.dumps(kept), 'utf-8')
        return out

