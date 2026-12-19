"""Back-test of the expiry-day traps (insights/expiry/traps.py) on saved Dhan candles.

Written on 18 December 2026, with the trap rules and the yardstick below fixed before anything was run.

Readings: every 15 minutes from 09:45 to 14:15 on expiry days, from the five-minute candles known at that moment, with
the live code's own levels (price.session_levels with complete weeks) and traps.find.

  NIFTY weekly expiry days, EARLIER 2024-01-01..2025-11-30 and LATER 2025-12-01..2026-12-11. The straddle collapse uses
  the ATM CE and PE candles (Dhan's expired options); the day's first reading is the 09:15 candle's close, as if the app
  was open at 09:20. Volume: Dhan's NIFTY candles carry volume only from 3 December 2025, so the two volume rules are
  read on LATER only, with that volume standing in for the futures volume the live tool uses. The OI-wall rules cannot
  be tested at all: the option chain's history is not in Dhan's data (only ATM-2..ATM+2).
  F&O shares' monthly expiry days (last Thursday of the month to August 2025, last Tuesday since, the trading day
  before when that was a holiday), about 120 shares with their own volume: all rules except the OI walls and the
  straddle (no share option history here), price direction only.

Yardstick: for each reading and each side (CE = up, PE = down), what happened next. For NIFTY the ATM option bought at
the next candle's open and sold 60 (and 30) minutes later, gross of costs, in % of the premium; for shares the price move
in the side's direction in basis points. A rule is said to WORK on a period when the (reading, side) pairs it blocks did
worse than all pairs on average, with at least 30 blocked pairs. A rule whose blocked pairs did BETTER than all pairs by
more than one standard error, with 30 or more, on EARLIER (NIFTY, or shares for the volume rules) is shown but not
enforced. Otherwise the user's rule stands: a trap on the card's side on expiry day means NO TRADE.

Also: the expiry study's chosen variant (cut 60 with a trigger, study.py) is replayed on its saved readings with and
without the trap gate, and the trades the gate removes are listed with what they made.

LATER was read once for the expiry study on 17 December 2026; these trap rules are new and untuned, so it is their first
reading, but not a clean hold-out (the base study's LATER result had been seen).

RESULTS (run on 18 December 2026, 41 minutes, saved in traps.json; shown under Expiry tool -> Performance).
  NIFTY ATM option over the next 60 minutes, blocked moments minus all moments, % of the premium (number of moments):
                                      EARLIER (101 days)      LATER (54 days)
    Fake break of a key level           +0.22 (296)            -4.36 (177)
    Premium collapse                    -4.67 (1,924)          +1.32 (1,042)
    Two-sided stop hunt                -11.56 (394)            -6.03 (196)
    Weaker volume at a new extreme      no volume              +11.43 (73)
    Volume spike not followed           no volume              4 moments, too few
  F&O shares (120, monthly expiry days 23 / 12), move in the side's direction over 60 minutes, basis points:
    Fake break -0.08 / +0.35; Weaker volume at a new extreme -1.55 / -2.72; Volume spike not followed +1.76 / -0.23.
    (A two-sided rule blocks both directions, so a direction yardstick reads 0 by construction; options judge it.)
  Decision (decide, EARLIER only): "Volume spike not followed" did better by more than one standard error, so it is
  shown and never blocks (traps.SHOWN_ONLY); every other rule is enforced on expiry day. The two OI-wall rules could not
  be tested.
  Replay of the expiry study's choice (cut 60 with a trigger) on expiry days: EARLIER 88 trades at -19.59% per trade
  without the gate, 40 at -15.78% with it (the 53 removed averaged -21.81%, 1 won); LATER 53 at -18.51%, 25 at -16.69%
  with it (31 removed, -18.8%, 2 won). The gate removes the worst entries, but buying options on expiry day still lost.
  So, approved by the user on 18 Dec 2026, no new option is bought on expiry day at all (setup.EXPIRY_DAY_GATE): the
  study's choice then made -5.01% per trade on EARLIER (532 trades, was -7.08%) and -3.44% on LATER (284, was -5.81%),
  on the option candles saved now. Still a loss: the tool stays watch-only.

    python -m insights.expiry.trap_study
"""
from __future__ import annotations

import json
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import study as S, traps as TR

OUT = S.HOME/'traps.json'
PARTS = S.HOME/'trap_parts'          # one file per share, so a stopped run resumes where it was
MIN_PAIRS = 30
STATE = {}


def _weekly(daily, now):
    from insights.technical import data as DA
    return DA.periods(daily, 'W', now)[0]


def _daily(f):
    return f.groupby(f.index.normalize()).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'),
                                              close=('close', 'last'), volume=('volume', 'sum'))


def readings(f, day, *, with_volume=True, straddle=None):
    """[(t, spot, traps)] for one instrument's day. `straddle(t, spot)` gives the ATM straddle at t, or None."""
    from insights.expiry import price as PR
    before = f[f.index < pd.Timestamp(day, tz=IST)]
    if len(before) < 75:
        return []
    daily = _daily(before[before.index >= pd.Timestamp(day, tz=IST)-pd.Timedelta(days=60)])
    now0 = datetime.combine(day, S.FIRST, IST)
    weekly = _weekly(daily, now0)
    today = f[f.index.date == day]
    if len(today) < 60:
        return []
    prev = before[before.index.date == before.index[-1].date()]
    vol_ok = with_volume and today.volume.sum() > 0
    vol_prev = prev if vol_ok and prev.volume.sum() > 0 else prev.iloc[:0]
    first = None
    if straddle is not None:
        t0 = today.index[0]
        s0 = straddle(t0+pd.Timedelta(minutes=5), float(today.close.iloc[0]))
        if s0:
            first = dict(straddle=s0, spot=float(today.close.iloc[0]), time=(t0+pd.Timedelta(minutes=5)).strftime('%H:%M'))
    out = []
    for t in pd.date_range(datetime.combine(day, S.FIRST, IST), datetime.combine(day, S.LAST, IST), freq='15min'):
        known = today[today.index < t]
        if len(known) < 6:
            continue
        five = pd.concat([prev, known])
        lv = PR.session_levels({'daily': daily, 'weekly': weekly, '5m': five}, t.to_pydatetime(), 555)
        spot = float(known.close.iloc[-1])
        s_now = straddle(t, spot) if straddle is not None else None
        vol = pd.concat([vol_prev, known]) if vol_ok else None
        found = TR.find(known, t, levels=lv, vol=vol, straddle=s_now, first=first)
        out.append((t, spot, found))
    return out


# ---------------------------------------------------------------------------------------------------------- NIFTY
def _nifty_init():
    if not S._G:
        S._init()
    if 'ce_by' not in STATE:
        STATE.update(ce_by=S.by_day(S._G['ce']), pe_by=S.by_day(S._G['pe']))


def _option(side, t, spot):
    k = round(spot/S.STEP)*S.STEP
    return (STATE['ce_by'] if side > 0 else STATE['pe_by']).get((t.date(), k))


def _straddle(t, spot):
    ce, pe = _option(1, t, spot), _option(-1, t, spot)
    if ce is None or pe is None:
        return None
    a, b = ce[ce.index < t], pe[pe.index < t]
    if not len(a) or not len(b) or a.index[-1] < t-pd.Timedelta(minutes=10) or b.index[-1] < t-pd.Timedelta(minutes=10):
        return None
    return float(a.close.iloc[-1]+b.close.iloc[-1])


def _fwd_option(side, t, spot, minutes):
    g = _option(side, t, spot)
    if g is None:
        return None
    g = g[(g.index >= t) & (g.index.time < S.SQUARE)]
    if not len(g) or g.index[0] > t+pd.Timedelta(minutes=5):
        return None
    end = g[g.index < t+pd.Timedelta(minutes=minutes)]
    entry = float(g.open.iloc[0])
    if entry <= 0 or not len(end):
        return None
    return 100*(float(end.close.iloc[-1])/entry-1)


def _fwd_price(f, side, t, minutes):
    g = f[(f.index >= t) & (f.index < t+pd.Timedelta(minutes=minutes)) & (f.index.date == t.date())]
    if len(g) < minutes//5:
        return None
    return side*1e4*(float(g.close.iloc[-1])/float(g.open.iloc[0])-1)


def nifty_day(day):
    _nifty_init()
    f = S._G['idx']
    rows = []
    for t, spot, found in readings(f, day, straddle=_straddle):
        for side in (1, -1):
            rows.append(dict(t=t.isoformat(), side=side, rules=sorted({x['rule'] for x in TR.against(found, side, every=True)}),
                             opt60=_fwd_option(side, t, spot, 60), opt30=_fwd_option(side, t, spot, 30),
                             px60=_fwd_price(f, side, t, 60), volume=bool(f[f.index.date == day].volume.sum() > 0)))
    return rows


# ---------------------------------------------------------------------------------------------------------- shares
def monthly_expiries(days):
    """Last Thursday (to Aug 2025) or Tuesday (from Sep 2025) of each month, or the trading day before."""
    have = set(days)
    out = set()
    for y, m in sorted({(d.year, d.month) for d in days}):
        last = (date(y+(m == 12), m % 12+1, 1)-timedelta(days=1))
        wd = 3 if date(y, m, 1) <= date(2025, 8, 31) else 1
        e = last-timedelta(days=(last.weekday()-wd) % 7)
        if e > max(days):
            continue                                  # past the saved data: not a holiday, just not saved yet
        while e not in have and e.month == m:
            e -= timedelta(days=1)
        if e in have:
            out.add(e)
    return sorted(out)


def _code_key():
    """Saved share results count only while the trap rules and this study are unchanged."""
    import hashlib
    h = hashlib.sha256()
    for mod in (TR, sys.modules[__name__]):
        h.update(Path(mod.__file__).read_bytes())
    return h.hexdigest()[:16]


def share_rows(args):
    sid, days, key = args
    part = PARTS/f'{sid}.json'
    if part.exists():
        try:
            saved = json.loads(part.read_text('utf-8'))
            if saved.get('key') == key:
                return saved['rows']
        except (OSError, ValueError):
            pass
    rows = _share_rows(sid, days)
    PARTS.mkdir(parents=True, exist_ok=True)
    tmp = part.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(key=key, rows=rows)), 'utf-8')
    tmp.replace(part)
    return rows


def _share_rows(sid, days):
    from insights import retest_study as RS
    f = RS.load(dict(id=sid, instrument='EQUITY'))
    rows = []
    for day in days:
        for t, spot, found in readings(f, day):
            for side in (1, -1):
                rows.append(dict(t=t.isoformat(), sid=sid, side=side, rules=sorted({x['rule'] for x in TR.against(found, side, every=True)}),
                                 px60=_fwd_price(f, side, t, 60), px30=_fwd_price(f, side, t, 30)))
    return rows


# ---------------------------------------------------------------------------------------------------------- summary
def compare(rows, key, rules=TR.RULES, where=None):
    """Per rule: the blocked pairs' mean `key` against all pairs'."""
    rows = [r for r in rows if r.get(key) is not None and (where is None or where(r))]
    if not rows:
        return dict(pairs=0)
    allv = np.array([r[key] for r in rows])
    out = dict(pairs=len(rows), all_mean=round(float(allv.mean()), 2), all_up=round(100*float((allv > 0).mean()), 1), rules={})
    for name in list(rules)+['Any trap']:
        v = np.array([r[key] for r in rows if (r['rules'] if name == 'Any trap' else name in r['rules'])])
        if not len(v):
            out['rules'][name] = dict(n=0)
            continue
        se = float(v.std(ddof=1)/np.sqrt(len(v))) if len(v) > 1 else None
        diff = float(v.mean()-allv.mean())
        verdict = ('too few to judge' if len(v) < MIN_PAIRS else 'works (blocked pairs did worse)' if diff < 0 else
                   'blocked pairs did better' + (' by more than one standard error' if se and diff > se else ''))
        out['rules'][name] = dict(n=int(len(v)), mean=round(float(v.mean()), 2), diff=round(diff, 2), se=round(se, 2) if se else None,
                                  up=round(100*float((v > 0).mean()), 1), verdict=verdict)
    return out


def replay(name, rows):
    """The expiry study's chosen variant with and without the trap gate on expiry days."""
    cache = S.HOME/f'{name}_candidates.json'
    if not cache.exists():
        return dict(note=f'{cache.name} is missing: run the expiry study first.')
    cands = json.loads(cache.read_text('utf-8'))
    blocked = {}                                      # the live gate: shown-only rules never block
    for r in rows:
        why = [w for w in r['rules'] if w not in TR.SHOWN_ONLY]
        if why:
            blocked[(r['t'], r['side'])] = why
    v = json.loads((S.HOME/'choice.json').read_text('utf-8'))['variant']
    gated = []
    for c in cands:
        why = blocked.get((pd.Timestamp(c['t']).isoformat(), 1 if c['side'] == 'CE' else -1)) if c['expiry_day'] else None
        gated.append(dict(c, gates=list(c['gates'])+[f'Expiry-day trap: {w}' for w in why]) if why else c)
    _nifty_init()
    period = dict(EARLIER=S.EARLIER, LATER=S.LATER)[name]
    base = S.play(cands, v, STATE['ce_by'], STATE['pe_by'])
    new = S.play(gated, v, STATE['ce_by'], STATE['pe_by'])
    kept = {t['t'] for t in new}
    gone = [t for t in base if t['t'] not in kept and t['expiry_day']]
    # The rule approved on 18 Dec 2026: no new option buy at all on expiry day.
    no_expiry = S.play([dict(c, gates=list(c['gates'])+['Expiry day']) if c['expiry_day'] else c for c in cands], v,
                       STATE['ce_by'], STATE['pe_by'])

    def short(tr):
        s = S.stats(tr, period, v)
        return {k: s.get(k) for k in ('trades', 'win_rate', 'profit_factor', 'expectancy', 'net_rupees_1lot')}
    return dict(variant=v, shown_only=list(TR.SHOWN_ONLY), without=short(base), with_gate=short(new),
                expiry_days_without=short([t for t in base if t['expiry_day']]), expiry_days_with=short([t for t in new if t['expiry_day']]),
                no_expiry_day_buys=dict(short(no_expiry), max_dd=S.stats(no_expiry, period, v).get('max_dd')),
                removed=dict(n=len(gone), mean_pct=round(float(np.mean([t['pct'] for t in gone])), 2) if gone else None,
                             won=sum(t['net'] > 0 for t in gone)))


VOLUME_RULES = ('Weaker volume at a new extreme', 'Volume spike not followed')


def decide(result):
    """Written before the results were seen (18 Dec 2026). On EARLIER only: a rule whose blocked pairs did better than all
    pairs by more than one standard error, with 30 or more, is shown but not enforced. The yardstick is NIFTY's ATM option
    over 60 minutes, or the shares' 60-minute move for the two volume rules (NIFTY has no volume on EARLIER). A rule with
    fewer than 30 blocked pairs, or none (the OI walls: no chain history), stays as the user asked: enforced."""
    shown_only, verdicts = [], []
    for name in TR.RULES:
        volume = name in VOLUME_RULES
        src = (result['shares'] if volume else result['nifty'])['EARLIER']
        block = src['price_60m_bps' if volume else 'option_60m']
        r = (block.get('rules') or {}).get(name) or {}
        where = 'F&O shares (60-minute move)' if volume else 'NIFTY ATM options (60 minutes)'
        if not r.get('n'):
            verdicts.append(f'{name}: cannot be tested on saved data (no history of the option chain); enforced on expiry day as asked.')
        elif r['n'] < MIN_PAIRS:
            verdicts.append(f"{name}: only {r['n']} blocked moments on the earlier period ({where}), too few to judge; enforced.")
        elif r['diff'] > (r.get('se') or 0):
            shown_only.append(name)
            verdicts.append(f"{name}: the moments it blocked did BETTER than average on the earlier period ({where}: "
                            f"{r['diff']:+.2f} vs all, {r['n']} moments), so it is shown but does not block the trade.")
        else:
            verdicts.append(f"{name}: blocked moments did {'worse' if r['diff'] < 0 else 'about the same'} on the earlier period "
                            f"({where}: {r['diff']:+.2f} vs all, {r['n']} moments); enforced.")
    return shown_only, verdicts


def summary(result):
    """The short form shown under Performance: one row per rule, what its blocked pairs did against all pairs."""
    def cell(block):
        r = block or {}
        return {k: r.get(k) for k in ('n', 'mean', 'diff', 'se', 'verdict')} if r.get('n') else {'n': 0}
    rows = []
    for name in list(TR.RULES)+['Any trap']:
        row = {'rule': name}
        for period in ('EARLIER', 'LATER'):
            nf = ((result.get('nifty') or {}).get(period) or {}).get('option_60m') or {}
            sh = ((result.get('shares') or {}).get(period) or {}).get('price_60m_bps') or {}
            row[f'nifty_{period.lower()}'] = cell((nf.get('rules') or {}).get(name))
            row[f'shares_{period.lower()}'] = cell((sh.get('rules') or {}).get(name))
        rows.append(row)
    base = {}
    for period in ('EARLIER', 'LATER'):
        nf = ((result.get('nifty') or {}).get(period) or {}).get('option_60m') or {}
        sh = ((result.get('shares') or {}).get(period) or {}).get('price_60m_bps') or {}
        base[period] = dict(nifty_all=nf.get('all_mean'), nifty_pairs=nf.get('pairs'), shares_all=sh.get('all_mean'),
                            shares_pairs=sh.get('pairs'))
    return dict(written=result.get('written'), rows=rows, base=base, replay=result.get('replay'), verdicts=result.get('verdicts'),
                note=result.get('replay_note'),
                periods=dict(EARLIER=S.EARLIER, LATER=S.LATER))


def nifty_part(result, workers, t0):
    """NIFTY's weekly expiry days on both periods, and the replay of the expiry study with the trap gate."""
    _nifty_init()
    exp = S._G['expiry']
    eday = sorted({e for e in exp.values() if e in exp})
    result['nifty'], result['replay'] = {}, {}
    nifty = {}
    with ProcessPoolExecutor(workers, initializer=_nifty_init) as pool:
        for name, (a, b) in (('EARLIER', S.EARLIER), ('LATER', S.LATER)):
            days = [d for d in eday if a <= d.isoformat() <= b]
            rows = [r for got in pool.map(nifty_day, days, chunksize=2) for r in got]
            nifty[name] = rows
            result['nifty'][name] = dict(days=len(days), option_60m=compare(rows, 'opt60'), option_30m=compare(rows, 'opt30'),
                                         price_60m_bps=compare(rows, 'px60'))
            if name == 'LATER':
                result['nifty'][name]['option_60m_days_with_volume'] = compare(rows, 'opt60', where=lambda r: r['volume'])
            result['replay'][name] = replay(name, rows)
            print(name, 'NIFTY done', len(days), 'days', f'{clock.time()-t0:.0f} s', flush=True)
    result['replay_note'] = ('The replay uses the option candles saved now (ATM-4 to ATM+4); the expiry study\'s published '
                             'figures were made on 17 Dec 2026 before ATM+-3 and +-4 were saved, so its trade count and '
                             'result differ slightly. Both arms of the replay use the same data.')


def run(workers=4):
    t0 = clock.time()
    result = dict(written=datetime.now(IST).isoformat(timespec='seconds'), nifty={}, shares={}, replay={})
    nifty_part(result, workers, t0)
    from insights import retest_study as RS
    days = sorted(d for d, k in S._G['idx'].groupby(S._G['idx'].index.date).size().items() if k >= 60)
    monthly = monthly_expiries(days)
    sids = sorted(p.stem[3:] for p in RS.folder().glob('EQ-*.npz'))
    rows, key = [], _code_key()
    with ProcessPoolExecutor(workers) as pool:
        for i, got in enumerate(pool.map(share_rows, [(s, monthly, key) for s in sids])):
            rows.extend(got)
            if i % 20 == 19:
                print(f'{i+1} of {len(sids)} shares, {clock.time()-t0:.0f} s', flush=True)
    for name, (a, b) in (('EARLIER', S.EARLIER), ('LATER', S.LATER)):
        part = [r for r in rows if a <= r['t'][:10] <= b]
        result['shares'][name] = dict(shares=len(sids), expiry_days=len([d for d in monthly if a <= d.isoformat() <= b]),
                                      price_60m_bps=compare(part, 'px60'), price_30m_bps=compare(part, 'px30'))
    result['seconds'] = round(clock.time()-t0)
    OUT.write_text(json.dumps(result, indent=1), 'utf-8')
    return result


if __name__ == '__main__':
    if sys.argv[1:2] in (['decide'], ['replay']):    # a finished run: add the decision, or redo the NIFTY part and replay
        r = json.loads(OUT.read_text('utf-8'))
        if sys.argv[1] == 'replay':
            nifty_part(r, int(sys.argv[2]) if len(sys.argv) > 2 else 4, clock.time())
        r['shown_only'], r['verdicts'] = decide(r)
        OUT.write_text(json.dumps(r, indent=1), 'utf-8')
        print('\n'.join(r['verdicts']))
        print(json.dumps(r['replay'], indent=1))
    else:
        r = run(int(sys.argv[1]) if len(sys.argv) > 1 else 4)
        r['shown_only'], r['verdicts'] = decide(r)
        OUT.write_text(json.dumps(r, indent=1), 'utf-8')
        print(json.dumps(r, indent=1)[:6000])
