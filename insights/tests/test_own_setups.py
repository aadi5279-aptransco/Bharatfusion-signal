"""The user's inside candle, 9-21 EMA pullback and Bollinger squeeze (insights/smart_money/own_setups.py) on made-up prices."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights import own_setups_study as Y
from insights.config import IST
from insights.smart_money import own_setups as OS

DAYS = pd.bdate_range('2025-01-01', periods=320).strftime('%Y-%m-%d')


def table(close, high=None, low=None, open_=None, volume=1e6):
    c = pd.DataFrame(close, index=DAYS[:len(next(iter(close.values())))])
    h = pd.DataFrame(high, index=c.index) if high is not None else c+1
    l = pd.DataFrame(low, index=c.index) if low is not None else c-1
    o = pd.DataFrame(open_, index=c.index) if open_ is not None else c.shift(1).fillna(c)
    v = pd.DataFrame(volume, index=c.index, columns=c.columns)
    x = dict(c=c, h=h, l=l, o=o, v=v, sma200=c.rolling(200, min_periods=200).mean())
    return dict(x=x, stage=pd.DataFrame(2, index=c.index, columns=c.columns), rs=pd.DataFrame(80., index=c.index, columns=c.columns))


def sectors(lead_last, n=80):
    """Five sectors of four shares; A0 falls, then turns up, and has an inside day at the end. `lead_last`: its sector's move that day."""
    close, industry = {}, {}
    for s in 'ABCDEFG':
        for k in range(4):
            sym = f'{s}{k}'
            industry[sym] = 'Sector '+s
            base = np.full(n, 1000.)
            close[sym] = base+np.arange(n)*0
    turn = np.concatenate([np.linspace(1100, 1000, n-12), 1000+9*np.arange(1, 13)])
    close['A0'] = turn
    for k in range(1, 4):
        close[f'A{k}'] = np.r_[close[f'A{k}'][:-1], 1000*(1+lead_last/100)]
    high, low = {s: v+6 for s, v in close.items()}, {s: v-6 for s, v in close.items()}
    close['A0'][-1] = close['A0'][-2]+2
    high['A0'][-1], low['A0'][-1] = high['A0'][-2]-1, low['A0'][-2]+1         # inside the day before
    return table(close, high, low), industry


class Rules(unittest.TestCase):
    def test_inside_candle_needs_the_cross_the_candle_and_a_leading_sector(self):
        t, industry = sectors(2.)
        p = OS.parts(t, industry)
        on, trigger, stop = OS.inside(p, 20, 5)
        self.assertTrue(on['A0'].iloc[-1])
        self.assertEqual((trigger['A0'].iloc[-1], stop['A0'].iloc[-1]), (t['x']['h']['A0'].iloc[-1], t['x']['l']['A0'].iloc[-1]))
        self.assertEqual(p['rank']['A0'].iloc[-1], 1)
        self.assertFalse(OS.inside(OS.parts(*sectors(-3.)), 20, 5)[0]['A0'].iloc[-1])                # its sector was the weakest that day
        self.assertFalse(OS.inside(p, 2, 5)[0]['A0'].iloc[-1])                                       # the cross is older than two sessions
        t2, _ = sectors(2.)
        t2['x']['h'].loc[t2['x']['h'].index[-1], 'A0'] += 5                                          # higher than the day before: not an inside candle
        self.assertFalse(OS.inside(OS.parts(t2, industry), 20, 5)[0]['A0'].iloc[-1])

    def test_pullback_into_the_band_and_back_above_21(self):
        up = 1000+4.*np.arange(60)
        path = np.r_[up, up[-1]-25, up[-1]-45, up[-1]-48, up[-1]-15]
        p = OS.parts(table(dict(X=path), dict(X=path+5), dict(X=path-5)), {})
        on, trigger, stop = OS.pullback(p, 'close')
        self.assertEqual(list(np.flatnonzero(on['X'])), [63])
        self.assertLessEqual(p['c']['X'].iloc[62], p['e21']['X'].iloc[62])
        self.assertEqual((trigger['X'].iloc[63], stop['X'].iloc[63]), (path[63]+5, path[63]-5))
        straight = 1000+4.*np.arange(64)
        self.assertFalse(OS.pullback(OS.parts(table(dict(X=straight)), {}), 'close')[0].any().any())

    def test_squeeze_is_the_users_screen(self):
        rng = np.random.default_rng(3)
        quiet = np.r_[np.linspace(800, 1000, 240), 1000+rng.normal(0, 2, 40)]
        c = np.r_[quiet, 1030.]
        p = OS.parts(table(dict(X=c), dict(X=np.maximum(c, np.r_[c[0], c[:-1]])+8), dict(X=np.minimum(c, np.r_[c[0], c[:-1]])-8)), {})
        on, _, stop = OS.squeeze(p, 'low')
        self.assertTrue(on['X'].iloc[280])
        mid, up, lo = OS.bands(p)
        i = 280
        self.assertGreater(c[i], up['X'].iloc[i])
        for k in (1, 4):
            self.assertLessEqual(up['X'].iloc[i-k]-lo['X'].iloc[i-k], 2*p['a14']['X'].iloc[i-k])
        self.assertTrue(lo['X'].iloc[i] < c[i-1] < up['X'].iloc[i])
        self.assertGreater(c[i], p['sma200']['X'].iloc[i])
        self.assertEqual(stop['X'].iloc[i], p['l']['X'].iloc[i])

    def test_nothing_after_the_day_changes_a_signal(self):
        t, industry = sectors(2.)
        now = OS.inside(OS.parts(t, industry), 20, 5)[0]
        more = {k: pd.concat([v, v.iloc[-1:].set_axis(['2026-12-31'])]) for k, v in t['x'].items()}
        later = OS.inside(OS.parts(dict(t, x=more), industry), 20, 5)[0]
        pd.testing.assert_frame_equal(now, later.iloc[:-1], check_names=False)


class Trades(unittest.TestCase):
    def setUp(self):
        self.a = {k: np.array(v, float)[:, None] for k, v in dict(o=[100, 100, 104, 108, 112, 111], h=[103, 105, 110, 114, 116, 112], l=[97, 99, 103, 107, 110, 90], c=[100, 104, 109, 112, 111, 95]).items()}
        self.on = np.zeros((6, 1), bool)
        self.on[0] = True
        self.tg, self.sp = np.full((6, 1), 103.), np.full((6, 1), 97.)

    def go(self, **k):
        return Y.trades(self.a, self.on, self.tg, self.sp, 0, 6, **dict(dict(hold=4, risk=(.5, 15.), gap=3, targets=(None, 2.)), **k))

    def test_bought_at_the_trigger_out_at_the_target_or_the_end(self):
        got = self.go()
        self.assertEqual(got[None][0][2:4], (1, 4))
        self.assertAlmostEqual(got[None][0][4], 100*(111/103-1)-Y.COST)
        self.assertEqual((got[2.][0][6], got[2.][0][3]), ('target', 4))                              # 103 + 2 x 6 = 115, reached on day 4
        self.assertAlmostEqual(got[2.][0][4], 100*(115/103-1)-Y.COST)

    def test_waiting_for_a_close_buys_the_next_open(self):
        x = self.go(confirm=True)[None][0]
        self.assertEqual(x[2:4], (2, 5))
        self.assertEqual(x[6], 'stop')
        self.assertAlmostEqual(x[4], 100*(97/104-1)-Y.COST)

    def test_the_list_follows_the_same_rule(self):
        s = OS.follow(*(self.a[k] for k in 'ohlc'), 0, 0, 103., 97., 4)
        self.assertEqual((s['state'], s['entry'], s['entry_at']), ('TIME', 103., 1))
        self.assertAlmostEqual(s['net'], round(100*(111/103-1)-OS.COST, 2))
        self.assertEqual(OS.follow(*(self.a[k][:1] for k in 'ohlc'), 0, 0, 103., 97., 4), dict(state='WAITING', left=5))
        self.assertEqual(OS.follow(*(self.a[k][:3] for k in 'ohlc'), 0, 0, 103., 97., 4)['state'], 'IN TRADE')


class Lists(unittest.TestCase):
    def test_the_saved_list_live_prices_and_price_to_book(self):
        row = lambda s, setup, **k: dict(dict(symbol=s, id=s+'1', setup=setup, state='WAITING', trigger=100., entry=100., stop=95., wide=92., close=99., left=4, better=False, why=[], listed='2026-12-31',
                                              target1=105., target2=110., target3=115.), **k)
        rows = [row('UP', 'inside'), row('GAP', 'inside'), row('OFF', 'pullback'), row('HELD', 'pullback', state='IN TRADE'), row('CHEAP', 'squeeze'), row('BAD', 'squeeze'), row('NEW', 'squeeze')]
        quotes = {'UP1': dict(last_price=102., day_high=103., day_low=98., day_open=99.), 'GAP1': dict(last_price=106., day_high=107., day_low=104., day_open=105.),
                  'OFF1': dict(last_price=94., day_high=99., day_low=93., day_open=98.), 'HELD1': dict(last_price=94., day_high=99., day_low=93., day_open=98.)}
        book = SimpleNamespace(rows=lambda: dict(CHEAP=dict(book_value=50.), BAD=dict(book_value=-20.)))
        broker = SimpleNamespace(market_quotes=lambda items, now: quotes)
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(OS.snapshot(home, 'swing')['status'], 'WAITING')
            (Path(home)/OS.FILE).write_text(json.dumps(dict(asof='2026-12-31', built='x', rows=rows)), 'utf-8')
            OS._QUOTES['at'] = -1e9
            s = OS.snapshot(home, 'swing', book, broker, datetime(2027, 1, 1, 10, 0, tzinfo=IST), live=True)
            self.assertEqual({r['symbol']: r['state'] for r in s['rows']}, dict(UP='IN TRADE', GAP='GAPPED', OFF='CANCELLED', HELD='STOP'))
            p = OS.snapshot(home, 'positional', book)
            self.assertEqual({r['symbol']: r['pb'] for r in p['rows']}, dict(CHEAP=1.98, NEW=None))     # a negative book value fails the screen, an unread page does not
        self.assertEqual([x['key'] for x in s['setups']], ['inside', 'pullback'])
        for x in s['setups']+p['setups']:
            self.assertIn('watch only', x['tested'])

    def test_an_empty_answer_keeps_the_last_prices_and_asks_again_soon(self):
        row = dict(symbol='UP', id='UP1', setup='inside', state='WAITING', trigger=100., entry=100., stop=95., wide=92., close=99., left=4, better=False, why=[], listed='2026-12-31', target1=105., target2=110., target3=115.)
        answers = [{'UP1': dict(last_price=99.5)}, {}]
        broker = SimpleNamespace(market_quotes=lambda items, now: answers.pop(0))
        now = datetime(2027, 1, 1, 10, 0, tzinfo=IST)
        with tempfile.TemporaryDirectory() as home:
            (Path(home)/OS.FILE).write_text(json.dumps(dict(asof='2026-12-31', built='x', rows=[row])), 'utf-8')
            OS._QUOTES.update(at=-1e9, data={})
            price = lambda: OS.snapshot(home, 'swing', None, broker, now, live=True)['rows'][0].get('price')
            self.assertEqual(price(), 99.5)
            OS._QUOTES['at'] = -1e9
            self.assertEqual((price(), answers), (99.5, []))
            from time import monotonic
            self.assertLess(OS._QUOTES['at'], monotonic()-45)

    def test_sl2_is_wider_than_sl1_in_a_built_list(self):
        t, industry = sectors(2.)
        days, symbols = np.array(t['x']['c'].index), np.array(t['x']['c'].columns)
        got = [r for r in OS.rows_for(t, days, symbols, {}, industry) if r['symbol'] == 'A0' and r['setup'] == 'inside']
        self.assertEqual(len(got), 1)
        r = got[0]
        self.assertEqual((r['state'], r['better'], r['sector']), ('WAITING', True, 'Sector A'))
        self.assertTrue(r['wide'] < r['stop'] < r['entry'] < r['target1'] < r['target2'] < r['target3'])


if __name__ == '__main__':
    unittest.main()
