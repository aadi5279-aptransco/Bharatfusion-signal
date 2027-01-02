"""Company statements from Screener's public company page (one page a report, the same source the FII holdings check
uses; robots.txt allows /company/ pages). Consolidated figures first; the standalone page when a company has none.

Read: the headline ratios, the business description, sector and industry, ten-plus years of profit and loss, balance
sheet, cash flow and ratios, twelve quarters, quarterly and yearly shareholding, the compounded growth ranges, and the
peer table. Every number stays as published; nothing is filled in.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

SECTIONS = ('quarters', 'profit-loss', 'balance-sheet', 'cash-flow', 'ratios', 'shareholding', 'peers')
PEER_COLUMNS = (('CMP', 'price'), ('P/E', 'pe'), ('Mar Cap', 'mcap'), ('Div Yld', 'dividend_yield'), ('NP Qtr', 'profit_q'),
                ('Qtr Profit Var', 'profit_q_growth'), ('Sales Qtr', 'sales_q'), ('Qtr Sales Var', 'sales_q_growth'), ('ROCE', 'roce'))


def number(text):
    """'9,30,047' -> 930047.0, '+8%' -> 8.0, '' or 'xx' -> None."""
    s = str(text or '').replace(',', '').replace('%', '').replace('₹', '').replace('Cr.', '').strip()
    if s.startswith('+'):
        s = s[1:]
    try:
        return float(s)
    except ValueError:
        return None


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.section = None
        self.tables = {}
        self.row = self.cell = None
        self.links = None
        self.li = None
        self.top, self.in_top = [], False
        self.about, self.in_about, self.about_depth = [], False, 0
        self.markets, self.market = [], None
        self.nse = set()
        self.h1, self.in_h1 = [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'section' and a.get('id'):
            self.section = a['id']
        if tag == 'ul' and a.get('id') == 'top-ratios':
            self.in_top = True
        if tag == 'li' and self.in_top:
            self.li = []
        if tag == 'div' and 'about' in (a.get('class') or '').split() and not self.about:
            self.in_about, self.about_depth = True, 0
        if self.in_about and tag == 'div':
            self.about_depth += 1
        if tag == 'h1' and not self.h1:
            self.in_h1 = True
        if tag == 'a':
            href = a.get('href') or ''
            u = urlparse(href)
            if u.hostname in ('www.nseindia.com', 'nseindia.com'):
                self.nse.update(parse_qs(u.query).get('symbol', []))
            if href.startswith('/market/'):
                self.market = []
            if self.cell is not None and href.startswith('/company/'):
                self.links.append([href, []])
        if tag == 'tr':
            self.row, self.links = [], []
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        for target in (self.cell, self.li, self.market):
            if target is not None:
                target.append(data)
        if self.cell is not None and self.links and len(self.links[-1][1]) < 1 and data.strip():
            self.links[-1][1].append(data.strip())
        if self.in_about:
            self.about.append(data)
        if self.in_h1:
            self.h1.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            link = next((x for x in self.links if re.match(r'^/company/[^/]+/(consolidated/)?$', x[0]) and x[1] and x[1][0] != 'Source'), None)
            self.tables.setdefault(self.section, []).append((self.row, link[0] if link else None, link[1][0] if link and link[1] else None))
            self.row = None
        elif tag == 'li' and self.li is not None:
            self.top.append(' '.join(''.join(self.li).split()))
            self.li = None
        elif tag == 'ul' and self.in_top:
            self.in_top = False
        elif tag == 'a' and self.market is not None:
            self.markets.append(' '.join(''.join(self.market).split()))
            self.market = None
        elif tag == 'div' and self.in_about:
            self.about_depth -= 1
            if self.about_depth <= 0:
                self.in_about = False
        elif tag == 'h1':
            self.in_h1 = False


def _table(rows):
    """Year table -> (column labels, {row name: [numbers]}). Row names lose the trailing ' +'."""
    head = next((r for r, _, _ in rows if r and r[0] == '' and len(r) > 2), None)
    if not head:
        return [], {}
    cols = head[1:]
    out = {}
    for r, _, _ in rows:
        if r is head or not r or not r[0] or len(r) != len(head):
            continue
        name = re.sub(r'\s*\+$', '', r[0]).strip()
        if name not in out:
            out[name] = [number(x) for x in r[1:]]
    return cols, out


def _ranges(rows):
    """'Compounded Sales Growth' 10 / 5 / 3 years / TTM rows of the profit and loss section."""
    out, title = {}, None
    for r, _, _ in rows:
        if len(r) == 1 and r[0]:
            title = r[0]
            out[title] = {}
        elif title and len(r) == 2 and r[0].endswith(':'):
            out[title][r[0][:-1]] = number(r[1])
    return out


def _peers(rows):
    head = next((r for r, _, _ in rows if r and len(r) > 8), None)
    if not head:
        return []
    cols = {}
    for k, h in enumerate(head):
        h = re.sub(r'^Rs\.(Cr\.)?\s*', '', h)
        for word, key in PEER_COLUMNS:
            if key not in cols and h.startswith(word) and not (word == 'Sales Qtr' and h.startswith('Qtr Sales')):
                cols[key] = k
    out = []
    for r, href, name in rows:
        if r is head or not href or len(r) != len(head):
            continue
        m = re.match(r'/company/([^/]+)/', href)
        out.append(dict(symbol=m.group(1) if m else None, name=name or r[0][:40], **{k: number(r[i]) for k, i in cols.items()}))
    return out


def parse(raw, symbol):
    """The company page -> statements. Raises ValueError when the page is not this NSE share's."""
    if not isinstance(raw, bytes) or len(raw) > 3_000_000:
        raise ValueError('Company page too large')
    p = Page()
    p.feed(raw.decode('utf-8-sig', errors='replace'))
    if symbol not in p.nse:
        raise ValueError('The company page did not confirm the NSE symbol ' + symbol)
    top = {}
    for item in p.top:
        m = re.match(r'(.+?)\s+₹?\s*([-\d,.]+)(?:\s*/\s*([-\d,.]+))?', item.replace('₹ ', '₹'))
        if m:
            key = m.group(1).strip()
            top[key] = number(m.group(2))
            if m.group(3):
                top[key+' low'] = number(m.group(3))
    out = dict(symbol=symbol, name=' '.join(''.join(p.h1).split()) or symbol, about=' '.join(''.join(p.about).split())[:1500],
               sector=p.markets[0] if p.markets else None, industry=p.markets[-1] if len(p.markets) > 1 else None, top=top)
    for sec in SECTIONS[:5]:
        cols, rows = _table(p.tables.get(sec, []))
        out[sec.replace('-', '_')] = dict(columns=cols, rows=rows)
    out['growth'] = _ranges(p.tables.get('profit-loss', []))
    shp = p.tables.get('shareholding', [])
    split = [i for i, (r, _, _) in enumerate(shp) if r and r[0] == '' and len(r) > 2]
    q = shp[:split[1]] if len(split) > 1 else shp
    y = shp[split[1]:] if len(split) > 1 else []
    out['shareholding'] = dict(zip(('columns', 'rows'), _table(q)))
    out['shareholding_yearly'] = dict(zip(('columns', 'rows'), _table(y)))
    out['peers'] = _peers(p.tables.get('peers', []))
    head = next((r for r, _, _ in p.tables.get('peers', []) if r and len(r) > 8), None)
    out['peer_group'] = head[0] if head else out['industry']
    return out


def has_statements(d):
    return len(d.get('profit_loss', {}).get('columns') or []) >= 3


def fetch(symbol, opener=urlopen):
    """(page bytes, url) for the consolidated page, or the standalone page when the consolidated one has no statements."""
    last = None
    for tail in ('consolidated/', ''):
        url = 'https://www.screener.in/company/'+quote(symbol, safe='')+'/'+tail
        try:
            with opener(Request(url, headers={'User-Agent': 'BharatSignalResearch/1.0', 'Accept': 'text/html'}), timeout=15) as r:
                final = urlparse(r.geturl())
                if final.hostname != 'www.screener.in' or not final.path.startswith('/company/'):
                    raise PermissionError('The source asked for a sign-in; no sign-in is attempted.')
                raw = r.read(3_000_001)
        except HTTPError as exc:
            if exc.code == 404:
                raise ValueError(f'No company page for {symbol}') from exc
            if exc.code in (401, 403, 429):
                raise PermissionError('The source refused or rate-limited the request. Try again later.') from exc
            raise ValueError(f'Company page unavailable (HTTP {exc.code})') from exc
        except (URLError, TimeoutError, OSError) as exc:
            if isinstance(exc, PermissionError):
                raise
            raise ValueError('Company source unavailable or timed out') from exc
        d = parse(raw, symbol)
        if has_statements(d):
            return d, url
        last = d
    if last is None:
        raise ValueError('No statements found')
    return last, url
