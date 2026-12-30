"""The smallest stop on option cards (30 Dec 2026). Made-up prices only."""
import tempfile
import unittest

from insights.expiry import stop_study as SS, stops as ST
from insights.expiry.engine import ExpiryEngine
from insights.tests.test_expiry import NOW, service


class RuleTests(unittest.TestCase):
    LV = dict(entry=200., stop=80., targets=[400., 600., 800.], lot=65, cost_per_lot=100., no_chase=260.)

    def test_the_stop_is_never_more_than_15_percent_away_and_the_targets_stay(self):
        got = ST.small(self.LV, delta=.5)
        self.assertEqual((got['stop'], got['targets'], got['stop_pct'], got['chart_stop']), (170., self.LV['targets'], 15., 80.))
        self.assertEqual((got['risk_per_lot'], got['reward_per_lot'][1], got['index_points']), (30*65+100, 400*65-100, 60.))
        self.assertGreater(got['rr_net'][0], 3)

    def test_a_closer_stop_stays(self):
        self.assertEqual(ST.small(dict(self.LV, stop=195.))['stop'], 195.)

    def test_nothing_is_invented_without_levels(self):
        self.assertIsNone(ST.small(None))
        self.assertEqual(ST.small(dict(entry=None, stop=1.)), dict(entry=None, stop=1.))
        self.assertEqual(ST.small(dict(entry=.05, stop=.05, targets=[1.])), dict(entry=.05, stop=.05, targets=[1.]))


class WalkTests(unittest.TestCase):
    def go(self, bars, stop=92., targets=(112., 120., 132.), minute=None):
        o, h, l, c = zip(*bars)
        return SS.walk(o, h, l, c, minute or [600+5*i for i in range(len(bars))], 100., stop, list(targets))

    def test_the_stop_counts_first_and_a_gap_fills_at_the_open(self):
        self.assertEqual(self.go([(100, 115, 90, 110)]), (92., 0, 'stop'))
        self.assertEqual(self.go([(100, 101, 99, 100), (85, 90, 84, 88)]), (85, 1, 'stop'))

    def test_after_a_target_the_stop_follows(self):
        self.assertEqual(self.go([(100, 113, 99, 112), (112, 112, 98, 99)]), (100., 1, 'trail after T1'))
        self.assertEqual(self.go([(100, 121, 99, 120), (118, 119, 110, 111)]), (112., 1, 'trail after T2'))
        self.assertEqual(self.go([(100, 140, 99, 139)]), (132., 0, 'T3'))
        self.assertEqual(self.go([(100, 101, 99, 100), (105, 106, 104, 105)], minute=[910, 915]), (105, 1, 'square-off'))


class ScreenTests(unittest.TestCase):
    def test_every_plan_on_index_options_is_an_option_price(self):
        with tempfile.TemporaryDirectory() as root:
            e = ExpiryEngine(service(root), clock=lambda: NOW)
            r = e.analyse('NIFTY', now=NOW)
            self.assertTrue(r['buildup']['plans'])
            for p in r['buildup']['plans']:
                lv = p['levels']
                self.assertEqual(lv['option'], p['option'])
                self.assertLessEqual(lv['entry']-lv['stop'], ST.CAP*lv['entry']+.05)
                self.assertEqual(len(lv['targets']), 3)
                self.assertTrue(lv['stop'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
            setup = dict(underlying='NIFTY 50', side='CE', spot_entry=25500., spot_sl=25400., spot_t1=25600.)
            got = e.option_prices([setup, dict(setup, side=None), dict(setup, underlying='BANKNIFTY')], NOW)
            self.assertEqual((got[0]['option_levels']['strike'], got[0]['option_levels']['option']), (25500., 'CE'))
            self.assertEqual(got[1:], [dict(setup, side=None), dict(setup, underlying='BANKNIFTY')])
            one, two = got[0]['option_levels']['targets'], e.option_prices([dict(setup, spot_t2=25900.)], NOW)[0]['option_levels']['targets']
            self.assertEqual((len(one), len(two), one[0]), (3, 3, two[0]))
            self.assertGreater(two[1], one[1])                               # the setup's own second target is used
            self.assertIsNone(e.option_prices([dict(setup, spot_t1=None)], NOW)[0]['option_levels'])
            from datetime import timedelta
            self.assertNotIn('option_levels', e.option_prices([setup], NOW+timedelta(minutes=20))[0])       # too old a price is not shown


if __name__ == '__main__':
    unittest.main()
