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
        self.prices, self.calls, self.extra = prices, 0, {}

    def market_quotes(self, items, now):
        self.calls += 1
        return {str(x['id']): dict(last_price=self.prices[x['symbol']], change_pct=0., **self.extra.get(x['symbol'], {})) for x in items if x['symbol'] in self.prices}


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
        self.assertIn('3,150 trades', got['tested'])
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

    def test_a_day_before_a_later_split_is_not_a_false_signal(self):
        # Fixed 28 Dec 2026: only the closes were scaled, so every open before a split looked 100% above its average.
        o = np.full((30, 1), 100.)
        o[26:] = 50.                                       # a 2-for-1 split on day 26
        p = dict(days=np.array([f'd{i:02d}' for i in range(30)]), symbols=np.array(['X']), open=o, close=o.copy(), high=o+1, low=o-1,
                 volume=np.full((30, 1), 5e6))
        self.assertEqual(SS.signals(p), [])
        q = SS.clean(p)
        self.assertTrue(np.allclose(q['open'], 50.) and np.allclose(q['close'], 50.))
        self.assertAlmostEqual(q['high'][0, 0], 50.5)
        self.assertTrue(np.allclose(q['raw'], o))          # the traded price stays for the value and price filters
        self.assertIs(SS.clean(q), q)

    def test_split_ratio(self):
        for gap, want in ((.5108, .5), (2815/54735, 1/20), (.0996, .1), (10.0, 10.), (1.97, 2.), (.2892, .2892), (.8, 1.), (1.2, 1.), (.66, 2/3), (.62, 1.), (1.5, 1.)):
            self.assertAlmostEqual(SS.split_ratio(gap), want, msg=str(gap))
        for bad in (0., -1., float('nan'), float('inf')):
            self.assertEqual(SS.split_ratio(bad), 1.)
        o = np.full((6, 1), 100.)
        o[3] = 10.                                         # one bad day at a tenth of the price, then back
        self.assertTrue(np.allclose(SS.adjusted(o, o.copy()), 100.))

    def test_circuit_states(self):
        # EMUDHRA on 22 Dec 2026 sat on its 5% upper circuit at 09:30: a SELL that could not be bought back.
        self.assertEqual(ST.circuit('SELL', 105., 105., 95.)[0], 'DO NOT TRADE')
        self.assertIn('buy it back', ST.circuit('SELL', 105., 105., 95.)[1])
        self.assertIn('0.5% from its upper', ST.circuit('SELL', 104.5, 105., 95.)[1])
        self.assertEqual(ST.circuit('SELL', 104.5, 105., 95.)[0], 'DO NOT TRADE')
        self.assertIn('no buyers', ST.circuit('SELL', 95., 105., 95.)[1])
        self.assertIn('no sellers', ST.circuit('BUY', 105., 105., 95.)[1])
        self.assertIn('sell it again', ST.circuit('BUY', 95., 105., 95.)[1])
        self.assertEqual(ST.circuit('SELL', 102., 105., 95.)[0], 'CLOSE')
        self.assertEqual(ST.circuit('BUY', 102., 105., 90.)[0], 'OK')                        # far from the limit that would trap it
        self.assertEqual(ST.circuit('SELL', 102., 105., 95., fno=True)[0], 'OK')             # an F&O band moves
        self.assertIn('widens', ST.circuit('SELL', 105., 105., 95., fno=True)[1])
        for bad in ((None, 95.), (105., None), (0, 0), ('x', 95.), (95., 105.)):
            self.assertEqual(ST.circuit('SELL', 100., *bad)[0], 'UNKNOWN')

    def test_a_share_at_its_circuit_is_marked_and_has_no_result(self):
        self.sm.broker.extra = dict(UPP=dict(upper_circuit_limit=130., lower_circuit_limit=117.), DOWNN=dict(upper_circuit_limit=90., lower_circuit_limit=60.))
        now = DAY.replace(hour=9, minute=30, second=5)
        self.st.tick(now)
        rows = ST.annotate(self.st.snapshot(now)['rows'], lambda s: s == 'DOWNN')
        self.assertEqual([(x['symbol'], x['circuit'], x['fno']) for x in rows], [('DOWNN', 'OK', True), ('UPP', 'DO NOT TRADE', False)])
        self.assertIsNone(rows[1]['net'])
        self.assertAlmostEqual(rows[0]['net'], -.1)
        self.assertEqual([t['symbol'] for t in self.st.swing(lambda s: True)['open']], ['DOWNN'])     # not opened as a week-long trade either
        self.sm.broker.prices['DOWNN'] = 60.               # it falls to its lower circuit during the day
        self.st._last_follow = 0.
        self.st.tick(DAY.replace(hour=12))
        rows = ST.annotate(self.st.snapshot(DAY.replace(hour=12))['rows'], lambda s: False)
        self.assertEqual([x['locked_now'] for x in rows if x['symbol'] == 'DOWNN'], [True])

    def test_a_split_that_takes_effect_today_is_not_a_buy(self):
        self.sm.broker.prices.update(FLAT=50.5, DOWNN=70.)
        self.sm.broker.extra = dict(FLAT=dict(previous_close=50., day_open=50.2), DOWNN=dict(previous_close=100., day_open=71.))
        now = DAY.replace(hour=9, minute=30, second=5)
        self.st.tick(now)
        self.assertEqual({x['symbol'] for x in self.st.snapshot(now)['rows']}, {'UPP', 'DOWNN'})


if __name__ == '__main__':
    unittest.main()
