"""Call buildup against put buildup, the OI walls and the plan (insights/expiry/buildup.py)."""
from datetime import datetime
import tempfile
import unittest

from insights.config import IST
from insights.expiry import buildup as BU, chain as CH
from insights.expiry.store import Store


def leg_raw(ltp, prev, oi, prev_oi):
    return dict(last_price=ltp, previous_close_price=prev, oi=oi, previous_oi=prev_oi, implied_volatility=12, top_bid_price=ltp, top_ask_price=ltp,
                greeks=dict(delta=.5, gamma=.001, theta=-5, vega=8), volume=1000)


def chain(call_add, put_add, spot=25010., call_wall=25200, put_wall=24800, call_prem=.8, put_prem=1.2):
    """Strikes 24400..25600; OI added everywhere on both sides, the walls standing out."""
    rows = {}
    for k in range(24400, 25601, 50):
        co, po = 1e6+(3e6 if k == call_wall else 0), 1e6+(3e6 if k == put_wall else 0)
        rows[float(k)] = {'CE': leg_raw(100*call_prem, 100, co+call_add, co), 'PE': leg_raw(100*put_prem, 100, po+put_add, po)}
    tab = CH.table(rows, spot, 3/365)
    return tab, CH.walls(tab['rows'], spot, tab['step'])


class LeanTests(unittest.TestCase):
    def test_writers_reading(self):
        legs = [BU.leg('CE', 300, 1000), BU.leg('PE', 100, 1000)]
        v, ce, pe = BU.lean(legs, 'writers')
        self.assertAlmostEqual(v, -.5)
        self.assertEqual((ce, pe), (300, 100))
        self.assertGreater(BU.lean([BU.leg('CE', -300, 1000), BU.leg('PE', 10, 1000)], 'writers')[0], .9)     # calls covered: up

    def test_premium_reading_names_the_leg_first(self):
        written = [BU.leg('CE', 300, 1000, -20.)]
        bought = [BU.leg('CE', 300, 1000, 20.)]
        self.assertEqual(BU.lean(written, 'premium')[0], -1.)
        self.assertEqual(BU.lean(bought, 'premium')[0], 1.)
        self.assertIsNone(BU.lean([BU.leg('CE', 300, 1000)], 'iv')[0])                       # no IV: no reading, never a guess

    def test_levels_on_the_right_side(self):
        a, b = BU.index_levels('CE', 25000., 24950., 25200.), BU.index_levels('PE', 25000., 24800., 25050.)
        self.assertTrue(a['stop'] < 24950 and a['target'] == 25200.)
        self.assertTrue(b['stop'] > 25050 and b['target'] == 24800.)
        far = BU.index_levels('CE', 25000., 24000., None)
        self.assertAlmostEqual(far['risk_pct'], 100*BU.MAX_RISK)
        self.assertLessEqual(far['gain_pct'], 100*BU.MAX_GAIN+1e-9)
        crude = BU.index_levels('CE', 7500., 7500., 8000., scale=2.5)            # crude moves more than NIFTY: wider limits
        self.assertAlmostEqual(crude['risk_pct'], 100*2.5*BU.MIN_RISK)
        self.assertAlmostEqual(crude['gain_pct'], 100*2.5*BU.MAX_GAIN)


class GuideTests(unittest.TestCase):
    def test_heavy_call_writing_is_bearish_and_looks_for_a_put_only(self):
        tab, w = chain(9e5, 1e5)
        g = BU.guide(tab, w, 25010.)
        self.assertEqual((g['buildup'], g['side'], g['action']), ('CALL BUILDUP HEAVY', 'BEARISH', 'LOOK FOR PE ONLY'))
        self.assertEqual((g['support']['strike'], g['resistance']['strike']), (24800., 25200.))
        for p in g['plans']:
            self.assertEqual(p['option'], 'PE')
            self.assertGreater(p['stop'], p['entry'])
            self.assertLess(p['target'], p['entry'])
        pull, brk = g['plans']
        self.assertGreater(pull['stop'], 25200)                      # behind resistance
        self.assertLess(brk['entry'], 24800)
        self.assertGreater(brk['stop'], brk['entry'])
        self.assertTrue(g['tested']['watch_only'])

    def test_heavy_put_writing_mirrors_it(self):
        tab, w = chain(1e5, 9e5, call_prem=1.2, put_prem=.8)
        g = BU.guide(tab, w, 25010.)
        self.assertEqual((g['buildup'], g['side'], g['action']), ('PUT BUILDUP HEAVY', 'BULLISH', 'LOOK FOR CE ONLY'))
        for p in g['plans']:
            self.assertTrue(p['option'] == 'CE' and p['stop'] < p['entry'] < p['target'])

    def test_both_sides_written_is_a_range(self):
        tab, w = chain(5e5, 5e5, call_prem=.8, put_prem=.8)
        g = BU.guide(tab, w, 25010.)
        self.assertEqual((g['buildup'], g['side'], g['action']), ('BOTH SIDES BUILT', 'SIDEWAYS', 'WAIT'))
        self.assertEqual(g['plans'], [])

    def test_expiry_day_never_gives_a_trade(self):
        tab, w = chain(9e5, 1e5)
        g = BU.guide(tab, w, 25010., expiry_day=True)
        self.assertEqual(g['action'], 'NO TRADE TODAY')
        self.assertEqual(g['side'], 'BEARISH')                       # the reading itself stays visible

    def test_the_last_hour_against_the_day_means_wait(self):
        tab, w = chain(9e5, 1e5)
        now = CH.compact(tab)
        then = [[r[0], r[1]+3e5, r[2]-9e5, r[3]*.8, r[4]*1.3] for r in now]      # since then: calls covered up, puts written
        g = BU.guide(tab, w, 25010., now, then, '12:10')
        self.assertEqual(g['hour']['word'], 'PUT BUILDUP HEAVY')
        self.assertEqual((g['side'], g['action']), ('MIXED', 'WAIT'))
        self.assertEqual(g['agree'], 'since yesterday bearish, since 12:10 bullish')      # the real start, not "the last hour"
        self.assertEqual(g['plans'], [])

    def test_where_the_price_is(self):
        for spot, want in ((24805., 'AT SUPPORT'), (25190., 'AT RESISTANCE'), (25010., 'BETWEEN THE WALLS')):
            tab, w = chain(9e5, 1e5, spot=spot)
            self.assertEqual(BU.guide(tab, w, spot)['where'], want)

    def test_no_chain_is_said_plainly(self):
        self.assertFalse(BU.guide(dict(rows=[]), {}, 25000.)['available'])


class StoreTests(unittest.TestCase):
    def test_snapshot_about_an_hour_old(self):
        with tempfile.TemporaryDirectory() as root:
            st = Store(root)
            t0 = datetime(2026, 12, 29, 10, 0, tzinfo=IST).timestamp()
            for m in (0, 5, 60, 90):
                st.save('NIFTY', '2027-01-05', t0+60*m, '2026-12-29', 25000., 25000., 100., 12., 1., 24800., 25200., [[25000., m, m, 1., 1.]])
            get = lambda m: st.hour_ago('NIFTY', '2027-01-05', '2026-12-29', t0+60*m)
            self.assertEqual(get(90)['rows'][0][1], 5)               # 60 minutes or more before 11:30: the 10:05 one
            self.assertEqual(get(25)['rows'][0][1], 0)               # not an hour yet: the first of the day
            self.assertIsNone(get(10))                                # too soon to say anything


if __name__ == '__main__':
    unittest.main()
