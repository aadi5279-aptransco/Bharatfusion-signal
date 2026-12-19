"""Steps 1 and 2 from official and exchange sources (fundamental engine, Phase 8).

Economy (read at most once a day, shared by every report):
  RBI home page          policy repo, SDF, MSF and Bank Rate, CRR, SLR, the rupee's reference rate, government bond
                         yields (the one closest to ten years is the benchmark), T-bill cut-offs and call rates, with
                         the "as on" dates the page gives
  RBI policy statement   the latest MPC resolution or minutes in RBI's press-release feed: the repo decision, stance,
                         real GDP growth and CPI inflation projections for the year (estimated: RBI's projections),
                         and the next meeting
  Federal Reserve        the latest FOMC statement in the Fed's monetary feed: the federal funds target range
  NSE                    every index's level, P/E, P/B, dividend yield and 1-year change (NIFTY 50, India VIX,
                         sector indices)
  Markets                3-month change of Brent crude, the dollar-rupee, copper and the S&P 500 (the AI dashboard's
                         existing public chart reader, insights/ai_dashboard/filings.macro)
Industry (per company): NSE's own classification (macro > sector > industry > basic industry) and sector P/E from
NSE's quote data, the NSE index of that sector (SECTOR_INDEX, a written table), and what moves such a business
(insights/ai_dashboard/industries.py) with the current reading of each driver the app measures.

A source that does not answer is reported, never filled in; a policy figure keeps the date of the statement it
came from, so a figure kept from an earlier day says so.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

RBI_HOME = 'https://www.rbi.org.in/'
RBI_FEED = 'https://www.rbi.org.in/pressreleases_rss.xml'
FED_FEED = 'https://www.federalreserve.gov/feeds/press_monetary.xml'
NSE_INDICES = 'https://www.nseindia.in/api/allIndices'
HOSTS = {'www.rbi.org.in', 'rbi.org.in', 'www.federalreserve.gov'}
LIMIT = 4 * 1024 * 1024


class SourceError(ValueError):
    """A public source that did not answer usably; the message is safe to show."""


class Guard(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https' or target.hostname not in HOSTS:
            raise SourceError('The source redirected outside its public site.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    """One read-only request to RBI's or the Fed's public site."""
    target = urlsplit(url)
    if target.scheme != 'https' or target.hostname not in HOSTS:
        raise SourceError('Only RBI\'s and the Federal Reserve\'s public sites are read here.')
    request = Request(url, headers={'User-Agent': 'BharatSignalResearch/1.0', 'Accept': 'text/html, application/xml, */*'})
    try:
        with build_opener(Guard()).open(request, timeout=25) as response:
            raw = response.read(LIMIT + 1)
    except (OSError, HTTPException, URLError) as exc:
        code = getattr(exc, 'code', None)
        raise SourceError(f'{target.hostname} returned HTTP {code}' if code else f'{target.hostname} could not be reached.') from None
    if not raw or len(raw) > LIMIT:
        raise SourceError('The response was empty or too large.')
    return raw


def text_of(raw):
    h = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)
    h = re.sub(r'(?is)<(script|style)\b.*?</\1>', ' ', h)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', h)).split())


def _f(s):
    try:
        return float(str(s).replace(',', ''))
    except (TypeError, ValueError):
        return None


def _date(s):
    for fmt in ('%B %d, %Y', '%b %d, %Y', '%d %b %Y', '%a, %d %b %Y'):
        try:
            return datetime.strptime(s.strip().replace('  ', ' '), fmt).date().isoformat()
        except (TypeError, ValueError):
            continue
    return None


def item(label, value, unit, period, source, url, kind='actual', note=''):
    return dict(label=label, value=value, unit=unit, period=period, source=source, url=url, type=kind, note=note)


# ---------------------------------------------------------------- RBI home page
RBI_RATES = (('repo', 'Policy Repo Rate', 'RBI policy repo rate'), ('sdf', 'Standing Deposit Facility Rate', 'Standing deposit facility (SDF) rate'),
             ('msf', 'Marginal Standing Facility Rate', 'Marginal standing facility (MSF) rate'), ('bank_rate', 'Bank Rate', 'Bank Rate'),
             ('crr', 'CRR', 'Cash reserve ratio (CRR)'), ('slr', 'SLR', 'Statutory liquidity ratio (SLR)'))


def parse_rbi_home(raw, today):
    t = text_of(raw)
    out = {}
    src = 'Reserve Bank of India, home page (Current Rates)'
    for key, label, name in RBI_RATES:
        m = re.search(r'(?<![A-Za-z])' + re.escape(label) + r'\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*%', t)
        if m:
            out[key] = item(name, float(m[1]), '%', 'current, as shown by RBI', src, RBI_HOME)
    m = re.search(r'INR\s*/\s*1\s*USD\s*:\s*([0-9]+\.[0-9]+)', t)
    if m:
        out['usdinr'] = item('Rupees per US dollar', float(m[1]), '₹', 'latest reference rate shown by RBI', src, RBI_HOME, note='RBI reference rate')
    asof = re.search(r'Government Securities Market.*?as on\s+([A-Z][a-z]+ \d{1,2}, \d{4})', t)
    gday = _date(asof[1]) if asof else None
    bonds = [(float(c), int(y), float(yld)) for c, y, yld in re.findall(r'([0-9]+\.[0-9]+)% GS (\d{4})\s*:\s*([0-9]+\.[0-9]+)%', t)]
    if bonds:
        c, y, yld = min(bonds, key=lambda b: abs(b[1] - (today.year + 10)))
        out['gsec10'] = item('10-year government bond yield', round(yld, 2), '%', f'as on {gday}' if gday else 'as shown by RBI',
                             src + ', Government Securities Market', RBI_HOME, note=f'{c}% GS {y}, the bond closest to ten years')
    m = re.search(r'91 day T-bills\s*:\s*([0-9]+\.[0-9]+)%', t)
    if m:
        out['tbill91'] = item('91-day Treasury bill', round(float(m[1]), 2), '%', 'last auction', src, RBI_HOME, note='cut-off at the last auction')
    m = re.search(r'Call Rates\s*:\s*([0-9]+\.[0-9]+)%\s*-\s*([0-9]+\.[0-9]+)%.*?as on\s+([A-Z][a-z]+ \d{1,2}, \d{4})', t)
    if m:
        out['call'] = item('Call money rate', f'{float(m[1]):.2f}–{float(m[2]):.2f}', '%', f'as on {_date(m[3])}', src, RBI_HOME, note='overnight, range')
    return out


# ---------------------------------------------------------------- feeds and policy statements
def feed_items(raw):
    x = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)
    out = []
    for it in re.findall(r'(?is)<item\b.*?</item>', x):
        def tag(name):
            m = re.search(rf'(?is)<{name}>(.*?)</{name}>', it)
            return html.unescape(re.sub(r'<!\[CDATA\[|\]\]>', '', m[1])).strip() if m else ''
        out.append(dict(title=tag('title'), link=tag('link'), date=tag('pubDate')))
    return out


def latest(items, pattern, hosts):
    for it in items:
        if re.search(pattern, it['title'], re.I) and urlsplit(it['link']).hostname in hosts and urlsplit(it['link']).scheme == 'https':
            return it
    return None


def parse_mpc(raw, url, published):
    """The figures RBI's Monetary Policy Committee resolution states."""
    t = text_of(raw)
    out = {}
    m = re.search(r'held its (\d+)(?:st|nd|rd|th) meeting from ([A-Z][a-z]+ \d{1,2}) to (\d{1,2}), (\d{4})', t)
    meeting = f'{m[2]} to {m[3]}, {m[4]}' if m else None
    end = _date(f'{m[2].split()[0]} {m[3]}, {m[4]}') if m else None
    src = f'RBI Monetary Policy Committee resolution{" of " + meeting if meeting else ""}'
    when = f'decided {end}' if end else (f'published {published}' if published else 'latest statement')
    m = re.search(r'voted to (increase|reduce|cut|keep|hold|retain)[^.]*?policy repo rate[^.]*?(?:by (\d+) (?:bps|basis points) )?(?:to|at|unchanged at) ([0-9.]+) per cent', t, re.I)
    if m:
        verb = m[1].lower()
        move = 'raised' if verb == 'increase' else 'cut' if verb in ('reduce', 'cut') else 'unchanged'
        bps = int(m[2]) if m[2] else 0
        out['mpc_decision'] = item('RBI repo decision', f"{move}{' by ' + str(bps) + ' bps' if bps and move != 'unchanged' else ''} to {float(m[3]):.2f}%",
                                   '', when, src, url)
        out['_move'] = dict(move=move, bps=bps if move == 'raised' else -bps if move == 'cut' else 0, decided=end)
    m = re.search(r'(?:decided to|voted to|to) (?:retain|continue with|continue|maintain|change|move to|adopt|keep)[^.]{0,20}?stance '
                  r'(?:of |to |as )?([a-z][a-z \-]+?)(?:\.|,| and )', t)
    if m:
        out['mpc_stance'] = item('RBI policy stance', m[1].strip(), '', when, src, url)
    m = re.search(r'real GDP growth for (\d{4}-\d{2}) is projected at ([0-9.]+) per cent', t, re.I)
    if m:
        out['gdp_proj'] = item(f'India GDP growth {m[1]}', float(m[2]), '%', f'fiscal year {m[1]}', src, url, 'estimated', note='real; RBI projection')
    m = re.search(r'CPI inflation for (\d{4}-\d{2}) is projected (?:at|to be) ([0-9.]+) per cent', t, re.I)
    if m:
        out['cpi_proj'] = item(f'India CPI inflation {m[1]}', float(m[2]), '%', f'fiscal year {m[1]}', src, url, 'estimated', note='RBI projection')
    m = re.search(r'Headline CPI inflation [a-z ]*? from ([0-9.]+) per cent in ([A-Z][a-z]+) to ([0-9.]+) per cent in ([A-Z][a-z]+)', t)
    if m:
        out['cpi_last'] = item('India CPI inflation, latest', float(m[3]), '%', f'{m[4]}, year on year', src, url,
                               note=f'{m[4]}, as cited by the MPC; {m[1]}% in {m[2]}')
    m = re.search(r'next meeting of the MPC is scheduled (?:for|on) ([A-Z][a-z]+ \d{1,2}(?: to \d{1,2})?, \d{4})', t)
    if m:
        out['mpc_next'] = item('Next RBI policy meeting', m[1], '', 'as announced', src, url)
    return out


def _frac(s):
    """'4-1/4' -> 4.25, '4' -> 4.0, '3-3/4' -> 3.75."""
    m = re.fullmatch(r'(\d+)(?:-(\d)/(\d))?', s.strip())
    return round(int(m[1]) + (int(m[2])/int(m[3]) if m[2] else 0), 2) if m else None


def parse_fomc(raw, url, published):
    t = text_of(raw)
    m = re.search(r'(?:decided to )?(raise|lower|maintain)[^.]*?target range for the federal funds rate (?:by ([0-9/ ]+) percentage point )?(?:to|at) '
                  r'([0-9]+(?:-[0-9]/[0-9])?) to ([0-9]+(?:-[0-9]/[0-9])?) percent', t)
    if not m:
        return {}
    lo, hi = _frac(m[3]), _frac(m[4])
    d = re.search(r'([A-Z][a-z]+ \d{2}, \d{4})\s+Federal Reserve issues FOMC statement', t)
    day = _date(d[1]) if d else None
    move = {'raise': 'raised', 'lower': 'cut', 'maintain': 'unchanged'}[m[1]]
    src = 'Federal Reserve, FOMC statement' + (f' of {day}' if day else '')
    return dict(fed=item('US federal funds target range', f'{lo:.2f}–{hi:.2f}', '%', f'decided {day}' if day else f'published {published}', src, url,
                         note=f'{move}' + (f' by {m[2].strip()} point' if m[2] and move != 'unchanged' else '')))


# ---------------------------------------------------------------- NSE indices
def parse_indices(raw):
    d = json.loads(raw)
    out = {}
    for r in d.get('data') or []:
        name, last = r.get('index'), _f(r.get('last'))
        if not name or not last:
            continue
        pe, pb, dy = (_f(r.get(k)) for k in ('pe', 'pb', 'dy'))
        out[name] = dict(last=last, pe=pe if pe else None, pb=pb if pb else None, dy=dy if dy else None,
                         chg1y=_f(r.get('perChange365d')), year_ago=r.get('date365dAgo'), day=r.get('previousDay'), group=r.get('key'))
    if not out:
        raise SourceError('NSE returned no index values.')
    return out, d.get('timestamp')


# ---------------------------------------------------------------- the day's figures
MARKETS = (('oil', 'Brent crude, US$ a barrel', 'BZ=F'), ('inr', 'US dollar in rupees', 'USDINR=X'),
           ('metals', 'Copper, US$ a pound', 'HG=F'), ('us', 'S&P 500 index', '^GSPC'))


def gather(today, get=download, nse=None, markets=None):
    """Every economy figure for the day. Each source is read once; one that fails adds a note and nothing else."""
    from insights.alpha import nse_evidence as N
    nse = nse or N.download
    items, notes, indices, idx_time = {}, [], {}, None
    try:
        items.update(parse_rbi_home(get(RBI_HOME), today))
    except Exception as exc:
        notes.append(f'RBI home page: {exc if isinstance(exc, SourceError) else "unreadable (" + type(exc).__name__ + ")"}')
    try:
        it = latest(feed_items(get(RBI_FEED)), r'Monetary Policy Committee|Monetary Policy Statement|Resolution of the Monetary Policy', HOSTS)
        if it:
            items.update(parse_mpc(get(it['link']), it['link'], _date(it['date'][:16]) or it['date']))
        else:
            notes.append('RBI policy statement: none in RBI\'s latest press releases today.')
    except Exception as exc:
        notes.append(f'RBI policy statement: {exc if isinstance(exc, SourceError) else "unreadable (" + type(exc).__name__ + ")"}')
    try:
        it = latest(feed_items(get(FED_FEED)), r'issues FOMC statement', HOSTS)
        if it:
            items.update(parse_fomc(get(it['link']), it['link'], it['date']))
        else:
            notes.append('Federal Reserve: no FOMC statement in its latest releases today.')
    except Exception as exc:
        notes.append(f'Federal Reserve: {exc if isinstance(exc, SourceError) else "unreadable (" + type(exc).__name__ + ")"}')
    try:
        indices, idx_time = parse_indices(nse(NSE_INDICES))
    except Exception as exc:
        notes.append(f'NSE index list: {exc if isinstance(exc, (SourceError, N.SourceError)) else "unreadable (" + type(exc).__name__ + ")"}')
    try:
        if markets is None:
            from insights.ai_dashboard import filings
            markets = filings.macro
        mk = markets() or {}
        for key, label, sym in MARKETS:
            x = mk.get(key) or {}
            if isinstance(x.get('now'), (int, float)):
                items[f'mkt_{key}'] = item(label, x['now'], '', f'last close before {today.isoformat()}',
                                           f'Yahoo Finance public chart ({sym})', 'https://finance.yahoo.com/quote/' + sym.replace('^', '%5E'),
                                           note='' if x.get('chg3m') is None else f"{x['chg3m']:+.1f}% in about 3 months")
                items[f'mkt_{key}']['chg3m'] = x.get('chg3m')
        if not mk:
            notes.append('Market prices (crude, rupee, copper, S&P 500): not available today.')
    except Exception as exc:
        notes.append(f'Market prices: unavailable ({type(exc).__name__}).')
    for name, key, label in (('NIFTY 50', 'nifty', 'NIFTY 50'), ('INDIA VIX', 'vix', 'India VIX')):
        x = indices.get(name)
        if x:
            items[key] = item(label, x['last'], '', f"close of {_date(x['day'].replace('-', ' ')) or x['day']}" if x.get('day') else 'latest close',
                              'NSE, all indices', 'https://www.nseindia.com/market-data/live-market-indices')
            items[key].update({k: x.get(k) for k in ('pe', 'pb', 'dy', 'chg1y', 'year_ago')})
            parts = ([f"P/E {x['pe']:g}"] if x.get('pe') else []) + ([f"P/B {x['pb']:g}"] if x.get('pb') else []) + \
                ([f"dividend yield {x['dy']:g}%"] if x.get('dy') else []) + ([f"{x['chg1y']:+.2f}% in a year"] if x.get('chg1y') is not None else [])
            items[key]['note'] = ', '.join(parts)
    move = items.pop('_move', None)
    for rec in items.values():
        rec.setdefault('retrieved', today.isoformat())
    good = sum(1 for k in ('repo', 'gdp_proj', 'fed', 'nifty') if k in items)
    status = 'READ' if not notes else 'PARTLY READ' if items else 'UNAVAILABLE'
    return dict(retrieved=today.isoformat(), status=status, items=items, indices=indices, index_time=idx_time, notes=notes, core=good,
                mpc_move=move)


def carry(today_data, previous):
    """Keep a figure an earlier day read when its source does not answer today; it keeps its own retrieval day."""
    if not previous:
        return today_data
    for key, rec in (previous.get('items') or {}).items():
        if key not in today_data['items']:
            day = rec.get('retrieved') or previous.get('retrieved')
            kept = f'kept from {day}: the source did not answer today'
            today_data['items'][key] = dict(rec, retrieved=day, note=rec['note'] if kept in (rec.get('note') or '') else
                                            ((rec.get('note') + '; ') if rec.get('note') else '') + kept)
    if not today_data.get('mpc_move') and previous.get('mpc_move'):
        today_data['mpc_move'] = previous['mpc_move']
    if not today_data.get('indices') and previous.get('indices'):
        today_data['indices'], today_data['index_time'] = previous['indices'], previous.get('index_time')
        today_data['notes'].append(f"NSE index values kept from {previous.get('retrieved')}.")
    return today_data


# ---------------------------------------------------------------- the company's industry
# NSE sector -> the NSE index of that sector. Exact sector indices first; where NSE has none, the closest thematic index,
# said as such; no index -> the NIFTY 500 for comparison only. Written 19 Dec 2026 (Phase 8).
SECTOR_INDEX = {
    'Information Technology': ('NIFTY IT', 'sector'), 'Automobile and Auto Components': ('NIFTY AUTO', 'sector'),
    'Fast Moving Consumer Goods': ('NIFTY FMCG', 'sector'), 'Metals & Mining': ('NIFTY METAL', 'sector'),
    'Oil Gas & Consumable Fuels': ('NIFTY OIL & GAS', 'sector'), 'Realty': ('NIFTY REALTY', 'sector'),
    'Media Entertainment & Publication': ('NIFTY MEDIA', 'sector'), 'Consumer Durables': ('NIFTY CONSUMER DURABLES', 'sector'),
    'Chemicals': ('NIFTY CHEMICALS', 'sector'), 'Construction Materials': ('NIFTY CEMENT', 'sector'),
    'Healthcare': ('NIFTY HEALTHCARE INDEX', 'sector'), 'Financial Services': ('NIFTY FINANCIAL SERVICES EX-BANK', 'sector'),
    'Power': ('NIFTY ENERGY', 'closest thematic'), 'Capital Goods': ('NIFTY INDIA MANUFACTURING', 'closest thematic'),
    'Construction': ('NIFTY INFRASTRUCTURE', 'closest thematic'), 'Telecommunication': ('NIFTY INDIA DIGITAL', 'closest thematic'),
    'Consumer Services': ('NIFTY INDIA CONSUMPTION', 'closest thematic'), 'Services': ('NIFTY SERVICES SECTOR', 'closest thematic'),
}
BASIC_INDEX = {'Private Sector Bank': 'NIFTY PRIVATE BANK', 'Public Sector Bank': 'NIFTY PSU BANK', 'Other Bank': 'NIFTY BANK',
               'Pharmaceuticals': 'NIFTY PHARMA'}


def sector_index(cls):
    basic, sector = (cls or {}).get('basic'), (cls or {}).get('sector') or (cls or {}).get('macro')
    if basic in BASIC_INDEX:
        return BASIC_INDEX[basic], 'sector'
    if (cls or {}).get('industry') == 'Banks':
        return 'NIFTY BANK', 'sector'
    return SECTOR_INDEX.get(sector, ('NIFTY 500', 'broad market (no NSE index for this sector)'))


FACTOR_READ = {   # the economy figure that measures each driver, and which way is "up"
    'oil': 'mkt_oil', 'metals': 'mkt_metals', 'us': 'mkt_us', 'inr': 'mkt_inr', 'rates': 'repo'}


def drivers(cls, eco):
    """What moves such a business, with today's reading of each driver the app measures and whether it helps or hurts."""
    from insights.ai_dashboard import industries as I
    what, factors = I.lookup((cls or {}).get('basic'), (cls or {}).get('macro'))
    items = (eco or {}).get('items') or {}
    out = []
    for factor, effect, why in factors:
        row = dict(factor=factor, name=I.FACTOR_NAMES.get(factor, factor), effect=effect, why=why, reading=None, verdict='not measured by the app', key=None)
        key = FACTOR_READ.get(factor)
        if key == 'repo' and (eco or {}).get('mpc_move') and items.get('repo'):
            bps = eco['mpc_move']['bps']
            row.update(reading=f"RBI {('raised' if bps > 0 else 'cut' if bps < 0 else 'held')} the repo{f' by {abs(bps)} bps' if bps else ''} to {items['repo']['value']:.2f}%",
                       key='repo', direction=-1 if bps > 0 else 1 if bps < 0 else 0)
        elif key and items.get(key) and isinstance(items[key].get('chg3m'), (int, float)):
            c = items[key]['chg3m']
            label = items[key]['label'].split(',')[0]
            hint = (' (rupee weaker)' if c > 0 else ' (rupee stronger)' if c < 0 else '') if factor == 'inr' else ''
            row.update(reading=f"{label} {c:+.1f}% in about 3 months{hint}", key=key, direction=1 if c > 2 else -1 if c < -2 else 0)
        if row['reading']:
            d, e = row.get('direction', 0), effect
            row['verdict'] = ('matters both ways' if e == 0 else 'little change' if d == 0 else 'helps' if d * e > 0 else 'hurts')
        out.append(row)
    return dict(what=what, drivers=out)


def sector(symbol, cls, eco):
    """Step 2's NSE figures for one company: its classification, its index against the NIFTY 50 and the drivers."""
    idx_name, kind = sector_index(cls)
    ind = (eco or {}).get('indices') or {}
    return dict(symbol=symbol, classification=cls, index=idx_name, index_kind=kind, index_data=ind.get(idx_name), nifty=ind.get('NIFTY 50'),
                index_time=(eco or {}).get('index_time'), **drivers(cls, eco))
