"""The daily build, run as its own low-priority process so the app never waits for it and its memory is returned
when it ends.

    python -m insights.smart_money.engine --root <data folder>

It brings the price table up to date from the NSE bhavcopy, works out every list for the latest session, retrains the
ranking model every 20 sessions, and writes one JSON file the app reads. Nothing here places orders or needs a token.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from insights.smart_money import actions as A, panel as P, scans as S

IST = ZoneInfo('Asia/Kolkata')
RETRAIN = 20                   # Sessions between model refits.
WATCH = 150                    # Strong and weak shares each, for the live intraday check.
FETCH_BACK = 15                # At most this many missing weekdays are fetched in one build.


def folder(root):
    p = Path(root)/'smart_money'
    p.mkdir(parents=True, exist_ok=True)
    return p


def write_json(path, data):
    tmp = Path(str(path)+'.tmp')
    tmp.write_text(json.dumps(data, separators=(',', ':'), default=_plain), 'utf-8')
    os.replace(tmp, path)


def _plain(x):
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return str(x)


def seed(root):
    """The table from the gap study's daily candles, or None when they are not on this computer."""
    gap = Path(root)/'research'/'gap_study'
    if not (gap/'shares.json').exists():
        return None
    return P.from_gap_study(gap)


def ids(root):
    """NSE symbol -> Dhan security id, from the shares list of the gap study."""
    try:
        return {x['symbol']: str(x['id']) for x in json.loads((Path(root)/'research'/'gap_study'/'shares.json').read_text('utf-8'))}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def update(pn, now, log, fetch=P.fetch_bhavcopy, pause=1.5, events=()):
    """Add the sessions after the table's last day, from the NSE bhavcopy. Today counts only after 18:30."""
    last = date.fromisoformat(str(pn.days[-1]))
    end = now.date() if (now.hour, now.minute) >= (18, 30) else now.date()-timedelta(days=1)
    day, tried, added = last+timedelta(days=1), 0, []
    while day <= end and tried < FETCH_BACK:
        if day.weekday() < 5:
            tried += 1
            try:
                rows = P.parse_bhavcopy(fetch(day), day)
                pn, adjusted = P.add_day(pn, day, rows, events)
                added.append(day.isoformat())
                for s, r in adjusted:
                    log(f'{day} {s}: older prices scaled by {r} (split, bonus or similar)')
            except P.SourceError as exc:
                log(f'{day}: {exc}')
            time.sleep(pause)
        day += timedelta(days=1)
    return pn, added


def _num(v, digits=2):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, digits) if np.isfinite(v) else None


def rows_for(t, day, symbols, dhan, extra=None, ai=None):
    x, acc = t['x'], t['acc']
    k = x['c'].index.get_loc(day)
    out = []
    for s in symbols:
        j = x['c'].columns.get_loc(s)
        c = x['c'].iat[k, j]
        prev = x['c'].iat[k-1, j] if k else np.nan
        row = dict(symbol=s, id=dhan.get(s), close=_num(c), change=_num(100*(c/prev-1)) if np.isfinite(prev) and prev else None,
                   rs=_num(t['rs'].iat[k, j], 0), rs_change=_num(t['rs_change'].iat[k, j], 0), stage=_num(t['stage'].iat[k, j], 0),
                   template=_num(t['template'].iat[k, j], 0), off_high=_num(100*(c/x['high252'].iat[k, j]-1), 1),
                   updown=_num(acc['updown'].iat[k, j]), flow=_num(acc['flow'].iat[k, j]), delivery=_num(acc['delivery'].iat[k, j], 1),
                   delivery_ratio=_num(acc['delivery_ratio'].iat[k, j]), value_cr=_num(x['value'].iat[k, j]/1e7, 1),
                   volume20=_num(x['v'].iloc[max(0, k-19):k+1, j].mean(), 0))
        if ai is not None and s in ai.index:
            row['ai'] = _num(ai[s], 0)
        if extra and s in extra:
            row['setup'] = {a: _num(b, 2) if isinstance(b, (int, float, np.floating)) else b for a, b in extra[s].items()
                            if a in ('state', 'pivot', 'stop', 'top', 'bottom', 'pullbacks', 'length')}
        out.append(row)
    return sorted(out, key=lambda r: -(r['rs'] or 0))


def model_scores(t, day, home, log):
    """Retrain every RETRAIN sessions on everything whose 20 sessions have passed, then score `day` (0-100 percentile)."""
    from insights.smart_money import model as M
    import lightgbm as lgb
    path, meta_path = home/'model.txt', home/'model.json'
    days = list(t['x']['c'].index)
    meta = {}
    try:
        meta = json.loads(meta_path.read_text('utf-8'))
    except (OSError, ValueError):
        pass
    f = M.measures(t)
    due = not path.exists() or meta.get('trained_to') not in days or days.index(day)-days.index(meta['trained_to']) >= RETRAIN
    if due:
        _, y_rank = M.target(t)
        booster, used = M.train_until(t, f, y_rank, day)
        booster.save_model(str(path))
        meta = dict(trained_to=day, sessions=used, at=datetime.now(IST).isoformat(timespec='seconds'), features=list(M.FEATURES))
        write_json(meta_path, meta)
        log(f'model retrained to {day} on {used} sessions')
    booster = lgb.Booster(model_file=str(path))
    sc = M.score(booster, f, day, t['x']['liquid'])
    return (sc.rank(pct=True)*100).round(), meta


def build(root, now=None, log=print, fetch=P.fetch_bhavcopy, pause=1.5, with_model=True, notices=None):
    """`notices` downloads NSE's corporate-actions list (main gives it); without it the saved list is used."""
    now = now or datetime.now(IST)
    home = folder(root)
    status = dict(started=now.isoformat(timespec='seconds'))
    path = home/'panel.npz'
    pn = P.Panel.load(path) if path.exists() else seed(root)
    if pn is None:
        out = dict(status='NO PRICE HISTORY', message='The daily candles of the gap study were not found on this computer.', built=now.isoformat(timespec='seconds'))
        write_json(home/'daily.json', out)
        return out
    pn, fixed = P.repair(pn)
    if fixed:
        keep = home/'panel_before_split_fix.npz'
        if path.exists() and not keep.exists():
            shutil.copy2(path, keep)                   # The table as it was, once.
        log(f'{len(fixed)} splits, bonuses or data jumps taken out of the saved prices: '
            + ', '.join(f'{s} {d} x{r:g}' for d, s, r in fixed[-40:]))
    if notices is not None:
        first = not A.load(home).get('checked')
        try:
            got = A.refresh(home, now.date(), since=pn.days[-1], get=notices)
            if first:
                pn, missed = P.catch_up(pn, got['events'])
                log(f"corporate-actions list read: {len(got['events'])} splits, bonuses and demergers to {got['to']}; missed before: {missed or 'none'}")
        except (A.N.SourceError, OSError) as exc:      # The price rule still finds the large ones.
            log(f'corporate-actions list not updated: {exc}')
    pn, added = update(pn, now, log, fetch, pause, A.load(home).get('events', []))
    pn.save(path)
    t = S.everything(pn)
    day = str(pn.days[-1])
    lists = S.simple_lists(t, day)
    pats = S.pattern_lists(pn, t, day)
    dhan = ids(root)
    x = t['x']
    market_up = bool(x['market'].iloc[-1] > x['market'].rolling(50, min_periods=50).mean().iloc[-1])
    ai, meta = None, {}
    if with_model:
        try:
            ai, meta = model_scores(t, day, home, log)
        except Exception as exc:                       # The lists do not depend on the model.
            log(f'model skipped: {type(exc).__name__}: {exc}')
    out = dict(status='OK', asof=day, built=datetime.now(IST).isoformat(timespec='seconds'), added=added, shares=int(x['liquid'].loc[day].sum()),
               market=dict(up=market_up, breadth50=_num(100*x['breadth'].loc[day], 1), breadth200=_num(100*x['breadth200'].loc[day], 1),
                           change=_num(100*x['market_ret'].loc[day])),
               model=dict(trained_to=meta.get('trained_to'), sessions=meta.get('sessions')), lists={})
    for name, on in lists.items():
        out['lists'][name] = rows_for(t, day, list(on[on].index), dhan, ai=ai)
    for name in ('vcp', 'darvas', 'ema10'):
        out['lists'][name] = rows_for(t, day, list(pats[name]), dhan, extra=pats[name], ai=ai)
    if ai is not None:
        top = ai.sort_values(ascending=False).index[:30]
        out['lists']['ai'] = sorted(rows_for(t, day, list(top), dhan, ai=ai), key=lambda r: -(r.get('ai') or 0))
    from insights.smart_money import breakout_study as B
    for key, (kind, cc, fp) in dict(prebreak=('swing', .75, True), prebase=('positional', .75, False)).items():
        on, pivot = B.setups(t, kind, cc, fp)
        now_on = on.loc[day]
        names = list(now_on[now_on].index)
        low = x['l'].rolling(B.KINDS[kind]['quiet']).min()
        extra = {s: dict(state='In the base', pivot=float(pivot.at[day, s]), stop=float(low.at[day, s])) for s in names}
        out['lists'][key] = rows_for(t, day, names, dhan, extra=extra, ai=ai)
    rs = t['rs'].loc[day]
    liquid = x['liquid'].loc[day]
    strong = rs[liquid & (rs >= 70)].sort_values(ascending=False).index[:WATCH]
    weak = rs[liquid & (rs <= 30) & (t['stage'].loc[day] == 4)].sort_values().index[:WATCH]
    out['watch'] = dict(strong=rows_for(t, day, list(strong), dhan), weak=rows_for(t, day, list(weak), dhan))
    try:
        from insights.smart_money import swing_edge
        swing_edge.build(t, pn, dhan, home)
    except Exception as exc:                           # An extra list: the others never depend on it.
        log(f'swing setups skipped: {type(exc).__name__}: {exc}')
    try:
        from insights.smart_money import growth_swing
        growth_swing.build(t, pn, dhan, home)
    except Exception as exc:                           # The growth list of Swing Trades keeps the last evening's setups.
        log(f'growth swing setups skipped: {type(exc).__name__}: {exc}')
    try:
        from insights.sector_flow import industry_map
        from insights.smart_money import own_setups
        own_setups.build(t, pn, dhan, home, industry_map(root))
    except Exception as exc:                           # The user's own strategies keep the last evening's setups.
        log(f'own setups skipped: {type(exc).__name__}: {exc}')
    try:
        from insights.smart_money import base_entry
        base_entry.build(t, pn, dhan, home)
    except Exception as exc:                           # The user's swing rules keep the last evening's bases.
        log(f'bases skipped: {type(exc).__name__}: {exc}')
    try:
        from insights.sector_flow import industry_map
        from insights.smart_money import weekly_watch
        weekly_watch.build(t, pn, dhan, home, industry_map(root), now)
    except Exception as exc:                           # The weekly watchlist keeps its last states.
        log(f'weekly watchlist skipped: {type(exc).__name__}: {exc}')
    try:
        from insights.smart_money import strong_tech
        strong_tech.build(t, day, dhan, home, {n: [r['symbol'] for r in rows] for n, rows in out['lists'].items()})
    except Exception as exc:                           # The Strong stocks lists wait for the next evening.
        log(f'strong stocks table skipped: {type(exc).__name__}: {exc}')
    write_json(home/'daily.json', out)
    status.update(finished=datetime.now(IST).isoformat(timespec='seconds'), asof=day, added=added)
    write_json(home/'build.json', status)
    return out


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('--root', required=True)
    a.add_argument('--no-model', action='store_true')
    args = a.parse_args(argv)
    home = folder(args.root)
    with open(home/'engine.log', 'a', encoding='utf-8') as fh:
        def log(msg):
            fh.write(f'{datetime.now(IST).isoformat(timespec="seconds")} {msg}\n')
            fh.flush()
        try:
            out = build(args.root, log=log, with_model=not args.no_model, notices=A.N.download)
            log(f"built {out.get('status')} {out.get('asof')}")
        except Exception as exc:
            log(f'build failed: {type(exc).__name__}: {exc}')
            write_json(home/'build.json', dict(failed=datetime.now(IST).isoformat(timespec='seconds'), error=f'{type(exc).__name__}: {exc}'))
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
