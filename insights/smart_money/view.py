"""What each tab shows: the lists that belong to it, in the order of how they did in both test periods, with their
measured results and the reasons a row is weak. Rows are never hidden for being weak."""
from __future__ import annotations

from insights.smart_money import results as R

LISTS = dict(
    near=('Near breakout', 'RS rating 80 or more and within 5% of the 52-week high.'),
    pullback=('Pullback to the 50-day average', 'Trend intact (6 or 7 of the 7 price checks), RS 70 or more; the day dipped to the 50-day average and closed above it.'),
    pocket=('Pocket pivots', 'An up day on more volume than any down day of the previous 10, above a rising 50-day average, RS 70 or more.'),
    rsline=('RS line new highs', "The share's line against the average share made a 52-week high, RS 70 or more."),
    vcp=('VCP setups', '2 to 5 shrinking pullbacks with rising lows; the last 8% or less, price near the pivot on drying volume, RS 70 or more. Forming: almost there.'),
    darvas=('Darvas box breakouts', 'A close above a Darvas box top (set within 5% of the 52-week high) in the last 5 sessions, RS 70 or more.'),
    ema10=('10 EMA box breakouts', 'A close above a 4 to 15-day box that held the 10-day EMA after a run-up of 10% or more.'),
    volume=('Volume breakouts', 'A close above the 50-day high on twice the 50-day average volume, RS 60 or more.'),
    leaders=('Trend template leaders', 'All 8 trend template checks (price over rising 50, 150 and 200-day averages, near highs) and RS 80 or more.'),
    multiyear=('Multi-year breakouts', 'A close above the highest close of the previous two years, RS 70 or more.'),
    accumulation=('Smart money accumulation', 'Stage 2 and RS 60 or more; volume on up days 1.5 times that on down days over 50 sessions, and closes in the upper part of the day.'),
    stage2=('Just entered Stage 2', 'Moved into Stage 2 (rising 150-day average, price above it) within the last 5 sessions, RS 50 or more.'),
    ai=('AI ranking (under test)', 'Top 30 by the ranking model: gradient-boosted trees (LightGBM) on 23 measures of strength, trend, accumulation and breadth, retrained every 20 sessions.'),
)
TABS = dict(
    swing=('near', 'pullback', 'pocket', 'rsline', 'vcp', 'darvas', 'ema10', 'volume'),
    positional=('leaders', 'multiyear', 'accumulation', 'stage2', 'ai'),
    multibagger=('multiyear', 'leaders', 'accumulation'),
    fno=('leaders', 'near', 'multiyear', 'accumulation', 'pullback', 'pocket', 'darvas', 'ema10', 'vcp', 'rsline', 'volume', 'stage2'),
)
SETUPS = ('vcp', 'darvas', 'ema10')
MARKET_WEAK = 'The average share is below its 50-day average; lists did worse at such times in testing.'


def tested(name):
    """The measured result in plain words, and how the list ranks (the weaker of its two 60-session averages)."""
    if name == 'ai':
        m = R.MODEL
        e, l = m.get('EARLIER', {}), m.get('LATER', {})
        text = (f"Walk-forward test, top 20 held 20 sessions after costs: {e.get('top')}% against the average share in "
                f"{R.PERIODS['EARLIER']} and {l.get('top')}% in {R.PERIODS['LATER']}; the top 20 by RS rating alone gave "
                f"{e.get('rs_top')}% and {l.get('rs_top')}%. Rank correlation {e.get('rank_corr')} and {l.get('rank_corr')}. "
                "It did not beat the RS rating, so it is not approved: lists stay in RS order and this is a second opinion.")
        return dict(text=text, rank=-99, lost=False)
    r = R.LISTS.get(name)
    if not r:
        return dict(text='Not tested.', rank=-99, lost=False)
    e, l = r['EARLIER']['d60'], r['LATER']['d60']
    text = (f"First appearances beat the average liquid share by {e['mean']:+}% over 60 sessions in {R.PERIODS['EARLIER']} "
            f"(range {e['low']} to {e['high']}, {e['n']} signals) and {l['mean']:+}% in {R.PERIODS['LATER']} "
            f"(range {l['low']} to {l['high']}, {l['n']} signals), after 0.5% costs.")
    lost = False
    if name in R.TRADES:
        te, tl = R.TRADES[name]['EARLIER'], R.TRADES[name]['LATER']
        lost = te['mean'] < 0 and tl['mean'] < 0
        text += (f" Traded with the stop and trailing exit: {te['mean']:+}% a trade ({te['won']}% won) and {tl['mean']:+}% "
                 f"({tl['won']}% won). {'That lost money in both periods, so treat it as a watchlist, not a trade signal.' if lost else ''}")
    return dict(text=text.strip(), rank=min(e['mean'], l['mean']), lost=lost)


def _weak(row, daily, name, lost):
    why = []
    if not (daily.get('market') or {}).get('up', True):
        why.append(MARKET_WEAK)
    if lost:
        why.append('This setup lost money as a trade in both test periods.')
    if name == 'vcp' and (row.get('setup') or {}).get('state') == 'Forming':
        why.append('Still forming: not yet a complete VCP.')
    return why


def tab(daily, name, fno=None, qglp=None, live=None):
    if daily.get('status') != 'OK':
        return dict(status=daily.get('status') or 'WAITING FOR FIRST BUILD', message=daily.get('message', ''), lists=[])
    out = dict(status='OK', asof=daily['asof'], built=daily.get('built'), market=daily.get('market'), model=daily.get('model'), lists=[])
    if name == 'intraday' or name == 'fno':
        out['live'] = _live(live or {}, fno if name == 'fno' else None, daily)
    names = TABS.get(name, ())
    for key in names:
        rows = [dict(r) for r in daily.get('lists', {}).get(key, [])]
        if fno is not None:
            rows = [r for r in rows if _norm(r['symbol']) in fno]
        t = tested(key)
        for r in rows:
            r['weak'] = _weak(r, daily, key, t['lost'])
            if qglp is not None:
                q = qglp.get(_norm(r['symbol']))
                r['qglp'] = q
        title, rule = LISTS[key]
        out['lists'].append(dict(key=key, title=title, rule=rule, tested=t['text'], lost=t['lost'], rank=t['rank'], rows=rows[:60], count=len(rows)))
    # Best in both test periods first; setups that lost money as trades and the unapproved model last.
    out['lists'].sort(key=lambda x: (x['key'] == 'ai', x['lost'], -x['rank']))
    return out


def _live(live, fno, daily):
    r = R.INTRADAY
    e, l = r['EARLIER'], r['LATER']
    text = (f"Tested on one-minute candles of 60 shares, check at 11:15, exit 15:15, after 0.1% costs: BUY {e['BUY']['mean']:+}% a trade "
            f"in {R.INTRADAY_PERIODS['EARLIER']} and {l['BUY']['mean']:+}% in {R.INTRADAY_PERIODS['LATER']}; SELL {e['SELL']['mean']:+}% and "
            f"{l['SELL']['mean']:+}%. The later period did not confirm it: about zero after costs, so these are a watchlist, not a proven edge.")
    rows = live.get('rows', [])
    signals = live.get('signals', [])
    if fno is not None:
        rows = [x for x in rows if _norm(x['symbol']) in fno]
        signals = [x for x in signals if _norm(x['symbol']) in fno]
    weak = [] if (daily.get('market') or {}).get('up', True) else [MARKET_WEAK]
    return dict(status=live.get('status', 'WAITING'), checked=live.get('checked'), market=live.get('market'), rows=rows[:80],
                signals=[dict(s, weak=weak) for s in signals], tested=text)


def _norm(s):
    return ''.join(ch for ch in str(s).upper() if ch.isalnum())
