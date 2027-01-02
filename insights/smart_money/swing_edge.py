"""Swing setups inspired by swingedge.info's public descriptions, followed as trades: an extra list on the Swing Trades tab.

It is added on top of the existing lists and never changes them. Signals, trigger, stop, target and the 20-session time
exit are those of swing_edge_study.py, with the variant chosen there on EARLIER. Every setup lost money as a trade in that
test, so every row is marked weak and the panel is a watchlist; the trade guide says what the plan asks for as the price
moves (trade_guide.py).

  python -m insights.smart_money.swing_edge      writes swing_edge.json from the saved panel (no download)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

from insights.smart_money import actions, results as R
from insights.smart_money import swing_edge_study as W
from insights.smart_money.splits import split_today

NAMES = dict(coil='Coil (quietest range)', reclaim='20 EMA pullback-reclaim', rsacc='RS acceleration', mfi50='Money flow crosses 50',
             converge='Scanner convergence (3+ lists)')
RULES = dict(
    coil='Stage 2, RS 70+, within 8% of the 50-session high, 14-day ATR % in its quietest 10% of 120 sessions. Buy above the 10-session high; stop the 10-session low.',
    reclaim='Stage 2, RS 70+, rising 20 EMA, ran 1.5 ATR above it, then touched it and closed above it in the upper half of the day. Buy above that day\'s high; stop its low − 0.1 ATR.',
    rsacc='Stage 2, RS 80+ after rising 20+ points in 20 sessions, not more than 2 ATR above the 20 EMA. Buy above the day\'s high; stop 2 ATR under the close.',
    mfi50='Stage 2, RS 60+, 14-day money flow index crossed up through 50, close above the 20 EMA. Buy above the day\'s high; stop the 10-session low.',
    converge='On 3 or more lists the same day (near high, pullback, pocket pivot, RS line high, volume breakout, coil, reclaim, RS acceleration, money flow). Buy above the day\'s high; stop the 10-session low.')
FAIL_TEXT = dict(extended='extended: close more than 2.5 ATR above the 20 EMA', weak_close='closed in the lower third of the day',
                 distribution='3+ heavy-volume down days in 10 sessions', supply='52-week high 0–5% above the trigger',
                 market='average share below its 50-day average')
LOOK = W.WAIT+W.HOLD+12            # Sessions of listings that can still be waiting or in a trade.


def state_of(o, h, l, c, i, j, trigger, stop, k):
    """The tested rules applied to the candles after listing day i: WAITING, CANCELLED, GAPPED, EXPIRED, SKIP, IN TRADE,
    STOP, TARGET or TIME, with entry, exit and sessions left. Same rules as swing_edge_study.trade and walk."""
    n = len(c)
    if 100*(trigger-stop)/trigger > W.MAX_RISK:
        return dict(state='SKIP')                             # Buying higher only widens it: never a tested trade.
    e = entry = None
    for d in range(i+1, min(i+1+W.WAIT, n)):
        if not np.isfinite(o[d, j]):
            continue
        if l[d, j] <= stop and h[d, j] <= trigger:
            return dict(state='CANCELLED', at=d)
        if h[d, j] > trigger:
            if o[d, j] > trigger*(1+W.CHASE):
                return dict(state='GAPPED', at=d)
            e, entry = d, float(max(o[d, j], trigger))
            break
    if e is None:
        passed = n-1-i
        return dict(state='WAITING', left=W.WAIT-passed) if passed < W.WAIT else dict(state='EXPIRED')
    risk = 100*(entry-stop)/entry
    if not W.MIN_RISK <= risk <= W.MAX_RISK:
        return dict(state='SKIP', at=e, entry=entry)
    target = entry+k*(entry-stop) if k else None
    last = min(e+W.HOLD-1, n-1)
    out = dict(entry=round(entry, 2), entry_at=e, target=None if target is None else round(float(target), 2))
    for z in range(e, last+1):
        if not np.isfinite(l[z, j]):
            continue
        if l[z, j] <= stop:
            px = float(min(o[z, j], stop) if z > e else stop)
            return dict(out, state='STOP', at=z, exit=round(px, 2), net=round(100*(px/entry-1)-R.SWING_COST, 2))
        if target and z > e and h[z, j] >= target:
            px = float(max(o[z, j], target))
            return dict(out, state='TARGET', at=z, exit=round(px, 2), net=round(100*(px/entry-1)-R.SWING_COST, 2))
    if last-e < W.HOLD-1:
        return dict(out, state='IN TRADE', left=e+W.HOLD-1-(n-1), last=round(float(c[n-1, j]), 2))
    px = float(c[last, j])
    return dict(out, state='TIME', at=last, exit=round(px, 2), net=round(100*(px/entry-1)-R.SWING_COST, 2))


def on_scale(row, q, notice=None):
    """A split or bonus that takes effect today: the saved levels are put on today's scale and the row says so."""
    ratio = split_today(row.get('close'), q, notice)
    if ratio == 1.:
        return row
    row = dict(row, risk_notes=list(row.get('risk_notes') or [])+['a split or bonus took effect today: the levels are on the new scale'])
    for k in ('trigger', 'stop', 'entry', 'target', 'last', 'close'):
        if row.get(k) is not None:
            row[k] = round(row[k]*ratio, 2)
    return row


def live_step(row, q, chosen=None):
    """Apply today's live quote to a row whose saved state ends at the last completed session (same rules, provisional)."""
    if not q:
        return row
    price, hi, lo, op = (q.get(k) for k in ('last_price', 'day_high', 'day_low', 'day_open'))
    row = dict(row, price=price)
    hi = hi or price
    lo = lo or price
    if row['state'] == 'WAITING' and hi and lo:
        if lo <= row['stop'] and hi <= row['trigger']:
            row.update(state='CANCELLED', provisional=True)
        elif hi > row['trigger']:
            if op and op > row['trigger']*(1+W.CHASE):
                row.update(state='GAPPED', provisional=True)
            else:
                row.update(state='IN TRADE', provisional=True, entry=round(max(op or row['trigger'], row['trigger']), 2),
                           left=W.HOLD-1)
                k = (chosen or R.SWING_EDGE['chosen'])[row['setup']]['target']
                row['target'] = round(row['entry']+k*(row['entry']-row['stop']), 2) if k else None
    elif row['state'] == 'IN TRADE' and lo:
        if lo <= row['stop']:
            row.update(state='STOP', provisional=True, exit=row['stop'], net=round(100*(row['stop']/row['entry']-1)-R.SWING_COST, 2))
        elif row.get('target') and hi and hi >= row['target']:
            row.update(state='TARGET', provisional=True, exit=row['target'], net=round(100*(row['target']/row['entry']-1)-R.SWING_COST, 2))
    return row


def rows_for(t, days, symbols, dhan, names=NAMES, chosen=None, more=None):
    """Every setup of the last sessions with its state. names: setup -> title; more: extra signal tables (growth_swing.py)."""
    chosen = chosen or R.SWING_EDGE['chosen']
    sig, fail, weak_mkt, high252 = W.signals(t)
    sig.update(more(t) if more else {})
    x = t['x']
    o, h, l, c = (x[k].to_numpy() for k in ('o', 'h', 'l', 'c'))
    f = {k: v.fillna(False).to_numpy() for k, v in fail.items()}
    weak, hi = weak_mkt.to_numpy(), high252.to_numpy()
    rs = t['rs'].to_numpy()
    n = len(days)
    out = []
    for name in names:
        on, trig, stop = sig[name]
        a, tg, sp = on.to_numpy(), trig.to_numpy(), stop.to_numpy()
        k = chosen[name]['target']
        before = np.zeros_like(a)
        for s in range(1, 11):
            before[s:] |= a[:-s]
        first = a & ~before
        for i in range(max(0, n-LOOK), n):
            for j in np.nonzero(first[i])[0]:
                trigger, st = float(tg[i, j]), float(sp[i, j])
                if not (np.isfinite(trigger) and np.isfinite(st)) or st >= trigger:
                    continue
                s = state_of(o, h, l, c, i, j, trigger, st, k)
                if s['state'] in ('EXPIRED', 'CANCELLED', 'GAPPED', 'SKIP') and n-1-i > W.WAIT:
                    continue                                      # Old setups that never became trades.
                if s['state'] in ('STOP', 'TARGET', 'TIME') and n-1-s['at'] > 5:
                    continue                                      # Closed more than a week ago.
                why = [FAIL_TEXT[name_] for name_, flag in (('extended', f['extended'][i, j]), ('weak_close', f['weak_close'][i, j]),
                       ('distribution', f['distribution'][i, j]), ('market', bool(weak[i])),
                       ('supply', bool(np.isfinite(hi[i, j]) and trigger < hi[i, j] <= 1.05*trigger))) if flag]
                sym = symbols[j]
                row = dict(symbol=sym, id=dhan.get(sym), setup=name, title=names[name], listed=str(days[i]), trigger=round(trigger, 2),
                           stop=round(st, 2), risk_pct=round(100*(trigger-st)/trigger, 2), rs=None if not np.isfinite(rs[i, j]) else int(rs[i, j]),
                           close=round(float(c[n-1, j]), 2), risk_notes=why, target=None)
                if k and s.get('entry') is None:
                    row['target'] = round(trigger+k*(trigger-st), 2)
                for key in ('state', 'left', 'entry', 'target', 'exit', 'net', 'last'):
                    if s.get(key) is not None:
                        row[key] = s[key]
                if s.get('entry_at') is not None:
                    row['entry_day'] = str(days[s['entry_at']])
                if s.get('at') is not None:
                    row['day'] = str(days[s['at']])
                if chosen[name]['market'] and weak[i]:
                    row['risk_notes'] = row['risk_notes']+['tested only when the average share was above its 50-day average']
                out.append(row)
    order = {'IN TRADE': 0, 'WAITING': 1, 'TARGET': 2, 'STOP': 2, 'TIME': 2}
    out.sort(key=lambda r: (order.get(r['state'], 3), -(r.get('rs') or 0)))
    return out


_QUOTES = dict(at=0., data={})
OPEN_STATES = ('WAITING', 'IN TRADE')


def setups_tested():
    out = []
    for key, title in NAMES.items():
        e, l = R.SWING_EDGE['EARLIER'][key], R.SWING_EDGE['LATER'][key]
        k = R.SWING_EDGE['chosen'][key]
        out.append(dict(key=key, title=title, rule=RULES[key], exit=(f"target {k['target']:g}R or" if k['target'] else 'no target:') + ' the close of the 20th session',
                        earlier=e, later=l, lost=e['mean'] < 0))
    return out


def with_guide(r):
    from insights.trade_guide import guide
    state = r['state']
    plan = dict(side='BUY', entry=r.get('entry') or r['trigger'], stop=r['stop'], target=r.get('target'), state=state, net=r.get('net'),
                exit_rule='otherwise sell at the close of the 20th session', tested=False)
    if state == 'WAITING':
        plan['entry_by'] = f"the end of {r.get('left', 0)} more session(s)"
    g = guide(plan, price=r.get('price') or r.get('last') or r.get('close'), sessions_left=r.get('left') if state == 'IN TRADE' else None)
    if state in OPEN_STATES:
        g['steps'].append('This setup lost money as a trade in testing (see the result above): treat it as a watchlist and keep the position small.')
    return dict(r, guide=g)


def live_rows(rows, home, asof, broker, now, live, every, kept, chosen=None):
    """The open rows with today's prices, read at most once in `every` seconds (kept: dict(at, data) between calls). (rows, were there prices)"""
    from time import monotonic
    quotes = {}
    if live and broker is not None and callable(getattr(broker, 'market_quotes', None)):
        if monotonic()-kept['at'] > every or not kept['at']:
            items = {r['id']: dict(segment='NSE_EQ', id=r['id'], kind='stock', symbol=r['symbol']) for r in rows if r['state'] in OPEN_STATES and r.get('id')}
            kept['at'] = monotonic()
            try:
                kept['data'] = broker.market_quotes(list(items.values())[:500], now) if items else {}
            except Exception:
                pass                                              # Keep the last prices; the saved states stay valid.
        quotes = kept['data']
    behind = now is not None and asof < str(now.date())
    notices = actions.today(home, asof, now.date()) if behind and asof else {}
    out = []
    for r in rows:
        q = quotes.get(str(r.get('id'))) if r['state'] in OPEN_STATES else None
        if q:
            r = live_step(on_scale(r, q, notices.get(r['symbol'])), q, chosen) if behind else dict(r, price=q.get('last_price'))
        out.append(r)
    return out, bool(quotes)


def snapshot(home, broker=None, now=None, live=False, every=60):
    """The saved list with today's live prices applied (only while the market is open) and a trade guide on every row."""
    base = dict(tested=R.SWING_EDGE_TEXT, setups=setups_tested())
    try:
        d = json.loads((Path(home)/'swing_edge.json').read_text('utf-8'))
    except (OSError, ValueError):
        return dict(base, status='WAITING FOR THE EVENING BUILD', rows=[],
                    note='The list is built each evening with the other smart money lists.')
    out, quoted = live_rows(d.get('rows', []), home, d.get('asof', ''), broker, now, live, every, _QUOTES)
    return dict(base, status='OK', splits_checked=actions.load(home).get('checked'), asof=d.get('asof'), built=d.get('built'), live=quoted, rows=[with_guide(r) for r in out])


def build(t, pn, dhan, home, now=None):
    rows = rows_for(t, pn.days, pn.symbols, dhan)
    out = dict(status='OK', asof=str(pn.days[-1]), built=(now or datetime.now()).isoformat(timespec='seconds'), rows=rows)
    home.mkdir(parents=True, exist_ok=True)
    tmp = home/'swing_edge.json.tmp'
    tmp.write_text(json.dumps(out), 'utf-8')
    os.replace(tmp, home/'swing_edge.json')
    return out


def main(argv=None):
    from insights.smart_money import engine as E, panel as P, scans as S
    from insights.config import ROOT as root
    home = E.folder(root)
    pn = P.Panel.load(home/'panel.npz')
    out = build(S.everything(pn), pn, E.ids(root), home)
    print(f"swing_edge.json: {len(out['rows'])} setups as of {out['asof']}")


if __name__ == '__main__':
    main(sys.argv[1:])
