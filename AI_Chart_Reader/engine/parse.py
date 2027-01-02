"""Read the instrument, timeframe, site, legend prices and price-scale labels out of the text the extension sends.

Nothing here is guessed. A value that cannot be read stays None and the screen shows DATA INSUFFICIENT. Every value
says where it came from (symbol box, chart legend, page address, page title, chart labels) and whether it was
observed as text on the page or calculated from observed text.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from urllib.parse import unquote

INSUFFICIENT = 'DATA INSUFFICIENT'

BROKERS = (('kite.zerodha.com', 'Zerodha Kite'), ('zerodha.com', 'Zerodha'), ('dhan.co', 'Dhan'),
           ('angelone.in', 'Angel One'), ('angelbroking.com', 'Angel One'), ('upstox.com', 'Upstox'),
           ('groww.in', 'Groww'), ('fyers.in', 'Fyers'), ('tradingview.com', 'TradingView'))

# code: (display name, exchange of the index itself)
INDICES = {'NIFTY': ('NIFTY 50', 'NSE'), 'BANKNIFTY': ('BANK NIFTY', 'NSE'), 'FINNIFTY': ('FIN NIFTY', 'NSE'),
           'MIDCPNIFTY': ('MIDCAP SELECT NIFTY', 'NSE'), 'SENSEX': ('SENSEX', 'BSE'), 'BANKEX': ('BANKEX', 'BSE'),
           'INDIAVIX': ('INDIA VIX', 'NSE')}
INDEX_NAMES = {
    'NIFTY': 'NIFTY', 'NIFTY 50': 'NIFTY', 'NIFTY50': 'NIFTY', 'CNX NIFTY': 'NIFTY', 'NIFTY FIFTY': 'NIFTY',
    'BANKNIFTY': 'BANKNIFTY', 'BANK NIFTY': 'BANKNIFTY', 'NIFTY BANK': 'BANKNIFTY', 'NIFTYBANK': 'BANKNIFTY',
    'CNX BANK': 'BANKNIFTY',
    'FINNIFTY': 'FINNIFTY', 'FIN NIFTY': 'FINNIFTY', 'NIFTY FIN SERVICE': 'FINNIFTY', 'NIFTY FINSERVICE': 'FINNIFTY',
    'NIFTY FINANCIAL SERVICES': 'FINNIFTY', 'CNXFINANCE': 'FINNIFTY', 'NIFTY FINANCIAL': 'FINNIFTY',
    'MIDCPNIFTY': 'MIDCPNIFTY', 'NIFTY MID SELECT': 'MIDCPNIFTY', 'NIFTY MIDCAP SELECT': 'MIDCPNIFTY',
    'MIDCAP NIFTY': 'MIDCPNIFTY', 'NIFTY MIDSELECT': 'MIDCPNIFTY', 'MIDCAP SELECT': 'MIDCPNIFTY',
    'SENSEX': 'SENSEX', 'BSE SENSEX': 'SENSEX', 'S&P BSE SENSEX': 'SENSEX', 'BSE BANKEX': 'BANKEX', 'BANKEX': 'BANKEX',
    'INDIA VIX': 'INDIAVIX', 'INDIAVIX': 'INDIAVIX',
}
COMMODITIES = {'CRUDEOIL', 'CRUDEOILM', 'NATURALGAS', 'NATGASMINI', 'GOLD', 'GOLDM', 'GOLDMINI', 'GOLDPETAL',
               'GOLDGUINEA', 'GOLDTEN', 'SILVER', 'SILVERM', 'SILVERMIC', 'SILVERMINI', 'COPPER', 'ZINC', 'ZINCMINI',
               'ALUMINIUM', 'ALUMINI', 'LEAD', 'LEADMINI', 'NICKEL', 'COTTON', 'COTTONCNDY', 'MENTHAOIL'}
COMMODITY_NAMES = {'CRUDE OIL': 'CRUDEOIL', 'CRUDE OIL MINI': 'CRUDEOILM', 'NATURAL GAS': 'NATURALGAS',
                   'NATURAL GAS MINI': 'NATGASMINI', 'GOLD MINI': 'GOLDM', 'SILVER MINI': 'SILVERM',
                   'SILVER MICRO': 'SILVERMIC'}
EXCHANGES = {'NSE': 'NSE', 'BSE': 'BSE', 'NFO': 'NFO', 'BFO': 'BFO', 'MCX': 'MCX', 'CDS': 'CDS', 'NSE_EQ': 'NSE',
             'NSE_FNO': 'NFO', 'BSE_EQ': 'BSE', 'BSE_FNO': 'BFO', 'IDX_I': 'NSE', 'MCX_COMM': 'MCX', 'NSEIX': 'NSEIX'}
# Words that are on chart pages but are never a ticker.
NOT_TICKERS = {'KITE', 'ZERODHA', 'DHAN', 'GROWW', 'UPSTOX', 'FYERS', 'ANGEL', 'ANGELONE', 'TRADINGVIEW', 'CHART',
               'CHARTS', 'UNNAMED', 'UNTITLED', 'INDEX', 'INDICES', 'NSE', 'BSE', 'MCX', 'NFO', 'BFO', 'LIVE', 'TRADE',
               'WEB', 'HOME', 'WATCHLIST', 'MARKETS', 'STOCKS', 'OPTIONS', 'FUTURES', 'NEW', 'TAB', 'LOADING'}

MONTHS = ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC')
_MON = '|'.join(MONTHS)
_FUT = re.compile(rf'^(?P<u>[A-Z][A-Z0-9&\-]*?)(?P<yy>\d{{2}})(?P<mon>{_MON})FUT$')
_OPT_MONTHLY = re.compile(rf'^(?P<u>[A-Z][A-Z0-9&\-]*?)(?P<yy>\d{{2}})(?P<mon>{_MON})(?P<k>\d+(?:\.\d+)?)(?P<r>CE|PE)$')
_OPT_WEEKLY = re.compile(r'^(?P<u>[A-Z][A-Z&\-]*?)(?P<yy>\d{2})(?P<m>[1-9OND])(?P<dd>\d{2})(?P<k>\d+(?:\.\d+)?)(?P<r>CE|PE)$')
_CONTINUOUS = re.compile(r'^(?P<u>[A-Z][A-Z0-9&\-]*?)(?P<n>[1-3])!$')
_TICKER = re.compile(r'^[A-Z][A-Z0-9&\-]{0,19}$')
_TOKEN = re.compile(r'[A-Z][A-Z0-9&\-]*|\d+(?:\.\d+)?')
_PREFIX = re.compile(r'^(NSE_EQ|NSE_FNO|BSE_EQ|BSE_FNO|IDX_I|MCX_COMM|NSEIX|NSE|BSE|NFO|BFO|MCX|CDS)\s*[:\-]\s*')
_NUMBER = r'[\d,]+(?:\.\d+)?'
_WEEKLY_MONTH = {**{str(i): i for i in range(1, 10)}, 'O': 10, 'N': 11, 'D': 12}

SOURCE_RANK = {'symbol box': 0.9, 'interval button': 0.9, 'chart legend': 0.85, 'page address': 0.85, 'page title': 0.6,
               'chart labels': 0.6}


def clean(text, limit=200):
    if not isinstance(text, str):
        return ''
    text = text.replace('−', '-').replace(' ', ' ').replace('​', '')
    return re.sub(r'\s+', ' ', text).strip()[:limit]


def number(text):
    """'24,123.45' -> 24123.45, '-57.10' -> -57.1. None when it is not a plain number."""
    text = clean(text, 40).replace(',', '').replace(' ', '')
    if not re.fullmatch(r'[+\-]?\d+(?:\.\d+)?', text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def num(value):
    """Show a number exactly as read: 24123.45 stays 24123.45 (never rounded to fewer digits), 24000.0 shows 24000."""
    text = f'{value:.10f}'.rstrip('0').rstrip('.')
    return text if text not in ('', '-0') else '0'


def broker_for(host):
    host = (host or '').lower().split(':')[0].strip('.')
    for suffix, name in BROKERS:
        if host == suffix or host.endswith('.' + suffix):
            return name
    return None


# ---------------------------------------------------------------- timeframe

_UNITS = {'s': 's', 'sec': 's', 'second': 's', 'm': 'm', 'min': 'm', 'minute': 'm', 'h': 'h', 'hr': 'h', 'hour': 'h',
          'hourly': 'h', 'd': 'D', 'day': 'D', 'daily': 'D', 'w': 'W', 'wk': 'W', 'week': 'W', 'weekly': 'W',
          'mo': 'Mo', 'mon': 'Mo', 'month': 'Mo', 'monthly': 'Mo'}
_UNIT_MINUTES = {'s': 1 / 60, 'm': 1, 'h': 60, 'D': 1440, 'W': 7 * 1440, 'Mo': 30 * 1440}
_UNIT_WORD = {'s': 'second', 'm': 'minute', 'h': 'hour', 'D': 'day', 'W': 'week', 'Mo': 'month'}


def parse_timeframe(text, bare_number_is_minutes=True):
    """Canonical timeframe from the way chart sites write it.

    TradingView writes minutes as a bare number ('5', '60') or '5m', months as '1M' (capital M) and days/weeks as
    'D'/'1D'/'W'. Kite writes '5minute', ChartIQ '5 Min' or '1 Hour'. Capital M alone means month; small m means
    minute. Returns None when the text is not a timeframe.
    """
    s = clean(text, 30)
    if not s:
        return None
    m = re.fullmatch(r'(\d{1,4})', s)
    if m:
        return _canonical(int(m[1]), 'm') if bare_number_is_minutes else None
    m = re.fullmatch(r'(\d{0,4})\s*([SDWMH])', s)          # TradingView capital letters.
    if m:
        unit = {'S': 's', 'D': 'D', 'W': 'W', 'M': 'Mo', 'H': 'h'}[m[2]]
        return _canonical(int(m[1] or 1), unit)
    m = re.fullmatch(r'(\d{0,4})\s*([A-Za-z]+)', s)
    if m:
        word = m[2].lower()
        if len(word) > 3 and word.endswith('s'):
            word = word[:-1]
        unit = _UNITS.get(word)
        return _canonical(int(m[1] or 1), unit) if unit else None
    return None


def _canonical(n, unit):
    if n <= 0 or unit is None:
        return None
    if unit == 'm' and n >= 60 and n % 60 == 0:
        n, unit = n // 60, 'h'
    if unit == 'h' and n >= 24 and n % 24 == 0:
        n, unit = n // 24, 'D'
    minutes = n * _UNIT_MINUTES[unit]
    code = f'{n}{unit}'
    word = _UNIT_WORD[unit] + ('' if n == 1 else 's')
    return {'code': code, 'minutes': minutes, 'label': f'{n} {word}',
            'role': 'higher timeframe' if minutes >= 60 else 'execution timeframe'}


# ---------------------------------------------------------------- instrument

def _key(text):
    s = clean(text, 120).upper().replace('_', ' ')
    s = re.sub(r'\s+INDEX$', '', s)
    return s.strip()


def _result(kind, symbol, display, underlying=None, exchange=None, **extra):
    out = {'status': 'READ', 'kind': kind, 'symbol': symbol, 'display': display, 'underlying': underlying or symbol,
           'exchange': exchange}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _underlying(code):
    code = code.upper()
    if code in INDEX_NAMES:
        return INDEX_NAMES[code], 'index'
    if code in COMMODITY_NAMES:
        return COMMODITY_NAMES[code], 'commodity'
    if code in COMMODITIES:
        return code, 'commodity'
    return code, 'equity'


def _derivative_exchange(kind_of_underlying, code, exchange):
    if kind_of_underlying == 'commodity':
        return 'MCX'
    if code in ('SENSEX', 'BANKEX'):
        return 'BFO'
    return exchange if exchange in ('NFO', 'BFO') else 'NFO'


def _compact(s, exchange):
    m = _OPT_WEEKLY.match(s)
    if m:
        try:
            expiry = dt.date(2000 + int(m['yy']), _WEEKLY_MONTH[m['m']], int(m['dd']))
        except ValueError:
            expiry = None
        if expiry:
            return _option(m['u'], float(m['k']), m['r'], expiry.isoformat(), 'weekly', s, exchange)
    m = _OPT_MONTHLY.match(s)
    if m:
        return _option(m['u'], float(m['k']), m['r'], f"{m['mon']} 20{m['yy']}", 'monthly', s, exchange)
    m = _FUT.match(s)
    if m:
        return _future(m['u'], f"{m['mon']} 20{m['yy']}", s, exchange)
    m = _CONTINUOUS.match(s)
    if m:
        return _future(m['u'], 'nearest' if m['n'] == '1' else f"continuous #{m['n']}", s, exchange, continuous=True)
    return None


def _option(code, strike, right, expiry, cycle, symbol, exchange):
    under, kind = _underlying(code)
    if not strike or strike <= 0:
        return None
    strike_text = num(strike)
    return _result('commodity_option' if kind == 'commodity' else 'option', symbol,
                   f'{under} {strike_text} {right} ({expiry})', under, _derivative_exchange(kind, under, exchange),
                   strike=strike, right=right, expiry=expiry, expiry_cycle=cycle,
                   underlying_kind=kind)


def _future(code, expiry, symbol, exchange, continuous=False):
    under, kind = _underlying(code)
    return _result('commodity_future' if kind == 'commodity' else 'future', symbol,
                   f'{under} FUT ({expiry})', under, _derivative_exchange(kind, under, exchange), expiry=expiry,
                   continuous=True if continuous else None, underlying_kind=kind)


def _spaced(s, exchange):
    """'NIFTY 23 JAN 24000 CE', 'NIFTY 24000 CALL 23 Jan 26', 'CRUDEOIL 19 DEC FUT', 'BANK NIFTY 52000 PE'."""
    tokens = [t for t in _TOKEN.findall(s) if t not in ('ST', 'ND', 'RD', 'TH')]
    if len(tokens) < 2:
        return None
    rights = [i for i, t in enumerate(tokens) if t in ('CE', 'PE', 'CALL', 'PUT')]
    future = any(t in ('FUT', 'FUTURE', 'FUTURES') for t in tokens)
    if not rights and not future:
        return None
    first_number = next((i for i, t in enumerate(tokens) if t[0].isdigit() or t in MONTHS), len(tokens))
    head = tokens[:first_number]
    if rights:
        head = tokens[:min(first_number, rights[0])]
    if not head:
        return None
    code = ' '.join(head)
    if code not in INDEX_NAMES and code not in COMMODITY_NAMES:
        code = head[0]
    if not _TICKER.match(code.replace(' ', '')) or code in NOT_TICKERS:
        return None
    expiry = _expiry_text(tokens)
    if rights:
        r = rights[0]
        strike = None
        for j in (r - 1, r + 1):
            if 0 <= j < len(tokens) and tokens[j][0].isdigit() and not _is_date_part(tokens, j):
                strike = float(tokens[j])
                break
        if strike is None:
            return None
        right = {'CALL': 'CE', 'PUT': 'PE'}.get(tokens[r], tokens[r])
        return _option(code, strike, right, expiry or 'not shown', 'unknown', s, exchange)
    return _future(code, expiry or 'not shown', s, exchange)


def _is_date_part(tokens, j):
    near = tokens[max(0, j - 1):j] + tokens[j + 1:j + 2]
    return any(t in MONTHS for t in near) and float(tokens[j]) <= 31 or (
        j > 0 and tokens[j - 1] in MONTHS and len(tokens[j]) in (2, 4) and float(tokens[j]) >= 20 and float(tokens[j]) < 2100)


def _expiry_text(tokens):
    for i, t in enumerate(tokens):
        if t in MONTHS:
            parts = []
            if i > 0 and tokens[i - 1].isdigit() and int(tokens[i - 1]) <= 31:
                parts.append(tokens[i - 1])
            parts.append(t)
            if i + 1 < len(tokens) and tokens[i + 1].isdigit() and len(tokens[i + 1]) in (2, 4) and 20 <= int(tokens[i + 1]) < 2100:
                parts.append(tokens[i + 1])
            return ' '.join(parts)
    return None


def parse_instrument(text, source, exchange=None, strict_ticker=True):
    """One piece of page text -> instrument dict, or None when it holds no recognisable instrument."""
    raw = clean(text, 120)
    if not raw:
        return None
    s = raw.upper()
    m = _PREFIX.match(s)
    if m:
        exchange = EXCHANGES.get(m[1], m[1])
        s = s[m.end():].strip()
    s = s.strip(' -|·•')
    if not s:
        return None
    out = None
    key = _key(s)
    if key in INDEX_NAMES:
        code = INDEX_NAMES[key]
        display, home = INDICES[code]
        out = _result('index', code, display, code, home)
    elif key in COMMODITY_NAMES or key in COMMODITIES:
        code = COMMODITY_NAMES.get(key, key)
        out = _result('commodity', code, code, code, 'MCX')
    elif ' ' not in s:
        out = _compact(s, exchange)
        if out is None and _TICKER.match(s) and s not in NOT_TICKERS and any(c.isalpha() for c in s):
            if not strict_ticker or exchange in (None, 'NSE', 'BSE'):
                out = _result('equity', s, s, s, exchange or 'NSE')
    else:
        out = _spaced(s, exchange)
    if out is None:
        return None
    out.update(source=source, raw=raw, confidence=SOURCE_RANK.get(source, 0.5))
    return out


def parse_title(title):
    """Page titles: TradingView 'RELIANCE 1,234.50 ▲ +0.40% Unnamed', Kite 'NIFTY 50 24,123.45 | Kite'."""
    s = clean(title, 160)
    if not s:
        return None
    price = r'[+\-]?(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+)(?:\s|$)'      # 24,123.45 or 1234.50
    head = re.split(rf'\s(?={price})|\s(?=[+\-]?{_NUMBER}\s*(?:[▲▼△▽]|[+\-]|\())|\s[|–—]\s|\s-\s', s, maxsplit=1)[0]
    head = head.strip()
    found = parse_instrument(head, 'page title', strict_ticker=True)
    if found is None:
        return None
    if found['kind'] == 'equity' and not re.search(rf'^\S+\s+{_NUMBER}', s):
        return None          # A lone word in a title is only a ticker when a price follows it.
    return found


def parse_address(path, query):
    """Kite: /chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345. TradingView: ?symbol=NSE:NIFTY&interval=5."""
    found, timeframe = [], None
    query = query if isinstance(query, dict) else {}
    for name in ('symbol', 'tradingsymbol', 'tsym', 'sym', 'scrip'):
        value = query.get(name)
        if isinstance(value, str) and value:
            got = parse_instrument(unquote(value), 'page address', strict_ticker=False)
            if got:
                found.append(got)
                break
    for name in ('interval', 'resolution', 'tf', 'timeframe', 'period'):
        value = query.get(name)
        if isinstance(value, str) and value:
            timeframe = parse_timeframe(unquote(value))
            if timeframe:
                timeframe.update(source='page address', raw=f'{name}={clean(value, 20)}',
                                 confidence=SOURCE_RANK['page address'])
                break
    parts = [unquote(p) for p in (path or '').split('/') if p][:12]
    for i, part in enumerate(parts[:-1]):
        exchange = EXCHANGES.get(part.upper())
        if exchange:
            got = parse_instrument(parts[i + 1], 'page address', exchange=exchange, strict_ticker=False)
            if got:
                found.append(got)
            break
    return (found[0] if found else None), timeframe


# ---------------------------------------------------------------- chart legend

def parse_legend(line):
    """TradingView legend line: 'Nifty 50 Index · 1M · NSE  O24,123.45 H24,200.00 L24,050.10 C24,180.55 +57.10 (+0.24%)'."""
    s = clean(line, 300)
    out = {'name': None, 'timeframe': None, 'exchange': None, 'ohlc': None}
    if not s:
        return out
    ohlc_at = re.search(rf'O\s*{_NUMBER}\s*H\s*{_NUMBER}', s)
    title = s[:ohlc_at.start()] if ohlc_at else s
    parts = [p.strip() for p in re.split(r'\s*[·•∙]\s*', title) if p.strip()]
    if parts:
        out['name'] = parts[0]
    if len(parts) >= 2:
        out['timeframe'] = parse_timeframe(parts[1])
    if len(parts) >= 3:
        m = re.match(r'(NSE|BSE|NFO|BFO|MCX|CDS)', parts[2].upper())
        out['exchange'] = m[1] if m else None
    m = re.search(rf'O\s*({_NUMBER})\s*H\s*({_NUMBER})\s*L\s*({_NUMBER})\s*C\s*({_NUMBER})', s)
    if m:
        o, h, l, c = (number(x) for x in m.groups())
        if None not in (o, h, l, c) and l <= min(o, c) and h >= max(o, c) and l > 0:
            out['ohlc'] = {'open': o, 'high': h, 'low': l, 'close': c}
            ch = re.search(rf'([+\-]\s?{_NUMBER})\s*\(\s*([+\-]?\s?[\d.]+)\s*%\s*\)', s[m.end():])
            if ch:
                out['ohlc']['change'] = number(ch[1].replace(' ', ''))
                out['ohlc']['change_pct'] = number(ch[2].replace(' ', ''))
    return out


# ---------------------------------------------------------------- price scale

def price_scale(labels, region_w, region_h):
    """Labels the page writes as text on the right edge of the chart -> price per pixel (linear or log scale).

    Only for charts that draw their axis as page text (SVG/HTML charts). TradingView and most broker charts paint
    the axis as pixels, so this returns 'not in page text' and the picture reader (vision/) reads it with OCR.
    """
    points = []
    for item in labels if isinstance(labels, list) else []:
        if not isinstance(item, dict):
            continue
        value, x, y = number(item.get('text', '')), item.get('x'), item.get('y')
        if value is None or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        if region_w and x < 0.7 * region_w:
            continue
        if region_h and not (0 <= y <= region_h):
            continue
        points.append((float(y), value))
    unique = sorted({p[0]: p for p in points}.values())
    if len(unique) < 2:
        return {'status': 'not in page text', 'basis': 'unavailable',
                'note': 'This chart paints its price scale as pixels; the picture reading reads it with OCR.'}
    ys = [p[0] for p in unique]
    vs = [p[1] for p in unique]
    if any(b >= a for a, b in zip(vs, vs[1:])):
        return {'status': 'labels found but not in price order', 'basis': 'unavailable', 'labels': len(unique)}
    for kind, values in (('linear', vs), ('log', [math.log(v) for v in vs] if min(vs) > 0 else None)):
        if values is None:
            continue
        slope, intercept, worst = _fit(ys, values)
        span = max(values) - min(values)
        if span > 0 and worst <= 0.004 * span:
            def at(y):
                v = intercept + slope * y
                return round(math.exp(v) if kind == 'log' else v, 4)
            return {'status': 'READ', 'basis': 'calculated from page-text labels', 'scale': kind,
                    'labels': len(unique), 'top_price': at(0), 'bottom_price': at(region_h or ys[-1]),
                    'price_per_px': round(-slope, 6) if kind == 'linear' else None}
    return {'status': 'labels found but spacing is not linear or log', 'basis': 'unavailable', 'labels': len(unique)}


def _fit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    intercept = my - slope * mx
    worst = max(abs(intercept + slope * x - y) for x, y in zip(xs, ys))
    return slope, intercept, worst


# ---------------------------------------------------------------- everything together

def _pick(candidates):
    """First candidate in priority order; note when two readable sources disagree."""
    found = [c for c in candidates if c]
    if not found:
        return None, []
    best = found[0]
    ident = (lambda c: c.get('symbol')) if 'symbol' in best else (lambda c: c.get('code'))
    others = [c for c in found[1:] if ident(c) and ident(c) != ident(best)]
    notes = [f"{c['source']} shows {ident(c)}" for c in others]
    if notes:
        best = dict(best, confidence=round(best['confidence'] * 0.8, 2))
    return best, notes


DELAYED = re.compile(r'(\d{1,3})\s*(?:min|mins|minute|minutes)\b.{0,12}?\bdelay(?:ed)?\b'
                     r'|\bdelay(?:ed)?\b.{0,12}?(\d{1,3})\s*(?:min|mins|minute|minutes)\b|^(?:data\s+)?delayed(?:\s+data)?$', re.I)


def data_delay(texts):
    """The chart's own word that its data is late (TradingView without a real-time plan prints "15 min delayed"). Then
    the picture, its reading and the drawings are that far behind the market. None when the chart says nothing."""
    for t in [texts.get('delay_text')] + _list(texts.get('chart_texts')) + [texts.get('legend_line')]:
        t = clean(t, 80)
        m = DELAYED.search(t) if t and len(t) <= 80 else None
        if not m:
            continue
        minutes = int(m.group(1) or m.group(2)) if (m.group(1) or m.group(2)) else None
        late = f'{minutes} minutes' if minutes else 'some minutes'
        return {'status': 'DELAYED', 'minutes': minutes, 'text': t[:40], 'source': "the chart's own label",
                'note': f'The chart says its data is delayed ("{t[:40]}"): the picture, the reading and the drawings are {late} '
                        'behind the market. Use a real-time chart (your broker\'s, or a real-time plan) for live levels.'}
    return None


def analyse_meta(meta):
    """The whole parsed reading of one capture (or of one popup look at the page)."""
    meta = meta if isinstance(meta, dict) else {}
    page = meta.get('page') if isinstance(meta.get('page'), dict) else {}
    texts = meta.get('texts') if isinstance(meta.get('texts'), dict) else {}
    chart = meta.get('chart') if isinstance(meta.get('chart'), dict) else {}
    host = clean(page.get('host'), 100).lower()
    region = chart.get('region') if isinstance(chart.get('region'), dict) else {}
    rw, rh = region.get('w') or 0, region.get('h') or 0

    legend = parse_legend(texts.get('legend_line') or texts.get('legend_title'))
    address_instrument, address_tf = parse_address(page.get('path'), page.get('query'))

    instruments = [parse_instrument(texts.get('symbol_text'), 'symbol box', strict_ticker=False)]
    legend_name = parse_instrument(legend['name'], 'chart legend', exchange=legend['exchange'], strict_ticker=False) \
        if legend['name'] else None
    instruments += [legend_name, address_instrument, parse_title(page.get('title'))]
    instrument, instrument_notes = _pick(instruments)
    if instrument is None and legend['name'] and len(legend['name']) <= 80:
        instrument = {'status': 'NAME ONLY', 'kind': 'unknown', 'symbol': None, 'display': legend['name'],
                      'source': 'chart legend', 'raw': legend['name'], 'confidence': 0.4,
                      'note': 'The chart shows a company or index name but not its ticker.'}

    timeframes = []
    if texts.get('interval_text'):
        tf = parse_timeframe(texts['interval_text'])
        if tf:
            tf.update(source='interval button', raw=clean(texts['interval_text'], 20), confidence=0.9)
        timeframes.append(tf)
    if legend['timeframe']:
        timeframes.append(dict(legend['timeframe'], source='chart legend', raw=legend['name'] and clean(
            texts.get('legend_line') or texts.get('legend_title'), 60), confidence=0.85))
    timeframes.append(address_tf)
    labelled = {tf['code']: tf for tf in (_label_timeframe(t) for t in _list(texts.get('chart_texts'))) if tf}
    if len(labelled) == 1:
        timeframes.append(next(iter(labelled.values())))
    for tf in timeframes:
        if tf:
            tf['symbol'] = tf['code']          # _pick compares on this
    timeframe, timeframe_notes = _pick(timeframes)
    if timeframe:
        timeframe.pop('symbol', None)

    pointer = bool(meta.get('pointer_over_chart'))
    ohlc = legend['ohlc']
    if ohlc:
        ohlc = dict(ohlc, source='chart legend', basis='observed',
                    note=('values of the candle under the mouse pointer' if pointer else
                          'values of the latest candle as shown in the legend'))
    scale = price_scale(texts.get('axis_labels'), rw, rh)
    broker = broker_for(host)
    delay = data_delay(texts)

    symbol = instrument.get('symbol') if instrument else None
    key_name = symbol or (instrument or {}).get('display') or host or 'unknown'
    chart_key = re.sub(r'[^A-Za-z0-9&\-_. |]', '', f"{key_name}|{timeframe['code'] if timeframe else '?'}")[:90]

    fields = [
        _field('Site', broker or host or None, 'observed', 'page address'),
        _field('Instrument', instrument and instrument['display'], 'observed' if instrument else 'unavailable',
               instrument and instrument['source']),
        _field('Timeframe', timeframe and timeframe['label'], 'observed' if timeframe else 'unavailable',
               timeframe and timeframe['source']),
        _field('Chart area', f"{round(rw)}×{round(rh)} px" if rw and rh else None,
               'user-selected' if chart.get('method') == 'manual' else ('observed' if rw else 'unavailable'),
               chart.get('library')),
        _field('Price scale', _scale_text(scale), 'calculated' if scale['status'] == 'READ' else 'unavailable',
               'chart labels' if scale['status'] == 'READ' else 'not in page text: see the picture reading'),
        _field('Legend candle (O/H/L/C)', ohlc and ' / '.join(num(ohlc[k]) for k in ('open', 'high', 'low', 'close')),
               'observed' if ohlc else 'unavailable', 'chart legend' if ohlc else None),
        _field('Current price', None, 'unavailable', 'not in page text: see the picture reading'),
    ]
    if delay:
        fields.append(_field('Data delay', delay['text'], 'observed', delay['source']))
    return {
        'broker': {'name': broker, 'host': host or None, 'known_site': broker is not None},
        'instrument': instrument or {'status': INSUFFICIENT},
        'instrument_checks': instrument_notes,
        'timeframe': timeframe or {'status': INSUFFICIENT},
        'timeframe_checks': timeframe_notes,
        'legend_ohlc': ohlc,
        'price_scale': scale,
        'chart': {'library': chart.get('library'), 'method': chart.get('method'),
                  'includes_price_axis': chart.get('includes_axes'), 'region': region or None,
                  'confidence': chart.get('confidence')},
        'pointer_over_chart': pointer,
        'data_delay': delay,
        'extension_version': clean(meta.get('extension_version'), 20) or None,   # Chrome keeps an old one until Reload
        'chart_key': chart_key,
        'fields': fields,
    }


def _list(value):
    return value if isinstance(value, list) else []


def _label_timeframe(text):
    s = clean(text, 20)
    if not re.fullmatch(r'\d{1,3}\s*(min|mins|minute|minutes|hour|hours|hr|day|days|week|weeks|month|months|Min|Hour|Day|Week|Month|D|W|H)', s):
        return None
    tf = parse_timeframe(s)
    if tf:
        tf.update(source='chart labels', raw=s, confidence=0.6)
    return tf


def _scale_text(scale):
    if scale['status'] != 'READ':
        return None
    return f"{scale['scale']} scale, {num(scale['bottom_price'])} to {num(scale['top_price'])}"


def _field(name, value, basis, source):
    return {'name': name, 'value': value if value not in ('', None) else INSUFFICIENT if basis == 'unavailable' else value,
            'basis': basis, 'source': source}
