"""The Fundamental Analysis tab: build, save and list reports, and run the optional AI write-up in the background."""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from insights.config import IST
from insights.alpha import nse_evidence as NSE
from insights.fundamentals import analysis as A, catalysts as CA, economy as E, filings as FI, fund_book as FB, layout, owners as O, prices as P, screener as S, writer as W
from insights.fundamentals.provenance import Ledger
from insights.fundamentals.scorecard import scorecard
from insights.smart_money import actions, engine
from insights.smart_money.splits import split_ratio

SYMBOL = re.compile(r'^[A-Z0-9][A-Z0-9&_-]{0,19}$')
VERSION_ID = re.compile(r'^\d{8}-\d{6}$')
HEADLINE = (('price', 'Price', 'rupees'), ('rating', 'Company rating', 'text'), ('industry_rating', 'Industry trend', 'text'),
            ('quality', 'Quality score', 'num'), ('intrinsic', 'Fair value', 'rupees'), ('upside', 'Fair value against the price', 'pct'),
            ('expected_return', 'Model estimate of the next year', 'pct'), ('conviction', 'Conviction', 'text'),
            ('weighted', 'Probability-weighted fair value', 'rupees'))


def clean(symbol):
    s = str(symbol or '').strip().upper().replace(' ', '')
    if not SYMBOL.match(s):
        raise ValueError('Enter an NSE symbol such as TCS or HDFCBANK.')
    return s


# Found by the Phase 11 live check: the statements source has a page for the NIFTY index itself, and a report was made
# for it as if it were a company. Indices and commodities are refused here; any page without statements is refused below.
NOT_COMPANIES = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX', 'CRUDEOIL', 'NIFTYIT', 'NIFTYNEXT50',
                 'INDIAVIX', 'GOLD', 'SILVER', 'NATURALGAS'}


def _nse_quote(symbol):
    """NSE's classification of a share (the AI dashboard's reader of NSE's quote data)."""
    from insights.ai_dashboard import universe
    return universe.quote(symbol)


class Fundamentals:
    def __init__(self, root, broker, fetch=S.fetch, events_fetch=NSE.download, economy_source=None, quote_source=None, filings_fetch=FI.read, funds_fetch=FB.fetch):
        self.root, self.broker, self.fetch, self.events_fetch = Path(root), broker, fetch, events_fetch
        self.economy_source = economy_source or (lambda day: E.gather(day))
        self.quote_source = quote_source or _nse_quote
        self.home = self.root/'fundamentals'
        self._lock = threading.Lock()
        self._ai = {}
        self._prices = {}                      # Daily candles kept for the day, shared by reports.
        self.filings, self.funds = FI.Filings(self.home, filings_fetch), FB.Books(self.home, funds_fetch)
        self._funds_worker, self._funds_wait, self.funds_note = None, None, None

    def _path(self, *parts):
        p = self.home.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def statements(self, symbol, now, refresh=False, max_age=0):
        """The company page, read at most once a day per share (or every max_age days) unless refresh is asked."""
        path = self._path('pages', f'{symbol}.json')
        if path.exists() and not refresh:
            try:
                d = json.loads(path.read_text('utf-8'))
                if d.get('day') == str(now.date()) or (max_age and (now.date()-datetime.fromisoformat(d['day']).date()).days < max_age):
                    return dict(d['statements'], retrieved=d['day']), d['url']
            except (OSError, ValueError, KeyError):
                pass
        st, url = self.fetch(symbol)
        path.write_text(json.dumps(dict(day=str(now.date()), url=url, statements=st), ensure_ascii=False), 'utf-8')
        return dict(st, retrieved=str(now.date())), url

    def catalysts(self, symbol, st, now, refresh=False):
        """Step 7 from the exchange's filings, read at most once a day per company."""
        path = self._path('events', f'{symbol}.json')
        if path.exists() and not refresh:
            try:
                d = json.loads(path.read_text('utf-8'))
                if d.get('retrieved') == str(now.date()) and d.get('status') != 'UNAVAILABLE':
                    return d
            except (OSError, ValueError):
                pass
        cols = [c for c in (st.get('quarters') or {}).get('columns') or [] if c != 'TTM']
        d = CA.gather(symbol, now.date(), cols[-1] if cols else None, self.events_fetch)
        path.write_text(json.dumps(d, ensure_ascii=False), 'utf-8')
        return d

    def economy(self, now, refresh=False):
        """Steps 1-2's economy figures, read at most once a day for every report; a source that does not answer keeps the
        last figure it gave, with that figure's own date."""
        path = self._path('economy.json')
        old = None
        if path.exists():
            try:
                old = json.loads(path.read_text('utf-8'))
                if old.get('retrieved') == str(now.date()) and old.get('status') == 'READ' and not refresh:
                    return old
            except (OSError, ValueError):
                old = None
        d = E.carry(self.economy_source(now.date()), old)
        path.write_text(json.dumps(d, ensure_ascii=False), 'utf-8')
        return d

    def classification(self, symbol, now, refresh=False):
        """NSE's classification and sector P/E of the company, read once a day; else the NIFTY 500 list's industry."""
        path = self._path('sector', f'{symbol}.json')
        if path.exists() and not refresh:
            try:
                d = json.loads(path.read_text('utf-8'))
                if d.get('retrieved') == str(now.date()):
                    return d
            except (OSError, ValueError):
                pass
        d = None
        try:
            q = self.quote_source(symbol) or {}
            if q.get('sector') or q.get('macro'):
                d = {k: q.get(k) for k in ('macro', 'sector', 'industry', 'basic', 'pe', 'sector_pe')}
                d.update(source='NSE quote data (secInfo)', url=f'https://www.nseindia.com/get-quotes/equity?symbol={symbol}')
        except Exception:
            d = None
        if d is None:
            try:
                import csv
                import io
                raw = json.loads((self.root/'nifty500_constituents.json').read_text('utf-8'))['csv']
                row = next((x for x in csv.DictReader(io.StringIO(raw)) if x.get('Symbol') == symbol), None)
                d = dict(sector=row['Industry'], source='NSE NIFTY 500 list (industry column)', url=None) if row else \
                    dict(source='not available: NSE did not answer and the company is not in the NIFTY 500 list', url=None)
            except (OSError, ValueError, KeyError):
                d = dict(source='not available: NSE did not answer', url=None)
        d['retrieved'] = str(now.date())
        path.write_text(json.dumps(d, ensure_ascii=False), 'utf-8')
        return d

    def peers(self, st, symbol):
        """Screener's peers, else the same NSE industry in the NIFTY 500 list."""
        out = [p['symbol'] for p in st.get('peers') or [] if p.get('symbol') and p['symbol'] != symbol]
        if len(out) >= 3:
            return out
        try:
            import csv
            import io
            raw = json.loads((self.root/'nifty500_constituents.json').read_text('utf-8'))['csv']
            rows = list(csv.DictReader(io.StringIO(raw)))
            industry = next((r['Industry'] for r in rows if r['Symbol'] == symbol), None)
            out += [r['Symbol'] for r in rows if industry and r['Industry'] == industry and r['Symbol'] != symbol and r['Symbol'] not in out]
        except (OSError, ValueError, KeyError):
            pass
        return out

    def analyse(self, symbol, now=None, refresh=False, assumptions=None, save=True, max_age=0):
        now = now or datetime.now(IST)
        symbol = clean(symbol)
        if symbol in NOT_COMPANIES:
            raise ValueError(f'{symbol} is an index or a commodity, not a company: there is no fundamental report for it. '
                             'Its technical analysis works as usual.')
        st, url = self.statements(symbol, now, refresh, max_age)
        if not ((st.get('profit_loss') or {}).get('rows') and (st.get('profit_loss') or {}).get('columns')):
            raise ValueError(f"{st.get('name') or symbol} has no company statements on its page (an index, a fund or an ETF?): "
                             'the fundamental report is for companies only.')
        today = str(now.date())
        self._prices = {k: v for k, v in self._prices.items() if k.endswith(today)}
        ids = engine.ids(self.root)
        notes = []
        try:
            company, peers, nifty, notes = P.load(self.broker, ids, symbol, self.peers(st, symbol), now, cache=self._prices)
            returns, rk = P.table(company, peers, nifty), P.risk(company, nifty)
            pub = (st.get('growth') or {}).get('Stock Price CAGR', {})
            for y, key in ((1, '1 Year'), (5, '5 Years')):
                mine, theirs = returns[y]['company'].get('cagr'), pub.get(key)
                if A._f(mine) and A._f(theirs) and abs(mine-theirs) > 3:
                    notes.append(f'{y}-year price CAGR: {mine}% from Dhan candles against {theirs}% published by the statements source '
                                 '(different end dates or an unadjusted corporate action).')
        except Exception as exc:
            returns, rk = {}, {}
            notes.append(f'Prices from Dhan unavailable ({exc}); returns are left out and the published price is used.')
        r = A.report(st, dict(returns=returns, risk=rk, notes=notes), assumptions, now)
        r.update(source=url, built=now.isoformat(timespec='seconds'), assumptions=assumptions or {}, method=A.__doc__, scorecard=scorecard(r))
        r['catalysts'] = self.catalysts(symbol, st, now, refresh)
        r['economy'] = self.economy(now, refresh)
        r['sector_view'] = E.sector(symbol, self.classification(symbol, now, refresh), r['economy'])
        ledger = Ledger(r)
        r['sections'] = layout.build(r, ledger)
        r['figures'] = ledger.records_list()
        r['version'] = now.strftime('%Y%m%d-%H%M%S')
        if not save:
            return r
        body = json.dumps(r, ensure_ascii=False, default=str)
        self._path('reports', symbol, f"{r['version']}.json").write_text(body, 'utf-8')     # every report is kept
        self._path('reports', f'{symbol}.json').write_text(body, 'utf-8')                   # the newest, as before
        self._journal(r)
        ai = self._ai_text(symbol)
        if ai:
            r['ai'] = ai
        return r

    def _journal(self, r):
        path = self._path('journal.json')
        with self._lock:
            try:
                rows = json.loads(path.read_text('utf-8'))
            except (OSError, ValueError):
                rows = []
            rows = [x for x in rows if not (x['symbol'] == r['symbol'] and x['day'] == r['asof'])]
            cv = r.get('conviction') or {}
            rows.append(dict(symbol=r['symbol'], name=r['name'], day=r['asof'], price=r['price'], rating=r['rating'],
                             industry=r['industry_rating'], quality=r['quality'], intrinsic=r['valuation'].get('intrinsic'),
                             expected=r['expected_return'], conviction=cv.get('level'), conviction_score=cv.get('score'),
                             weighted=(r.get('scenarios') or {}).get('weighted')))
            path.write_text(json.dumps(rows[-500:], ensure_ascii=False), 'utf-8')

    def saved(self):
        """Saved reports, newest first, with the price change since each report from the evening price table."""
        try:
            rows = json.loads(self._path('journal.json').read_text('utf-8'))
        except (OSError, ValueError):
            return dict(rows=[])
        latest, then, asof = {}, {}, None
        try:
            with np.load(self.root/'smart_money'/'panel.npz', allow_pickle=False) as z:
                symbols, close, days = z['symbols'].astype(str), z['close'], z['days'].astype(str)
                asof, where = str(days[-1]), {s: j for j, s in enumerate(symbols)}
                latest = {s: float(c) for s, c in zip(symbols, close[-1]) if np.isfinite(c)}
                for x in rows:                         # That day's close on today's scale, to see a split since the report.
                    k = int(np.searchsorted(days, str(x.get('day')), side='right'))-1
                    if x['symbol'] in where and k >= 0 and np.isfinite(close[k, where[x['symbol']]]):
                        then[x['symbol'], x.get('day')] = float(close[k, where[x['symbol']]])
        except (OSError, KeyError, ValueError):
            pass
        for x in rows:
            now = latest.get(x['symbol'])
            scale = 1.
            if x.get('price') and (x['symbol'], x.get('day')) in then:
                gap = then[x['symbol'], x.get('day')]/x['price']
                scale = actions.today(self.root/'smart_money', x['day'], asof).get(x['symbol']) or split_ratio(gap)
            x['since'] = round(100*(now/(x['price']*scale)-1), 1) if now and x.get('price') else None
            x['close'] = now
        return dict(rows=list(reversed(rows)), asof=asof)

    def report(self, symbol):
        symbol = clean(symbol)
        path = self._path('reports', f'{symbol}.json')
        if not path.exists():
            return None
        r = json.loads(path.read_text('utf-8'))
        ai = self._ai_text(symbol)
        if ai:
            r['ai'] = ai
        r['ai_state'] = self._ai.get(symbol)
        return r

    # -------------------------------------------------------------------------------------- who holds it, and why (owners.py)
    def months(self, today, quarter=None):
        """The fund books the hold check needs: the two newest months, the last filing's quarter and the quarter a year before it."""
        new = self.funds.newest(today)
        q = quarter or O.quarter_end_before(new)
        return dict(latest=new, before=new.replace(day=1)-timedelta(days=1), quarter=q, year=FB.month_end(q.year-1, q.month))

    def read_funds(self, today, want=None):
        """Starts making the missing books in the background; True while they are being made."""
        want = want or self.months(today)
        need = [e for e in dict.fromkeys(want.values()) if not self.funds.have(e) or (self.funds.have(e)['missing'] and (today-e).days <= 45)]
        now = datetime.now(IST)
        with self._lock:
            if self._funds_worker is not None and self._funds_worker.is_alive():
                return True
            if not [e for e in need if not self.funds.have(e)] and not need or (self._funds_wait and now < self._funds_wait):
                return False

            def work():
                for end in need:
                    try:
                        self.funds.make(end, today)
                        self.funds_note = None
                    except (FB.Unavailable, OSError, ValueError, KeyError) as exc:      # asked again in an hour: these pages do not change by the minute
                        self.funds_note = f'The fund pages could not be read ({exc}); the next try is in an hour.' if isinstance(exc, FB.Unavailable) else 'The fund pages have changed and could not be read.'
                        self._funds_wait = datetime.now(IST)+timedelta(hours=1)
                        return
            self._funds_worker = threading.Thread(target=work, name='fa-funds', daemon=True)
            self._funds_worker.start()
        return any(not self.funds.have(e) for e in need)

    def hold_check(self, symbol, now=None, traded=None, dma200=None):
        """Who holds the share and why, the three questions, and whether the figures support holding it. Needs a saved report."""
        now = now or datetime.now(IST)
        r = self.report(symbol)
        if not r:
            raise ValueError('Make the report first.')
        symbol, today = r['symbol'], now.date()
        try:
            filed = self.filings.get(symbol, today)
        except FI.SourceError as exc:
            return dict(symbol=symbol, status='UNAVAILABLE', reason=f'The shareholding filing could not be read: {exc}')
        if not filed:
            return dict(symbol=symbol, status='UNAVAILABLE', reason='NSE has no quarterly shareholding filing of this company that can be read.')
        want = self.months(today, date.fromisoformat(filed[0]['quarter']))
        reading = self.read_funds(today, want)
        out = O.check(r, filed, traded=traded, dma200=dma200, **{k: self.funds.have(e) for k, e in want.items()})
        out.update(status='READING' if reading and filed[0].get('issuer') and (out['index'] is None or 'month' not in out) else 'OK', note=self.funds_note, built=now.isoformat(timespec='seconds'), price=r.get('price'), report=r.get('asof'))
        self._hold_journal(out, today)
        return out

    def _hold_journal(self, o, today):
        """One line a share and day, so that the check can be tested on what came after it."""
        if o['status'] != 'OK':
            return
        path = self._path('hold_journal.json')
        with self._lock:
            try:
                rows = json.loads(path.read_text('utf-8'))
            except (OSError, ValueError):
                rows = []
            rows = [x for x in rows if (x['symbol'], x['day']) != (o['symbol'], str(today))]
            rows.append(dict(symbol=o['symbol'], day=str(today), price=o['price'], decision=o['decision'], group=o['group'], index=o['index'], active=o['active'], on=[s['key'] for s in o['signs'] if s['on']]))
            path.write_text(json.dumps(rows[-5000:]), 'utf-8')

    # ---------------------------------------------------------------------------------------------------- versions
    def versions(self, symbol):
        """Every saved report of a company, newest first, with its headline figures."""
        symbol = clean(symbol)
        folder = self.home/'reports'/symbol
        out = []
        for p in sorted(folder.glob('*.json'), reverse=True) if folder.exists() else []:
            if not VERSION_ID.match(p.stem):
                continue
            try:
                r = json.loads(p.read_text('utf-8'))
            except (OSError, ValueError):
                continue
            v = r.get('valuation') or {}
            out.append(dict(id=p.stem, built=r.get('built'), price=r.get('price'), rating=r.get('rating'), industry_rating=r.get('industry_rating'),
                            quality=r.get('quality'), intrinsic=v.get('intrinsic'), upside=v.get('upside'), figures=len(r.get('figures') or []),
                            conviction=(r.get('conviction') or {}).get('level')))
        return dict(symbol=symbol, versions=out)

    def version(self, symbol, vid):
        symbol = clean(symbol)
        if not VERSION_ID.match(str(vid or '')):
            raise ValueError('A version looks like 20261219-101500.')
        p = self.home/'reports'/symbol/f'{vid}.json'
        if not p.exists():
            raise ValueError(f'No saved report {vid} for {symbol}.')
        return json.loads(p.read_text('utf-8'))

    def compare(self, symbol, a, b):
        """What changed from version a to version b: the headline, then every figure whose value changed."""
        ra, rb = self.version(symbol, a), self.version(symbol, b)

        def head(r, key):
            if key == 'conviction':
                return (r.get('conviction') or {}).get('level')
            if key == 'weighted':
                return (r.get('scenarios') or {}).get('weighted')
            return (r.get('valuation') or {}).get(key) if key in ('intrinsic', 'upside') else r.get(key)
        headline = []
        for key, label, kind in HEADLINE:
            x, y = head(ra, key), head(rb, key)
            if x != y:
                headline.append(dict(key=key, label=label, before=x, after=y, kind=kind,
                                     change=round(y-x, 2) if isinstance(x, (int, float)) and isinstance(y, (int, float)) else None))
        fa = {f['key']: f for f in ra.get('figures') or []}
        fb = {f['key']: f for f in rb.get('figures') or []}
        figures = []
        for key in [k for k in fb if k in fa]:
            x, y = fa[key].get('value'), fb[key].get('value')
            same = x == y or (isinstance(x, (int, float)) and isinstance(y, (int, float)) and abs(x-y) < 1e-9)
            if not same:
                figures.append(dict(key=key, label=fb[key]['label'], unit=fb[key].get('unit'), type=fb[key].get('type'), before=x, after=y,
                                    period_before=fa[key].get('period'), period_after=fb[key].get('period'),
                                    change=round(y-x, 4) if isinstance(x, (int, float)) and isinstance(y, (int, float)) else None))
        return dict(symbol=clean(symbol), a=dict(id=a, built=ra.get('built')), b=dict(id=b, built=rb.get('built')), headline=headline,
                    figures=figures, added=[fb[k]['label'] for k in fb if k not in fa], removed=[fa[k]['label'] for k in fa if k not in fb],
                    note=('Figures from the company page change when the company publishes new results; prices change every day; '
                          'model figures follow both. A changed period means a newer year or quarter was used.'))

    def _ai_file(self, symbol):
        return self._path('ai', f'{symbol}.json')

    def _ai_text(self, symbol):
        """The saved write-up, or None: not written yet, or being written at this moment."""
        try:
            return json.loads(self._ai_file(symbol).read_text('utf-8'))
        except (OSError, ValueError):
            return None

    def start_ai(self, symbol, client=None):
        symbol = clean(symbol)
        r = self.report(symbol)
        if not r:
            raise ValueError('Make the report first.')
        with self._lock:
            if (self._ai.get(symbol) or {}).get('state') == 'RUNNING':
                return self._ai[symbol]
            self._ai[symbol] = dict(state='RUNNING', started=datetime.now(IST).isoformat(timespec='seconds'))

        def run():
            try:
                got = W.write(r, client)
                got.update(day=r['asof'], price=r['price'], written=datetime.now(IST).isoformat(timespec='seconds'))
                self._ai_file(symbol).write_text(json.dumps(got, ensure_ascii=False), 'utf-8')
                state = dict(state='DONE')
            except RuntimeError as exc:
                state = dict(state='FAILED', error=str(exc))
            except Exception as exc:
                state = dict(state='FAILED', error=f'The AI write-up failed: {type(exc).__name__}.')
            with self._lock:
                self._ai[symbol] = state
        threading.Thread(target=run, name=f'fa-ai-{symbol}', daemon=True).start()
        return self._ai[symbol]
