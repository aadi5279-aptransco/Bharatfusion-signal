"""Splits and bonuses in the shared price table and on the day they take effect (28 Dec 2026). All prices are made up."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from insights.config import IST
from insights.smart_money import engine as G, footprints as F, live as V, panel as P, splits as X, stretch as ST, swing_edge as SE
from insights.tests.test_smart_money import bhav_csv, made_up


def flat(shares=3, days=30, price=100.):
    start, out = date(2026, 1, 1), []
    while len(out) < days:
        if start.weekday() < 5:
            out.append(start.isoformat())
        start += timedelta(days=1)
    full = np.full((days, shares), price)
    return P.Panel(np.array(out), np.array([f'S{k:03d}' for k in range(shares)]),
                   dict(open=full.copy(), high=full*1.01, low=full*.99, close=full.copy(), volume=np.full((days, shares), 1000.), delivery=np.full((days, shares), 50.)))


def scale(pn, j, k, ratio):
    """Share j splits on day k: from then on its price is `ratio` of what it was and its volume the inverse."""
    for n in ('open', 'high', 'low', 'close'):
        pn.data[n][k:, j] *= ratio
    pn.data['volume'][k:, j] /= ratio


def row(price, previous, volume=1000.):
    return dict(open=price, high=price*1.01, low=price*.99, close=price, volume=volume, delivery=50., previous=previous)


class RuleTests(unittest.TestCase):
    def test_a_usual_split_is_that_split_and_the_rest_is_the_days_move(self):
        for gap, want in ((.525, .5), (.0514, .05), (.35, 1/3), (.215, .2), (10.4, 10.), (1.9, 2.), (.2892, .2892), (.58, .58), (.66, 2/3)):
            self.assertAlmostEqual(X.split_ratio(gap), want, msg=str(gap))

    def test_what_a_market_can_do_is_left_alone(self):
        for gap in (.6, .7, .8, .9, 1., 1.2, 1.44, 1.6, 0., -1., None, float('nan')):
            self.assertEqual(X.split_ratio(gap), 1., msg=str(gap))

    def test_the_change_of_a_split_day_is_on_the_new_scale(self):
        raw = dict(previous_close=100., day_open=51., last_price=52., change_pct=-48.)
        self.assertEqual(X.split_today(100., raw), .5)
        self.assertEqual(X.change_today(100., raw), 4.)
        done = dict(previous_close=50., day_open=51., last_price=52., change_pct=4.)
        self.assertEqual((X.split_today(100., done), X.change_today(100., done)), (.5, 4.))
        usual = dict(previous_close=100., day_open=80., last_price=80., change_pct=-20.)
        self.assertEqual((X.split_today(100., usual), X.change_today(100., usual)), (1., -20.))
        self.assertEqual(X.split_today(None, raw), 1.)


class TableTests(unittest.TestCase):
    def test_repair_puts_every_day_on_the_newest_scale_and_runs_once(self):
        pn = flat()
        scale(pn, 0, 20, .05)
        scale(pn, 0, 25, .5)                                   # two splits in one share
        scale(pn, 1, 22, .8)                                   # a real fall to the lower circuit
        value = pn.close*pn.volume
        fixed, found = P.repair(pn)
        self.assertEqual([(s, r) for _, s, r in found], [('S000', .05), ('S000', .5)])
        np.testing.assert_allclose(fixed.close[:, 0], 2.5)
        np.testing.assert_allclose(fixed.high[:, 0], 2.525)
        np.testing.assert_allclose(fixed.volume[:, 0], 40000.)
        np.testing.assert_allclose(fixed.close*fixed.volume, value)
        np.testing.assert_allclose(fixed.close[:, 1], pn.close[:, 1])
        self.assertEqual(pn.close[0, 0], 100.)                 # the table it was given is not touched
        self.assertEqual(P.repair(fixed)[1], [])

    def test_one_bad_day_and_a_split_across_days_without_trading(self):
        pn = flat()
        for n in ('open', 'high', 'low', 'close'):
            pn.data[n][10, 0] /= 10                            # one day at a tenth of its price
            pn.data[n][12:18, 1] = np.nan                      # no trading, then half the price
            pn.data[n][18:, 1] /= 2
        fixed, _ = P.repair(pn)
        np.testing.assert_allclose(fixed.close[:, 0], 100.)
        np.testing.assert_allclose(fixed.close[:12, 1], 50.)
        self.assertTrue(np.isnan(fixed.close[12:18, 1]).all())

    def test_a_split_that_nse_left_out_of_the_previous_close_is_found_from_the_open(self):
        pn = flat()
        day = date.fromisoformat(str(pn.days[-1]))+timedelta(days=3)
        rows = dict(S000=row(5.2, 100., 20000.), S001=row(80., 100.), S002=row(50.5, 50.))    # raw 1:20, a real fall, an adjusted 1:2
        out, adjusted = P.add_day(pn, day, rows)
        self.assertEqual(dict(adjusted), dict(S000=.05, S002=.5))
        np.testing.assert_allclose(out.close[:-1, 0], 5.)
        np.testing.assert_allclose(out.volume[:-1, 0], 20000.)
        np.testing.assert_allclose(out.close[:-1, 1], 100.)
        np.testing.assert_allclose(out.close[:-1, 2], 50.)
        self.assertEqual(P.repair(out)[1], [])

    def test_a_missing_session_is_not_read_as_hundreds_of_adjustments(self):
        pn = flat(shares=200)
        day = date.fromisoformat(str(pn.days[-1]))+timedelta(days=4)
        rows = {str(s): row(106., 105.) for s in pn.symbols}   # every share moved 5% on a day the table does not have
        rows['S007'] = row(52., 105.)                          # and one split
        out, adjusted = P.add_day(pn, day, rows)
        self.assertEqual(dict(adjusted), dict(S007=.5))
        self.assertEqual(out.close[-2, 0], 100.)

    def test_the_evening_build_repairs_the_saved_table_and_keeps_the_old_one_once(self):
        pn = made_up(shares=260, days=300)
        scale(pn, 5, 290, .1)
        with tempfile.TemporaryDirectory() as root:
            home = G.folder(root)
            pn.save(home/'panel.npz')
            now = datetime.combine(date.fromisoformat(str(pn.days[-1])), datetime.min.time(), IST).replace(hour=19)
            said = []
            G.build(root, now, log=said.append, fetch=None, pause=0, with_model=False)
            back, old = P.Panel.load(home/'panel.npz'), P.Panel.load(home/'panel_before_split_fix.npz')
            self.assertEqual(P.repair(back)[1], [])
            self.assertAlmostEqual(old.close[0, 5]/back.close[0, 5], 10., places=4)
            self.assertTrue(any('S005' in x and 'x0.1' in x for x in said))
            stamp = (home/'panel_before_split_fix.npz').stat().st_mtime_ns
            said.clear()
            G.build(root, now, log=said.append, fetch=None, pause=0, with_model=False)
            self.assertEqual((home/'panel_before_split_fix.npz').stat().st_mtime_ns, stamp)
            self.assertFalse(any('taken out' in x for x in said))


class LiveTests(unittest.TestCase):
    NOW = datetime(2026, 12, 16, 11, 0, tzinfo=IST)

    def test_a_split_day_is_not_huge_volume_on_the_watch_list(self):
        usual = V.usual_fraction(self.NOW)
        watch = dict(strong=[dict(symbol='A', id='1', close=1000., volume20=1000., rs=90), dict(symbol='B', id='2', close=100., volume20=1000., rs=80)], weak=[])
        quotes = {'1': dict(last_price=101., change_pct=1., volume=10000*usual, average_price=100., previous_close=100., day_open=100.),
                  '2': dict(last_price=101., change_pct=1., volume=1000*usual, average_price=100., previous_close=100., day_open=100.)}
        rows, _ = V.judge(watch, quotes, self.NOW)
        self.assertEqual([(x['pace'], x['change']) for x in rows], [(1., 1.), (1., 1.)])

    def test_the_volume_scanners_use_todays_scale(self):
        rows = [dict(symbol='A', id='1', close=1000., volume20=1000.), dict(symbol='B', id='2', close=100., volume20=1000.), dict(symbol='C', id='3', volume20=5.)]
        quotes = {'1': dict(previous_close=1000., day_open=101., last_price=100.), '2': dict(previous_close=100., day_open=100., last_price=90.)}
        got = F.on_today(rows, quotes)
        self.assertAlmostEqual(got[0]['volume20'], 10000.)
        self.assertEqual(got[1:], rows[1:])

    def test_a_swing_setup_is_not_stopped_by_a_split(self):
        r = dict(symbol='A', id='1', setup='reclaim', state='IN TRADE', trigger=1000., entry=1005., stop=950., target=1115., close=1010., last=1010., left=9, risk_notes=[])
        q = dict(previous_close=101., day_open=101., day_high=103., day_low=100., last_price=102.)
        got = SE.live_step(SE.on_scale(r, q), q)
        self.assertEqual((got['state'], got['stop'], got['entry'], got['target']), ('IN TRADE', 95., 100.5, 111.5))
        self.assertIn('split or bonus', got['risk_notes'][0])
        same = dict(q, previous_close=1010., day_open=1000.)
        self.assertIs(SE.on_scale(r, same), r)

    def test_a_week_long_trade_is_followed_through_a_split_in_a_repaired_table(self):
        pn = flat(days=12, price=100.)
        scale(pn, 0, 9, .5)
        with tempfile.TemporaryDirectory() as home:
            P.repair(pn)[0].save(Path(home)/'panel.npz')
            day = str(pn.days[8])
            t = dict(symbol='S000', id='1', side='BUY', day=day, entry=100., stop=92., target=130., state='OPEN', last=100., last_day=day, seen=1, net=-.5)
            self.assertTrue(ST.settle([t], home))
        self.assertEqual((t['state'], t['seen']), ('OPEN', 4))
        self.assertAlmostEqual(t['last'], 100., places=2)

    def test_saved_fundamental_reports_show_the_change_since_on_one_scale(self):
        from insights.fundamentals.service import Fundamentals
        pn = flat(days=12, price=100.)
        scale(pn, 0, 9, .1)
        with tempfile.TemporaryDirectory() as root:
            home = G.folder(root)
            P.repair(pn)[0].save(home/'panel.npz')
            fa = Fundamentals.__new__(Fundamentals)
            fa.root = Path(root)
            path = Path(root)/'journal.json'
            fa._path = lambda *a: path
            path.write_text(json.dumps([dict(symbol='S000', day=str(pn.days[5]), price=98.), dict(symbol='S001', day=str(pn.days[5]), price=98.),
                                        dict(symbol='NONE', day=str(pn.days[5]), price=98.)]), 'utf-8')
            got = {x['symbol']: x['since'] for x in fa.saved()['rows']}
        self.assertEqual(got, dict(S000=2., S001=2., NONE=None))


if __name__ == '__main__':
    unittest.main()
