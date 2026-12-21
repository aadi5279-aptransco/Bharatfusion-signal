"""The 09:30 list of shares stretched 25% from their 20-day average (the user's rule, 21 Dec 2026) and its study."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from insights.config import IST
from insights.smart_money import stretch as ST
from insights.smart_money import stretch_study as SS

DAY = datetime(2026, 12, 16, 9, 15, tzinfo=IST)
SYMBOLS = ['UPP', 'DOWNN', 'FLAT', 'THIN', 'NEAR']


def panel(home, n=25):
    """UPP and DOWNN close at 100 for 20 days; THIN trades too little; NEAR is only 20% away."""
    days = np.array([f'2026-11-{d:02d}' for d in range(1, n+1)])
    shape = (n, len(SYMBOLS))
    close = np.full(shape, 100.)
    volume = np.full(shape, 2e6)                       # 100 x 2e6 = 20 crore a day
    volume[:, SYMBOLS.index('THIN')] = 1e4
    np.savez(Path(home)/'panel.npz', days=days, symbols=np.array(SYMBOLS), open=close.copy(), high=close+1, low=close-1,
             close=close, volume=volume, delivery=np.full(shape, 40.))


class Broker:
    def __init__(self, prices):
        self.prices, self.calls = prices, 0

    def market_quotes(self, items, now):
        self.calls += 1
        return {str(x['id']): dict(last_price=self.prices[x['symbol']], change_pct=0.) for x in items if x['symbol'] in self.prices}


class StretchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root/'research'/'gap_study').mkdir(parents=True)
        (root/'research'/'gap_study'/'shares.json').write_text(json.dumps([dict(symbol=s, id=str(i+1)) for i, s in enumerate(SYMBOLS)]), 'utf-8')
        home = root/'smart_money'
        home.mkdir()
        panel(home)
        self.sm = type('SM', (), {})()
        self.sm.root, self.sm.home = root, home
        self.sm.holidays = lambda: set()
        self.sm.broker = Broker(dict(UPP=130., DOWNN=70., FLAT=101., THIN=200., NEAR=120.))
        self.st = ST.Stretch(self.sm)

    def tearDown(self):
        self.tmp.cleanup()

    def test_candidates_are_the_liquid_shares_with_their_20_day_average(self):
        got = ST.candidates(self.sm.home, self.sm.root)
        self.assertEqual({r['symbol'] for r in got['rows']}, {'UPP', 'DOWNN', 'FLAT', 'NEAR'})     # THIN trades too little
        self.assertTrue(all(r['ma20'] == 100. for r in got['rows']))

    def test_nothing_before_09_30_then_sell_above_and_buy_below(self):
        self.st.tick(DAY.replace(hour=9, minute=29))
        self.assertEqual(self.sm.broker.calls, 0)
        self.assertIn('built at 09:30', self.st.snapshot(DAY.replace(hour=9, minute=29))['note'])
        now = DAY.replace(hour=9, minute=30, second=5)
        self.st.tick(now)
        got = self.st.snapshot(now)
        sides = {x['symbol']: (x['side'], x['stretch']) for x in got['rows']}
        self.assertEqual(sides, {'UPP': ('SELL', 30.), 'DOWNN': ('BUY', -30.)})                   # NEAR is only 20% away
        self.assertFalse(got['late'])
        self.assertIn('3,531 trades', got['tested'])
        self.sm.broker.prices.update(UPP=120., DOWNN=77.)
        self.st._last_follow = 0.
        self.st.tick(DAY.replace(hour=11))
        rows = {x['symbol']: x for x in self.st.snapshot(DAY.replace(hour=11))['rows']}
        self.assertAlmostEqual(rows['UPP']['net'], 100*(1-120/130)-.1, places=2)                # sold at 130, now 120
        self.assertAlmostEqual(rows['DOWNN']['net'], 100*(77/70-1)-.1, places=2)
        again = ST.Stretch(self.sm)                                                            # kept on disk for the day
        self.assertEqual(len(again.snapshot(DAY.replace(hour=11))['rows']), 2)

    def test_the_study_uses_only_the_previous_20_closes(self):
        p = {k: v for k, v in np.load(Path(self.sm.home)/'panel.npz').items()}
        p = {k: (v.astype(str) if k in ('days', 'symbols') else v.astype(float)) for k, v in p.items()}
        j = SYMBOLS.index('UPP')
        p['close'][-1, j] = 200.                           # today's close is far away, but the open is not
        self.assertEqual([s for s in SS.signals(p) if s[1] == j], [])
        p['open'][-1, j] = 126.
        sig = [s for s in SS.signals(p) if s[1] == j]
        self.assertEqual([(s[0], s[3]) for s in sig], [(24, 'SELL')])
        self.assertAlmostEqual(SS.trade(p, 24, j, 'SELL', 0, .1), 100*(1-200/126)-.1, places=6)


    def test_a_split_is_taken_out_of_the_average(self):
        # CHOICEIN halved overnight on 18 Dec 2026 (a bonus): unadjusted it looked 49% below its 20-day average.
        o = np.full((25, 2), 100.)
        c = np.full((25, 2), 100.)
        o[20:, 0], c[20:, 0] = 50., 50.                 # share 0: a 2-for-1 split on day 20
        o[20:, 1], c[20:, 1] = 70., 70.                 # share 1: a genuine 30% fall, no split ratio
        a = SS.adjusted(o, c)
        self.assertTrue(np.allclose(a[:, 0], 50.))
        self.assertTrue(np.allclose(a[:, 1], c[:, 1]))
        home = Path(self.sm.home)
        z = dict(np.load(home/'panel.npz'))
        j = SYMBOLS.index('DOWNN')
        z['open'][-5:, j], z['close'][-5:, j] = 50., 50.  # DOWNN split five sessions ago
        np.savez(home/'panel.npz', **z)
        self.sm.broker.prices['DOWNN'] = 49.
        rows = {r['symbol']: r for r in ST.candidates(home, self.sm.root)['rows']}
        self.assertAlmostEqual(rows['DOWNN']['ma20'], 50.)
        self.st.tick(DAY.replace(hour=9, minute=30, second=5))
        self.assertNotIn('DOWNN', {x['symbol'] for x in self.st.snapshot(DAY.replace(hour=9, minute=31))['rows']})


if __name__ == '__main__':
    unittest.main()
