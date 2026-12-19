"""The ranking model: gradient-boosted trees (LightGBM) that combine every measure into one score per share.

It learns which shares went on to beat the average liquid share over the next 20 sessions, from the measures known at
each close: relative strength, the trend, the stage, the distance from highs and averages, accumulation and breadth.
Each measure is turned into a rank among the day's liquid shares first, so a rising or falling market does not change
what it means. It is retrained every four weeks on everything whose 20 sessions have passed, never on what came after.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

HORIZON = 20
EVERY = 5                       # Training rows every fifth session: neighbouring days say almost the same.
ROUNDS = 300
PARAMS = dict(objective='regression', learning_rate=.03, num_leaves=15, min_data_in_leaf=200, bagging_fraction=.8, bagging_freq=1,
              feature_fraction=.8, lambda_l2=1., num_threads=2, verbose=-1, seed=7, deterministic=True)
FEATURES = ('rs', 'rs_change', 'r21', 'r63', 'r126', 'r252', 'off_high', 'off_low', 'over50', 'over150', 'over200', 'trend50',
            'template', 'stage', 'updown', 'flow', 'vol_ratio', 'range', 'value', 'rsline_off', 'pockets', 'breadth', 'breadth_move')
RANKED = ('rs_change', 'r21', 'r63', 'r126', 'r252', 'off_high', 'off_low', 'over50', 'over150', 'over200', 'trend50',
          'updown', 'flow', 'vol_ratio', 'range', 'value', 'rsline_off', 'pockets')


def measures(t):
    """Tables of days x shares, one for each feature."""
    x, acc = t['x'], t['acc']
    c = x['c']
    f = dict(rs=t['rs'], rs_change=t['rs_change'], r21=x['r21'], r63=x['r63'], r126=x['r126'], r252=x['r252'],
             off_high=c/x['high252']-1, off_low=c/x['low252']-1, over50=c/x['sma50']-1, over150=c/x['sma150']-1, over200=c/x['sma200']-1,
             trend50=x['sma50']/x['sma200']-1, template=t['template'].astype(float), stage=t['stage'], updown=np.log(acc['updown']),
             flow=acc['flow'], vol_ratio=acc['vol_ratio'], range=((x['h']-x['l'])/c).rolling(20, min_periods=15).mean(),
             value=np.log(x['value']), rsline_off=t['rsline']/t['rsline'].rolling(252, min_periods=200).max()-1,
             pockets=t['pocket'].astype(float).rolling(20).sum())
    liquid = x['liquid']
    for k in RANKED:
        f[k] = f[k].where(liquid).rank(axis=1, pct=True)
    f['breadth'] = pd.DataFrame(np.repeat(x['breadth'].to_numpy()[:, None], c.shape[1], 1), index=c.index, columns=c.columns)
    move = (x['breadth']-x['breadth'].shift(10)).to_numpy()
    f['breadth_move'] = pd.DataFrame(np.repeat(move[:, None], c.shape[1], 1), index=c.index, columns=c.columns)
    return f


def target(t):
    """Next-20-session return after the next close, against the average liquid share, as a rank among the day's liquid shares."""
    x = t['x']
    c = x['c']
    ahead = c.shift(-(HORIZON+1))/c.shift(-1)-1
    mkt = x['market']
    excess = ahead.sub(mkt.shift(-(HORIZON+1))/mkt.shift(-1)-1, axis=0)
    return excess.where(x['liquid']), excess.where(x['liquid']).rank(axis=1, pct=True)


def rows(f, days, liquid, label=None):
    """Long table of (day, share) rows for the given days, liquid shares only."""
    parts = []
    for d in days:
        ok = liquid.loc[d].to_numpy()
        if not ok.any():
            continue
        block = pd.DataFrame({k: f[k].loc[d].to_numpy()[ok] for k in FEATURES})
        if label is not None:
            block['label'] = label.loc[d].to_numpy()[ok]
        block['day'] = d
        block['symbol'] = liquid.columns[ok]
        parts.append(block)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=list(FEATURES)+['day', 'symbol'])


def fit(table, labels):
    import lightgbm as lgb                          # The core library only: scikit-learn is not needed.
    keep = labels.notna().to_numpy()
    data = lgb.Dataset(table.loc[keep, list(FEATURES)].to_numpy(float), labels[keep].to_numpy(float), feature_name=list(FEATURES), free_raw_data=True)
    return lgb.train(PARAMS, data, num_boost_round=ROUNDS)


def train_until(t, f, y_rank, last_day):
    """A model from every fifth session whose 20 sessions ended by `last_day`."""
    days = list(t['x']['c'].index)
    k = days.index(last_day) if last_day in days else int(np.searchsorted(np.array(days), last_day))
    usable = days[:max(0, k-HORIZON-1)][::-1][::EVERY][::-1]
    usable = [d for d in usable if t['rs'].loc[d].notna().sum() > 200]
    table = rows(f, usable, t['x']['liquid'], y_rank)
    return fit(table, table['label'].reset_index(drop=True)), len(usable)


def score(model, f, day, liquid):
    table = rows(f, [day], liquid)
    if not len(table):
        return pd.Series(dtype=float)
    return pd.Series(model.predict(table[list(FEATURES)].to_numpy(float)), index=table['symbol'])
