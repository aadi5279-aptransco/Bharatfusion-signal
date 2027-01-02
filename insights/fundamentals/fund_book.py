"""Why do mutual funds hold a share: because a manager chose it, or because an index contains it?

The user's post of 2 January 2027 (Cupid): 99.6% of the shares that funds held belonged to index funds, which have no opinion. Nobody publishes that split, so it is
worked out here once a month from official pages:

  index funds   AMFI's tracking-error list: every index fund and ETF with the index it follows, for the last day of a month
  their size    AMFI's average assets of every scheme, by quarter
  the weights   the month-end portfolios of six fund houses that publish plain files open to programs (HOUSES). All funds on one index hold the same weights, so one
                readable fund an index is enough; its weight times the money in ALL funds on that index is what index funds hold of a share
  the choice    the actively managed share funds of the same six houses: how many hold the share, how much of the fund it is, and what changed in a month

Companies are matched by the issuer part of the ISIN (its first seven characters): a split changes the rest. AMFI allows personal, non-commercial use; the files stay on
this PC. Houses whose pages refuse programs, need a sign-in or hide their lists are left out, and the card says how many funds were read."""
from __future__ import annotations

import gzip
import html
import io
import json
import re
import threading
import time
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from statistics import median
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from insights import files
from insights.fundamentals import xlsx as X

AMFI = 'https://www.amfiindia.com/api/'
MOTILAL = 'https://www.motilaloswalmf.com/content/aem-cloud-dept-backend-motilal-oswal/api/search-documents.json?searchQuery=&type=mf&category=month end portfolio'
HOUSES = {'Nippon India': 'https://mf.nipponindiaim.com/investor-service/downloads/factsheet-portfolio-and-other-disclosures',
          'Motilal Oswal': MOTILAL,
          'DSP': 'https://www.dspim.com/mandatory-disclosures/portfolio-disclosures',
          'Tata': 'https://www.tatamutualfund.com/schemes-related/portfolio',
          'Groww': 'https://growwmf.in/statutory-disclosure/portfolio',
          'PPFAS': 'https://amc.ppfas.com/downloads/portfolio-disclosure/'}
HOSTS = ('amfiindia.com', 'motilaloswalmf.com', 'nipponindiaim.com', 'dspim.com', 'tatamutualfund.com', 'growwmf.in', 'ppfas.com')
LIMIT = 60_000_000
MONTHS = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
LONG = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
SHARE = re.compile(r'^IN[E9][A-Z0-9]{4}01[A-Z0-9]{2}\d$')        # an equity share, not a bond or a fund
ANY = re.compile(r'^IN[A-Z0-9]{9}\d$')
PASSIVE = re.compile(r'(?i)\b(index|etf|bees|fof|fund of funds?|nifty|sensex)\b')
HEDGED = re.compile(r'(?i)arbitrage')                            # holds shares against sold futures: no opinion either
VERSION = 1
COMPLETE = 60                                                    # fund houses in a finished quarter of AMFI's sizes (100 and more)
_last, _turn = {}, threading.Lock()


class Unavailable(ValueError):
    pass


def fetch(url, timeout=40):
    host = urlsplit(url).hostname or ''
    if not url.startswith('https://') or not any(host == h or host.endswith('.'+h) for h in HOSTS):
        raise Unavailable('Not one of the fund houses read here')
    request = Request(quote(url, safe=':/?&=%#+,;~'), headers={'User-Agent': 'BharatSignalResearch/1.0', 'Accept': '*/*'})
    with _turn:                                                   # AMFI answers 429 to quick calls: three seconds between two calls to one site
        wait = _last.get(host, -1e9)+3-time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()
    for again in (True, False):
        try:
            with urlopen(request, timeout=timeout) as r:
                final = urlsplit(r.geturl()).hostname or ''
                if not any(final == h or final.endswith('.'+h) for h in HOSTS):
                    raise Unavailable('The page led to another site')
                raw = r.read(LIMIT+1)
            break
        except OSError as exc:
            code = getattr(exc, 'code', None)
            if again and code is not None and code >= 500:        # the server stumbled: once more. A refusal (4xx) is never asked again.
                time.sleep(3)
                continue
            raise Unavailable(f'{host} did not answer ({code or type(exc).__name__})') from None
    if len(raw) > LIMIT:
        raise Unavailable('The file is too large')
    return gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw


# ------------------------------------------------------------------------------------------------------------- names
def scheme_key(name):
    """One key for 'X Fund', 'X Fund - Direct Plan - Growth' and 'X Fund (formerly known as Y)'."""
    s = re.split(r'\s*[-(]?\s*\(?(?:formerly|erstwhile)', str(name).lower().replace('&', ' and '))[0]
    s = re.sub(r'\b(direct|regular)\b.*$', '', s)
    s = re.sub(r'[-–]\s*(growth|idcw|income|payout|reinvest|dividend|bonus).*$', '', s)
    return re.sub(r'[^a-z0-9]+', '', s)


def index_key(name):
    """'Nifty 50 TRI', 'NIFTY 50 Total Return Index' and 'Nifty 50 Index - TRI' are one index."""
    s = str(name).lower().replace('s&p', ' ').replace('&', ' and ').replace('nify', 'nifty')
    s = re.sub(r'\(.*?\)|total returns?|\btri\b|\btr\b|\bindex\b|\binr\b|[^a-z0-9]+', ' ', s)
    return re.sub(r'\s+', '', s)


def index_name(name):
    s = re.sub(r'(?i)\(.*?\)|s&p\s*|total returns?|\btri\b|\bindex\b|\s-\s*$|-\s*(?=$)', ' ', str(name))
    return re.sub(r'(?i)^nifty(?=[\s\d])', 'NIFTY', ' '.join(s.replace(' - ', ' ').split()).strip(' -'))


def shares_index(key):
    """Is it an index of Indian shares (not bonds, gold, money or foreign markets)?"""
    return bool(re.match(r'(nifty|bse|cpse|sensex)', key)) and not re.search(r'1drate|sdl|gsec|gilt|bond|liquid|gold|silver|debt|crisil|overnight|commodityprice|arbitrage', key)


def momentum_index(key):
    """Chosen by past price strength: a share that falls is sold at the next review."""
    return bool(re.search(r'alpha|momentum', key))


# -------------------------------------------------------------------------------------------------------------- AMFI
def month_end(y, m):
    return date(y+(m == 12), m % 12+1, 1)-timedelta(days=1)


def followers(end, get=fetch):
    """scheme key -> (scheme, index) of every index fund and ETF on the last reported day of the month."""
    best = {}
    for back in range(6):
        d = end-timedelta(days=back)
        rows = json.loads(get(f'{AMFI}tracking-error-data?MF_ID=all&strdt={d:%d}-{MONTHS[d.month-1]}-{d:%Y}')).get('data') or []
        got = {scheme_key(r['Scheme_Name']): (r['Scheme_Name'], r['Benchmark']) for r in rows if r.get('Scheme_Name') and r.get('Benchmark')}
        if len(got) > len(best):
            best = got
        if len(best) >= 300:
            break
    if len(best) < 300:
        raise Unavailable('AMFI has no complete list of index funds for this month')
    return best


def sizes(end, get=fetch):
    """(scheme key -> average assets in crore rupees, the quarter they are of): the quarter of `end`, or the one before while that is not complete."""
    ask = lambda tail: json.loads(get(AMFI+'average-aum-schemewise?strType=Typewise'+tail+'&MF_ID=0')).get('data') or []
    years, periods = {x['financial_year']: x['id'] for x in ask('')}, {}

    def table(y, q):                                             # q: 0 Jan-Mar, 1 Apr-Jun, ...
        fy, name = f'April {y-(q == 0)} - March {y+(q != 0)}', f'{LONG[3*q]} - {LONG[3*q+2]} {y}'
        fid = years.get(fy)
        if fid is None:
            return name, {}, 0
        if fid not in periods:
            periods[fid] = {x['period']: x['id'] for x in (ask(f'&fyId={fid}') or {}).get('periods', [])}
        if name not in periods[fid]:
            return name, {}, 0
        data, out = ask(f'&fyId={fid}&periodId={periods[fid][name]}'), defaultdict(float)
        for house in data:
            for s in house.get('schemes') or []:
                v = (s.get('AverageAumForTheMonth') or {}).get('ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas') or 0
                out[scheme_key(s['SchemeNAVName'])] += v/100      # lakh -> crore
        return name, dict(out), len(data)
    y, q = end.year, (end.month-1)//3
    for back in range(3):
        name, got, houses = table(y, q)
        if houses >= COMPLETE:
            return got, name
        y, q = y-(q == 0), (q-1) % 4
    raise Unavailable('AMFI has no scheme sizes for this quarter')


# --------------------------------------------------------------------------------------------------- month-end portfolios
def of_month(url, end):
    """Is this the full month-end portfolio of that month?"""
    name = unquote(urlsplit(url).path.rsplit('/', 1)[-1]).lower()
    if not re.search(r'month|scheme portfolio details', name) or not re.search(r'portfolio', name) or re.search(r'fortnight|half|debt|overlap|weekly', name):
        return False
    mon, yy = MONTHS[end.month-1], f'{end:%y}'
    return bool(re.search(rf'{mon}[a-z]*[\W_]*(?:\d{{1,2}}(?:st|nd|rd|th)?[\W_]+)?(?:20{yy}|{yy}(?!\d))', name) or re.search(rf'{end.day}[\W_]?{end.month:02d}[\W_]?(?:20)?{yy}(?!\d)', name))


def links(house, get=fetch):
    page = HOUSES[house]
    text = html.unescape(get(page).decode('utf-8', 'replace')).replace('\\/', '/')
    found = re.findall(r'''["'(]([^"'<>\\]+?\.(?:xlsx|xls|zip)(?:\?[^"'<>\\]*)?)["')\\]''' if house != 'Motilal Oswal' else r'"path"\s*:\s*"([^"]+\.(?:xlsx|xls|zip))"', text, re.I)
    return list(dict.fromkeys(urljoin(page, u.strip()) for u in found))


def _books(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = z.namelist()
    return [raw] if 'xl/workbook.xml' in names else [z.read(n) for n in names if n.lower().endswith(('.xlsx', '.xls')) and z.getinfo(n).file_size < LIMIT]


def title(rows):
    """The scheme a sheet belongs to, from its first lines."""
    for r in rows[:14]:
        for x in r:
            if not isinstance(x, str) or len(x) > 400 or not re.search(r'(?i)\b(fund|etf|fof|bees|plan)\b', x):
                continue
            t = ' '.join(x.split())
            t = re.sub(r'(?i)^.*?(portfolio statement of|scheme name ?:)\s*', '', t)
            t = re.sub(r'^[A-Z]{2}\d{2}-', '', t)
            t = re.sub(r'(?i)\s*\b(as on|for the month|for (?:%s))\b.*$' % '|'.join(LONG), '', t)
            t = re.split(r'\s*\((?!formerly|erstwhile)', t, flags=re.I)[0].strip(' -')
            if re.search(r'(?i)mutual fund$|^\(|registration|investment manager|asset management|^back to|scheme code|^index$', t) or len(t) < 6:
                continue
            return t[:120]
    return None


def holdings(rows):
    """[(ISIN, shares, value in lakh rupees)] of a sheet."""
    out = []
    for r in rows:
        i = next((k for k, x in enumerate(r) if isinstance(x, str) and ANY.match(x.strip())), None)
        if i is None:
            continue
        nums = [x for x in r[i+1:] if isinstance(x, float)]
        if len(nums) >= 2 and nums[1] > 0:
            out.append((r[i].strip(), nums[0], nums[1]))
    return out


def schemes(raw):
    """Yield (scheme, holdings) of a month-end file; nothing when it is an old binary workbook."""
    try:
        books = _books(raw)
    except zipfile.BadZipFile:
        return
    for book in books:
        try:
            for name, rows in X.sheets(book):
                h = holdings(rows)
                t = title(rows) if h else None
                if t:
                    yield t, h
        except X.Unreadable:
            continue


# ------------------------------------------------------------------------------------------------------------ the book
def build(end, get=fetch, houses=None, listed=None):
    """Everything about one month end: weights and money by index, the chosen holdings of the active funds, the prices in the files.
    listed: another month for the list of index funds (the study: AMFI's list begins in December 2023)."""
    follow = followers(listed or end, get)
    size, period = sizes(end, get)
    money, count, label = defaultdict(float), defaultdict(int), {}
    for k, (name, bench) in follow.items():
        i = index_key(bench)
        if shares_index(i) and not re.search(r'(?i)\bfof\b|fund of fund', name):
            money[i] += size.get(k, 0.)
            count[i] += 1
            label.setdefault(i, index_name(bench))

    def load(house):
        try:
            hit = [u for u in links(house, get) if of_month(u, end)]
            return house, [schemes(get(u)) for u in hit[:1]], None if hit else 'no file for this month yet'
        except (Unavailable, X.Unreadable, zipfile.BadZipFile, OSError, ValueError) as exc:
            return house, [], str(exc)[:120]
    weights, active, price, read, missing = {}, [], defaultdict(list), [], {}
    with ThreadPoolExecutor(3) as pool:
        for house, files, problem in pool.map(load, houses or HOUSES):
            n = 0
            for f in files:
                for name, held in f:
                    n += 1
                    whole = sum(v for _, _, v in held)
                    own = [(i[:7], q, v) for i, q, v in held if SHARE.match(i)]
                    for i, q, v in own:
                        if q > 0:
                            price[i].append(v*1e5/q)
                    k = scheme_key(name)
                    if k in follow:
                        i = index_key(follow[k][1])
                        if i in money and own and sum(v for *_, v in own) > .8*whole and len(own) > len(weights.get(i, ())):
                            w = defaultdict(float)
                            for c, _, v in own:
                                w[c] += v/whole
                            weights[i] = {c: round(x, 7) for c, x in w.items()}
                    elif own and not PASSIVE.search(name) and not HEDGED.search(name) and sum(v for *_, v in own) > .5*whole:
                        h = defaultdict(lambda: [0., 0.])
                        for c, q, v in own:
                            h[c][0] += q
                            h[c][1] += v
                        active.append(dict(house=house, name=name, crore=round(whole/100, 1), holds={c: [round(q), round(v/100, 2), round(100*v/whole, 2)] for c, (q, v) in h.items()}))
            if n:
                read.append(house)
            else:
                missing[house] = problem or 'an old file format that is not read'
    if not weights:
        raise Unavailable('No month-end portfolio could be read: '+'; '.join(f'{h}: {p}' for h, p in missing.items()))
    return dict(version=VERSION, month=str(end), sizes_of=period, read=read, missing=missing, indices={i: dict(name=label[i], crore=round(money[i], 1), funds=count[i]) for i in money},
                covered=round(100*sum(money[i] for i in weights)/max(sum(money.values()), 1), 1), weights=weights, active=active,
                price={c: round(median(p), 2) for c, p in price.items()})


def index_part(book, issuer):
    """(rows, crore): what index funds hold of a company, index by index, the largest first."""
    rows = []
    for i, w in book['weights'].items():
        if w.get(issuer):
            x = book['indices'][i]
            rows.append(dict(key=i, name=x['name'], funds=x['funds'], weight=round(100*w[issuer], 2), crore=round(w[issuer]*x['crore'], 2), momentum=momentum_index(i)))
    rows.sort(key=lambda r: -r['crore'])
    return rows, round(sum(r['crore'] for r in rows), 2)


def chosen(book, issuer, before=None):
    """The active funds that hold a company, the largest position first, with what changed since the month before."""
    old = {(s['house'], scheme_key(s['name'])): s['holds'].get(issuer) for s in (before or {}).get('active', [])}
    rows, left = [], []
    for s in book['active']:
        k, h = (s['house'], scheme_key(s['name'])), s['holds'].get(issuer)
        was = old.get(k)
        if h:
            move = None if k not in old else 'NEW' if not was else 'MORE' if h[0] > 1.02*was[0] else 'LESS' if h[0] < .98*was[0] else 'SAME'
            rows.append(dict(house=s['house'], name=s['name'], pct=h[2], crore=h[1], shares=h[0], move=move))
        elif was:
            left.append(dict(house=s['house'], name=s['name'], pct=was[2], crore=was[1]))
    return sorted(rows, key=lambda r: -r['pct']), left, len(book['active'])


class Books:
    """One file a month under fundamentals/funds, made once; a month is read from the 11th of the next one (the funds have ten days to publish)."""
    def __init__(self, home, get=fetch):
        self.home, self.get, self._memory = home, get, {}

    def _path(self, end):
        p = self.home/'funds'/f'{end:%Y-%m}.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @staticmethod
    def newest(today):
        """The last month whose portfolios should be out."""
        y, m = (today.year, today.month) if today.day >= 11 else ((today-timedelta(days=today.day)).year, (today-timedelta(days=today.day)).month)
        return date(y, m, 1)-timedelta(days=1)

    def have(self, end):
        key = f'{end:%Y-%m}'
        if key not in self._memory:
            try:
                d = json.loads(self._path(end).read_text('utf-8'))
                if d.get('version') != VERSION:
                    return None
                self._memory[key] = d
            except (OSError, ValueError):
                return None
        return self._memory[key]

    def make(self, end, today=None):
        """Builds a month that is missing; a month with a house missing is read again after two days while the houses still publish it."""
        got = self.have(end)
        if got and not (got['missing'] and today and (today-end).days <= 45 and (today-date.fromisoformat(got['made'])).days >= 2):
            return got
        try:
            d = dict(build(end, self.get), made=str(today or date.today()))
        except Unavailable:
            if got:
                return got
            raise
        if got and len(d['read']) < len(got['read']):
            d = dict(got, made=d['made'])
        path = self._path(end)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, separators=(',', ':'), ensure_ascii=False), 'utf-8')
        files.swap(tmp, path)
        self._memory[f'{end:%Y-%m}'] = d
        return d
