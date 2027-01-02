"""Combined technical and fundamental assessment of one NSE company (continuation spec, Phase 9).

Two separate decision outputs, never merged into one signal:
  TRADING SIGNALS       intraday, swing and positional, exactly as the Technical Analysis tab gives them
                        (insights/technical). Fundamentals add a note, never a change: good fundamentals do not rescue a
                        failed technical set-up, weak ones do not cancel a valid one (it is a trade, not an investment).
  INVESTMENT DECISION   BUY / WAIT / HOLD / SELL for a long-term holding, from the fundamental report
                        (insights/fundamentals) with the technical analysis used only for timing, the entry zone
                        (validated support) and the stop (technical invalidation). A bullish chart never overrides a
                        SELL or a serious financial or governance concern.

Inputs are the saved fundamental report and the Technical Analysis result; nothing is fetched or estimated here
beyond what those two engines published. Rules written 19 Dec 2026, not back-tested: past fundamentals as they were
known at the time are not available, so every assessment is kept in a journal to be checked against the price later.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from insights.config import IST

QUALITY = ((70, 'STRONG'), (50, 'AVERAGE'), (0, 'WEAK'))
RETRY_AFTER = 300                  # seconds before a technical analysis that failed (Dhan unreadable) is tried again
UNDER, OVER = 15.0, -20.0          # the fundamental rating's own bands: a 15% margin of safety, 20% over fair value
HORIZON = {'intraday': 'INTRADAY (the same session)', 'swing': 'SWING (days to a few weeks)',
           'positional': 'POSITIONAL (weeks to months)', 'investment': 'LONG-TERM (a year and more)'}
STRUCTURE = {'Accumulation': 'ACCUMULATION', 'Distribution': 'DISTRIBUTION', 'Markup': 'MARKUP', 'Markdown': 'MARKDOWN',
             'Pullback': 'PULLBACK', 'Sideways': 'RANGE'}

# The serious concerns that stop a BUY whatever the chart shows (spec: "do not allow a temporary bullish chart pattern
# to override serious financial or governance concerns"). Governance from published data is limited to promoter selling;
# auditor remarks, related-party deals and litigation need the filings or the AI write-up.
SERIOUS = (
    ('cash', 'Profits are not turning into cash: operating cash flow {v:.2f} times net profit over 5 years (below 0.5).'),
    ('debt', 'High debt that profits barely cover: debt {de:.2f} times equity, interest covered {ic:.1f} times.'),
    ('piotroski', 'Weak financial health: Piotroski score {v} of 9 (3 or less).'),
    ('promoters', 'Promoters sold {v:.1f} points of the company in a year: a governance warning.'),
    ('shrinking', 'Profit shrank {v:.1f}% a year over 3 years.'),
    ('quality', 'Quality score {v} of 100 (below 40).'),
)
RULES = [
    'Company quality: STRONG from 70/100, AVERAGE from 50, WEAK below (the fundamental report\'s quality score).',
    'Valuation: UNDERVALUED when the fair value is 15% or more above today\'s price, OVERVALUED when 20% or more below it '
    '(the bands of the company rating).',
    'Serious concerns (any one stops a BUY): cash conversion below 0.5; debt above 1.5 times equity with interest cover below 2; '
    'Piotroski 3 or less; promoters selling 5 points or more in a year; profit shrinking more than 10% a year over 3 years; '
    'quality below 40.',
    'Investment: SELL when the company rating is SELL; WAIT when a serious concern stands; BUY when the rating is BUY and the '
    'technical outlook is bullish or the price is inside the validated support zone; WAIT for the turn when the rating is '
    'BUY but the technical outlook is bearish, or sideways with the price outside the zone; HOLD when the rating is HOLD.',
    'Entry zone: the positional (weekly) buy plan\'s zone, else the daily pullback or buy zone of the Technical Analysis; '
    'stop loss: that zone\'s invalidation. No zone, no entry zone: nothing is made up.',
    'Trading signals are the Technical Analysis plans unchanged; fundamentals only add a note.',
]


def _f(x):
    return isinstance(x, (int, float)) and x == x


def _money(x):
    return '—' if not _f(x) else (f'₹{x:,.2f}' if abs(x) < 1000 else f'₹{x:,.0f}')


def serious_concerns(fund):
    m, sh = fund.get('metrics') or {}, fund.get('shareholding') or {}
    out = []
    cc, de, ic, pio = m.get('cash_conversion'), m.get('debt_equity'), m.get('interest_cover'), m.get('piotroski')
    if not m.get('financial'):
        if _f(cc) and cc < .5:
            out.append(dict(key='cash', text=SERIOUS[0][1].format(v=cc), figures=['m:cash_conversion']))
        if _f(de) and _f(ic) and de > 1.5 and ic < 2:
            out.append(dict(key='debt', text=SERIOUS[1][1].format(de=de, ic=ic), figures=['m:debt_equity', 'm:interest_cover']))
        if _f(pio) and pio <= 3:
            out.append(dict(key='piotroski', text=SERIOUS[2][1].format(v=int(pio)), figures=['m:piotroski']))
    ch = sh.get('promoters_change4q')
    if _f(ch) and ch <= -5:
        out.append(dict(key='promoters', text=SERIOUS[3][1].format(v=abs(ch)), figures=['sh:promoters_change4q']))
    p3 = m.get('profit_cagr3')
    if _f(p3) and p3 < -10:
        out.append(dict(key='shrinking', text=SERIOUS[4][1].format(v=abs(p3)), figures=['m:profit_cagr3']))
    q = fund.get('quality')
    if _f(q) and q < 40:
        out.append(dict(key='quality', text=SERIOUS[5][1].format(v=q), figures=['r:quality']))
    return out


def fundamental_side(fund, price):
    if not fund:
        return dict(available=False, reason='No fundamental report for this company yet: make one in Fundamental Analysis.')
    m, val = fund.get('metrics') or {}, fund.get('valuation') or {}
    q = fund.get('quality')
    quality = next(w for floor, w in QUALITY if (q or 0) >= floor) if _f(q) else 'DATA INSUFFICIENT'
    # financial strength from the same flags the report's risks and strengths use
    if m.get('financial'):
        roe = m.get('roe_avg5') or m.get('roe')
        fs = 'STRONG' if _f(roe) and roe >= 15 else 'WEAK' if _f(roe) and roe < 10 else 'ADEQUATE' if _f(roe) else 'DATA INSUFFICIENT'
        fs_why = f'A lender is judged by its return on equity, not its debt: ROE {roe:.1f}% (5-year average).' if _f(roe) else 'No return on equity.'
    else:
        de, ic, cc, pio = m.get('debt_equity'), m.get('interest_cover'), m.get('cash_conversion'), m.get('piotroski')
        weak = sum([_f(de) and de > 1, _f(ic) and ic < 3, _f(cc) and cc < .7, _f(pio) and pio <= 3])
        good = sum([_f(de) and de < .1, _f(ic) and ic > 10, _f(cc) and cc >= .9, _f(pio) and pio >= 7])
        fs = 'WEAK' if weak >= 2 else 'STRONG' if weak == 0 and good >= 2 else 'ADEQUATE'
        fs_why = (f"Debt {de:.2f} times equity, " if _f(de) else '') + (f"interest covered {ic:.1f} times, " if _f(ic) else '') + \
                 (f"cash conversion {cc:.2f}, " if _f(cc) else '') + (f"Piotroski {int(pio)}/9." if _f(pio) else '')
    s5, p5, p3 = m.get('sales_cagr5'), m.get('profit_cagr5'), m.get('profit_cagr3')
    growth = ('WEAK' if (_f(p3) and p3 < 0) or (_f(s5) and s5 < 5) else 'STRONG' if _f(s5) and _f(p5) and s5 >= 12 and p5 >= 12 else
              'MODERATE' if _f(s5) or _f(p5) else 'DATA INSUFFICIENT')
    growth_why = ', '.join(x for x in ((f'sales {s5:+.1f}% a year over 5 years' if _f(s5) else ''), (f'profit {p5:+.1f}% a year over 5 years' if _f(p5) else ''),
                                       (f'{p3:+.1f}% a year over 3 years' if _f(p3) else '')) if x)
    iv = val.get('intrinsic')
    at = price if _f(price) else fund.get('price')
    up = round(100*(iv/at-1), 1) if _f(iv) and _f(at) and at > 0 else val.get('upside')
    valuation = 'DATA INSUFFICIENT' if not _f(up) else 'UNDERVALUED' if up >= UNDER else 'OVERVALUED' if up <= OVER else 'FAIRLY VALUED'
    serious = serious_concerns(fund)
    risks = fund.get('risks') or []
    risk = 'HIGH' if serious or len(risks) >= 4 else 'MODERATE' if len(risks) >= 2 else 'LOW'
    sc = fund.get('scenarios') or {}
    rating = fund.get('rating')
    return dict(available=True, asof=fund.get('asof'), version=fund.get('version'), price_then=fund.get('price'),
                quality=dict(level=quality, score=q), financial_strength=dict(level=fs, why=fs_why.strip(', ')),
                growth=dict(level=growth, why=growth_why), industry=dict(outlook={'BUY': 'BULLISH', 'SELL': 'BEARISH'}.get(fund.get('industry_rating'), 'NEUTRAL'),
                                                                        rating=fund.get('industry_rating')),
                intrinsic=dict(value=iv, bear=((sc.get('cases') or {}).get('bear') or {}).get('intrinsic'),
                               bull=((sc.get('cases') or {}).get('bull') or {}).get('intrinsic'), weighted=sc.get('weighted'),
                               buy_below=round(iv/1.15, 2) if _f(iv) else None),
                valuation=dict(level=valuation, upside=up, at_price=at), risk=dict(level=risk, flags=risks), serious=serious,
                rating=rating, rating_why=fund.get('rating_why'), outlook={'BUY': 'BULLISH', 'SELL': 'BEARISH'}.get(rating, 'NEUTRAL'),
                conviction=(fund.get('conviction') or {}).get('level'))


def _zone_of(plan):
    z = (plan or {}).get('zone') or {}
    return dict(low=z.get('low'), high=z.get('high'), stop=plan.get('stop'), entry=plan.get('entry'), name=z.get('name'),
                source=f"{plan['style']} plan ({plan.get('status', '').lower()})") if _f(z.get('low')) and _f(z.get('high')) else None


def technical_side(tech):
    if not tech:
        return dict(available=False, reason='No technical analysis yet.')
    ov, ph, dec = tech.get('overview') or {}, tech.get('phase') or {}, tech.get('decision') or {}
    word = str(ov.get('direction') or 'Unknown')
    outlook = 'DATA INSUFFICIENT' if word == 'Unknown' else word.upper()
    group = ph.get('group')
    structure = STRUCTURE.get(group, 'DATA INSUFFICIENT') if group else 'DATA INSUFFICIENT'
    if dec.get('classification') in ('Breakout', 'Breakdown'):
        structure = dec['classification'].upper()
    plans = {p['style']: p for p in tech.get('plans') or [] if p.get('style')}
    # entry zone for an investment: validated support, weekly plan first
    entry, why_entry = None, None
    pos = plans.get('positional')
    if pos and pos.get('side') == 1 and pos.get('status') in ('Confirmed', 'Developing', 'Watchlist'):
        entry = _zone_of(pos)
    zones = tech.get('zones') or {}
    if not entry:
        for name in ('Bullish pullback zone', 'Buy zone'):
            z = zones.get(name)
            if z and z.get('side') == 1 and _f(z.get('low')) and _f(z.get('high')):
                entry = dict(low=z['low'], high=z['high'], stop=z.get('stop'), entry=z.get('entry'), name=name,
                             source=f'daily {name.lower()}', inside=bool(z.get('inside')), points=z.get('points'))
                break
    price = ov.get('price')
    if entry:
        entry['inside'] = bool(entry.get('inside')) or (_f(price) and entry['low'] <= price <= entry['high'])
        why_entry = f"{entry['source']}: {_money(entry['low'])}–{_money(entry['high'])}, stop {_money(entry.get('stop'))}"
    kl = dec.get('key_levels') or {}
    divs = tech.get('divergences') or []
    return dict(available=True, built=tech.get('built'), session=ov.get('session'), price=price, outlook=outlook, direction_why=ov.get('direction_why') or [],
                structure=structure, phase=ph.get('phase'), phase_evidence=(ph.get('evidence') or [])[:3], confirm=ph.get('confirm'),
                invalidation=ph.get('invalidation'), decision=dec.get('primary'), zone_now=dec.get('zone'),
                support=dict(immediate=kl.get('immediate_support'), major=kl.get('major_support')),
                resistance=dict(immediate=kl.get('immediate_resistance'), major=kl.get('major_resistance')),
                divergences=[f"{d.get('tf')} {d.get('kind') or d.get('type') or ''}".strip() for d in divs[-3:]],
                entry_zone=entry, entry_why=why_entry, plans=plans, tested=tech.get('tested') or {})


def trading_signals(tech_side, fund_side):
    if not tech_side.get('available'):
        return []
    weak = fund_side.get('available') and (fund_side.get('rating') == 'SELL' or fund_side.get('serious'))
    strong = fund_side.get('available') and fund_side.get('rating') == 'BUY' and not fund_side.get('serious')
    out = []
    for style in ('intraday', 'swing', 'positional'):
        p = tech_side['plans'].get(style)
        if not p:
            out.append(dict(style=style, signal='DATA INSUFFICIENT', horizon=HORIZON[style], why='No plan for this style.'))
            continue
        st, d = p.get('status'), str(p.get('direction') or '')
        signal = (f'{d.upper()} ({st.lower()})' if st in ('Confirmed', 'Developing') else 'WAIT (planned at its zone)' if st == 'Watchlist' else 'NO TRADE')
        note = None
        if st == 'No trade':
            note = 'Fundamentals do not change a failed technical set-up.'
        elif d == 'Buy' and weak:
            note = 'Fundamentals are weak: a trade only, never an investment; keep the stop.'
        elif d == 'Sell' and strong:
            note = 'Fundamentals are strong: a short against a quality company, keep it short-term.'
        tested = (tech_side.get('tested') or {}).get(style) or {}
        out.append(dict(style=style, signal=signal, status=st, direction=d, horizon=HORIZON[style], entry=p.get('entry'), stop=p.get('stop'),
                        targets=[t.get('price') for t in p.get('targets') or []], why=p.get('reason') or p.get('how'), note=note,
                        tested=tested.get('label'), watch_only=tested.get('watch_only', True)))
    return out


def investment(tech_side, fund_side):
    why, rule = [], None
    if not fund_side.get('available'):
        return dict(decision='DATA INSUFFICIENT', horizon=HORIZON['investment'], why=[fund_side.get('reason')], rule='No fundamental report.')
    rating, serious = fund_side.get('rating'), fund_side.get('serious') or []
    t_ok = tech_side.get('available')
    outlook = tech_side.get('outlook', '') if t_ok else ''
    entry = tech_side.get('entry_zone') if t_ok else None
    bullish_chart = 'BULLISH' in outlook
    if rating == 'SELL':
        decision, rule = 'SELL', 'The company rating is SELL.'
        why.append(f"Fundamentals: {fund_side.get('rating_why')}")
        if bullish_chart:
            why.append('The chart is bullish, but a temporary bullish chart does not override the fundamental SELL.')
    elif serious:
        decision, rule = 'WAIT', 'A serious financial or governance concern stands.'
        why += [c['text'] for c in serious]
        why.append('Do not add until it clears; if you hold the share, review it.' + (' The bullish chart does not override this.' if bullish_chart else ''))
    elif rating == 'BUY':
        why.append(f"Fundamentals: {fund_side.get('rating_why')}")
        if not t_ok:
            decision, rule = 'WAIT', 'BUY on fundamentals, but the timing could not be checked.'
            why.append('Open Technical Analysis for the entry zone and stop before buying.')
        elif bullish_chart or (entry and entry.get('inside')):
            decision, rule = 'BUY', 'BUY on fundamentals with the technical outlook or the support zone behind it.'
            why.append(f"Technical: {outlook.lower()} outlook" + (', price inside the support zone.' if entry and entry.get('inside') else '.'))
        elif 'BEARISH' in outlook:
            decision, rule = 'WAIT', 'BUY on fundamentals, but the technical outlook is bearish: wait for the turn.'
            why.append(f"Technical: {outlook.lower()} outlook; " + (f"accumulate only in the zone {_money(entry['low'])}–{_money(entry['high'])} once it turns."
                                                                 if entry else 'no validated support zone yet.'))
        else:
            decision, rule = 'WAIT', 'BUY on fundamentals; sideways chart with the price outside the support zone.'
            why.append(f"Technical: sideways; buy in the zone {_money(entry['low'])}–{_money(entry['high'])}." if entry else 'Technical: sideways and no validated support zone.')
    else:
        decision, rule = 'HOLD', 'The company rating is HOLD (fair value, no margin of safety).'
        why.append(f"Fundamentals: {fund_side.get('rating_why')}")
        bb = (fund_side.get('intrinsic') or {}).get('buy_below')
        if _f(bb):
            why.append(f'Keep it if you hold it; new money waits for {_money(bb)} or lower (a 15% margin of safety).')
        if 'BEARISH' in outlook and tech_side.get('support', {}).get('major'):
            why.append(f"Technical: {outlook.lower()}; a close below the major support {_money(tech_side['support']['major'])} would weaken the case.")
    band = (fund_side.get('valuation') or {}).get('level')
    implied = {'UNDERVALUED': 'BUY', 'OVERVALUED': 'SELL'}.get(band, 'HOLD')
    then, now_p = fund_side.get('price_then'), (fund_side.get('valuation') or {}).get('at_price')
    if _f(then) and _f(now_p) and then != now_p and band != 'DATA INSUFFICIENT' and implied != rating and not (implied == 'HOLD' and rating == 'BUY' and serious):
        why.append(f"At today's price {_money(now_p)} the fair-value gap reads {band.lower()}, but the report of {fund_side.get('asof')} was rated at "
                   f"{_money(then)}: make a new fundamental report before acting.")
    stop = entry.get('stop') if entry else None
    return dict(decision=decision, horizon=HORIZON['investment'], rule=rule, why=why,
                entry_zone=[entry['low'], entry['high']] if entry else None, entry_source=entry.get('source') if entry else None,
                stop_loss=stop, stop_why='Technical invalidation: a close beyond it breaks the support the zone rests on.' if _f(stop) else None,
                conviction=fund_side.get('conviction'))


def assess(tech, fund, now=None, symbol=None):
    now = now or datetime.now(IST)
    t = technical_side(tech)
    price = t.get('price') if t.get('available') else (fund or {}).get('price')
    f = fundamental_side(fund, price)
    trades = trading_signals(t, f)
    inv = investment(t, f)
    sym = symbol or (tech or {}).get('symbol') or (fund or {}).get('symbol')
    lines = []
    if f.get('available'):
        lines += [('COMPANY QUALITY', f"{f['quality']['level']}" + (f" ({f['quality']['score']}/100)" if _f(f['quality']['score']) else '')),
                  ('FUNDAMENTAL OUTLOOK', f"{f['outlook']} (company rating {f['rating']}, industry {f['industry']['rating']})"),
                  ('FINANCIAL STRENGTH', f['financial_strength']['level']), ('GROWTH PROSPECTS', f['growth']['level']),
                  ('VALUATION', f"{f['valuation']['level']}" + (f" (fair value {_money(f['intrinsic']['value'])}, {f['valuation']['upside']:+.1f}% from {_money(f['valuation']['at_price'])})"
                                                               if _f(f['intrinsic']['value']) and _f(f['valuation']['upside']) else '')),
                  ('RISK', f['risk']['level'])]
    else:
        lines.append(('FUNDAMENTALS', 'DATA INSUFFICIENT: ' + f['reason']))
    if t.get('available'):
        same = str(t.get('phase') or '').upper() in (t['structure'], '')
        lines += [('TECHNICAL OUTLOOK', t['outlook']), ('MARKET STRUCTURE', t['structure'] + ('' if same else f" ({t['phase']})"))]
    else:
        lines.append(('TECHNICALS', 'DATA INSUFFICIENT: ' + t['reason']))
    lines += [('ENTRY ZONE', f"{_money(inv['entry_zone'][0])}–{_money(inv['entry_zone'][1])} ({inv['entry_source']})" if inv.get('entry_zone') else
               'DATA INSUFFICIENT: no validated support zone'),
              ('STOP LOSS', _money(inv['stop_loss']) + ' (technical invalidation)' if _f(inv.get('stop_loss')) else 'DATA INSUFFICIENT'),
              ('INVESTMENT DECISION', inv['decision']), ('TIME HORIZON', inv['horizon'])]
    return dict(symbol=sym, name=(fund or {}).get('name') or (tech or {}).get('name'), built=now.astimezone(IST).isoformat(timespec='seconds'),
                price=price, summary=[dict(label=a, value=b) for a, b in lines], fundamental=f, technical={k: v for k, v in t.items() if k != 'plans'},
                trading=trades, investment=inv, rules=RULES,
                tested=('Not back-tested: past fundamentals as they were known at the time are not available. The technical plans carry their own '
                        'back-test result; each combined assessment is kept in a journal to be checked against the price later.'),
                note='Research from published figures and completed candles, not investment advice. No orders are placed.')


class Combined:
    """Builds the combined assessment from the two engines and keeps a journal of it."""

    def __init__(self, service):
        self.service = service
        self.home = Path(service.root)/'combined'
        self.lock = threading.Lock()
        self.jobs = {}
        self.failed = {}                                  # symbol -> (monotonic time, reason) of the last failed analysis

    def _saved_technical(self, symbol, now, today_only=True):
        p = Path(self.service.root)/'technical'/'reports'/f'{symbol}.json'
        try:
            r = json.loads(p.read_text('utf-8'))
        except (OSError, ValueError):
            return None
        return r if not today_only or str(r.get('built', ''))[:10] == now.date().isoformat() else None

    def _older(self, symbol, now, why):
        """The latest saved technical analysis of an earlier day, said as such, or nothing."""
        old = self._saved_technical(symbol, now, today_only=False)
        if old and self.usable(old):
            return old, f"Technical side from the analysis of {str(old.get('built', ''))[:16].replace('T', ' ')}: {why}"
        return None, f'No technical analysis: {why}'

    @staticmethod
    def usable(t):
        """A technical analysis that read candles (an empty one comes back when Dhan cannot be read)."""
        return bool(t and (t.get('timeframes') or (t.get('overview') or {}).get('available')))

    @staticmethod
    def _why_empty(t):
        missing = [v for v in ((t or {}).get('missing') or {}).values() if v and not str(v).startswith('built from')]
        return (missing[0] if missing else 'no candles could be read') + ' (tried again after 5 minutes).'

    def _technical(self, symbol, wait, now):
        saved = self._saved_technical(symbol, now)
        if saved and not self.usable(saved):
            saved = None
        if saved and not wait:
            return saved, None
        last = self.failed.get(symbol)
        if last and time.monotonic() - last[0] < RETRY_AFTER:
            return self._older(symbol, now, last[1])
        if wait:
            try:
                t = self.service.technical.analyse(symbol)
            except Exception as exc:
                why = (str(exc) if isinstance(exc, ValueError) else 'Dhan could not be read just now') + ' (tried again after 5 minutes).'
                self.failed[symbol] = (time.monotonic(), why)
                return self._older(symbol, now, why)
            if self.usable(t):
                self.failed.pop(symbol, None)
                return t, None
            why = self._why_empty(t)
            self.failed[symbol] = (time.monotonic(), why)
            return self._older(symbol, now, why)
        with self.lock:
            job = self.jobs.get(symbol)
            if not job or not job.is_alive():
                job = threading.Thread(target=self._run, args=(symbol,), daemon=True)
                self.jobs[symbol] = job
                job.start()
        return None, f'The technical analysis of {symbol} is being prepared (10 to 40 seconds); the next look will show it.'

    def _run(self, symbol):
        try:
            t = self.service.technical.analyse(symbol)
            if self.usable(t):
                self.failed.pop(symbol, None)
            else:
                self.failed[symbol] = (time.monotonic(), self._why_empty(t))
        except Exception as exc:
            self.failed[symbol] = (time.monotonic(), (str(exc) if isinstance(exc, ValueError) else 'Dhan could not be read just now')
                                   + ' (tried again after 5 minutes).')

    def view(self, symbol, make=False, wait=True, now=None):
        from insights.fundamentals.service import clean
        now = now or datetime.now(IST)
        sym = clean(symbol)
        fund = self.service.fundamentals.report(sym)
        if fund is None and make:
            fund = self.service.fundamentals.analyse(sym)
        tech, note = self._technical(sym, wait, now)
        out = assess(tech, fund, now, sym)
        if note and tech is None and 'being prepared' in note:
            out['technical']['reason'] = note
            out['preparing'] = True
        elif note and tech is None:
            out['technical']['reason'] = note
        elif note:
            out['technical']['stale'] = note
            out.setdefault('notes', []).append(note)
        self._save(out)
        return out

    def _save(self, r):
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            path = self.home/'journal.json'
            with self.lock:
                try:
                    rows = json.loads(path.read_text('utf-8'))
                except (OSError, ValueError):
                    rows = []
                day = r['built'][:10]
                rows = [x for x in rows if not (x['symbol'] == r['symbol'] and x['day'] == day)]
                rows.append(dict(symbol=r['symbol'], day=day, built=r['built'], price=r['price'], investment=r['investment']['decision'],
                                 trading={x['style']: x['signal'] for x in r['trading']},
                                 fundamental=(r['fundamental'] or {}).get('rating'), technical=(r['technical'] or {}).get('outlook')))
                path.write_text(json.dumps(rows[-500:], ensure_ascii=False), 'utf-8')
        except OSError:
            pass
