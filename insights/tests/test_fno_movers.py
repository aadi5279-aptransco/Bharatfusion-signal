"""Big movers on F&O Stocks (30 Dec 2026). Every share, price and open interest here is made up."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from insights import fno_movers as M
from insights.config import IST
from insights.expiry import entry_check as EC
from insights.expiry.engine import ExpiryEngine
from insights.tests.test_expiry import NOW, service

AT = datetime(2026, 12, 30, 9, 46, tzinfo=IST)


def quote(symbol, change=0., rvol=1., price=100., vwap=100.):
    return dict(symbol=symbol, id=symbol, price=price, change=change, rvol=rvol, quote_vwap=vwap)


QUIET = [quote(f'Q{k:02d}') for k in range(40)]
TECH = lambda rows, **own: {r['symbol']: dict(range20=2., stage=1, **own.get(r['symbol'], {})) if r['symbol'] not in own else dict(dict(range20=2., stage=1), **own[r['symbol']]) for r in rows}


class RankTests(unittest.TestCase):
    def test_the_usual_range_and_the_volume_decide_who_may_move_most(self):
        rows = QUIET+[quote('CALM', rvol=9.), quote('WILD', rvol=4.), quote('NOTFNO', rvol=20.)]
        got = M.rank(rows, TECH(rows, WILD=dict(range20=4.)), {r['symbol'] for r in rows}-{'NOTFNO'}, {}, {}, AT)
        self.assertEqual([(x['symbol'], x['score']) for x in got[:2]], [('WILD', 8.), ('CALM', 6.)])
        self.assertNotIn('NOTFNO', {x['symbol'] for x in got})
        self.assertAlmostEqual(got[0]['left'], round(4*M.left_factor(9*60+46), 1))

    def test_ce_or_pe_needs_two_more_readings_one_way(self):
        rows = QUIET+[quote('UP', 2., 3., 102., 101.), quote('DOWN', -2., 3., 98., 99.), quote('MIXED', 2., 3., 102., 101.), quote('ALONE', .1, 3., 100.1, 100.)]
        f = {'UP': dict(bias=1., label='Long build-up', price_pct=2., oi_pct=4.), 'DOWN': dict(bias=-1., label='Short build-up', price_pct=-2., oi_pct=5.),
             'MIXED': dict(bias=-1., label='Short build-up', price_pct=-.5, oi_pct=3.)}
        got = {x['symbol']: x for x in M.rank(rows, TECH(rows, MIXED=dict(stage=4)), {r['symbol'] for r in rows}, f, dict(UP=dict(lean='UP', why=['steady volume'])), AT)}
        self.assertEqual({s: got[s]['side'] for s in ('UP', 'DOWN', 'MIXED', 'ALONE')}, dict(UP='CE', DOWN='PE', MIXED=None, ALONE=None))
        self.assertEqual(got['UP']['points'], 4)
        self.assertIn('Long build-up', got['UP']['why'][0])
        self.assertTrue(any('institutional footprint buying' in w for w in got['UP']['why']))

    def test_too_few_quotes_make_no_list(self):
        self.assertEqual(M.rank(QUIET[:20], TECH(QUIET), {r['symbol'] for r in QUIET}, {}, {}, AT), [])

    def test_the_move_still_likely_is_given_only_for_the_tested_times(self):
        self.assertEqual((M.left_factor(9*60+20), M.left_factor(9*60+40), M.left_factor(11*60+15), M.left_factor(13*60)), (None, .98, .7, None))
        self.assertTrue(.8 < M.left_factor(10*60+15) < .88)

    def test_the_footprint_stands_in_for_fii_and_pro(self):
        for p, state in ((dict(lean='UP', kind='Algorithm-like buying', rvol=4., why=[]), 'YES'), (dict(lean='DOWN', rvol=4.), 'NO'), (dict(lean='', rvol=4.), 'WAIT'), (None, 'WAIT')):
            r = EC.participants(M.institutions(p), 1)
            self.assertEqual((r['name'], r['state']), ('Institutions', state))


class Prints:
    def __init__(self):
        self.round, self.rows = None, []

    def everything(self):
        return self.round

    def snapshot(self):
        return dict(rows=self.rows)


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        (Path(self.tmp.name)/'smart_money').mkdir()
        self.svc = service(self.tmp.name)
        self.prints = Prints()
        rows = QUIET+[quote('STOCK1', 2., 9., 102., 101.)]
        self.prints.round = dict(day=str(NOW.date()), checked='x', rows=rows)
        self.svc.smart_money = SimpleNamespace(footprints=self.prints)
        self.svc.strong = SimpleNamespace(table=lambda: dict(rows=[dict(symbol=r['symbol'], range20=2., stage=2) for r in rows]))
        self.svc.fno_symbols = lambda: {r['symbol'] for r in rows}
        self.svc.expiry = ExpiryEngine(self.svc, clock=lambda: NOW)
        self.svc.movers = M.Movers(self.svc, clock=lambda: NOW)

    def test_a_listed_share_shows_its_option_checks_and_prices(self):
        self.assertEqual(self.svc.movers.wanted()[0], 'STOCK1')
        self.assertIsNone(self.svc.movers.board()['rows'][0]['option'])
        self.svc.expiry.analyse('STOCK1', now=NOW)
        x = self.svc.movers.board()['rows'][0]
        self.assertEqual(x['side'], 'CE')
        side = x['option']['check']['sides']['CE']
        self.assertEqual(side['checks'][2]['name'], 'Institutions')
        self.assertLessEqual(side['levels']['entry']-side['levels']['stop'], .15*side['levels']['entry']+.05)
        self.assertIn('warnings', side)
        self.assertEqual(json.loads(json.dumps(self.svc.movers.board(), default=str))['status'], 'LIVE')

    def test_the_lists_are_written_down_and_followed(self):
        m = self.svc.movers
        at = lambda h, mi: NOW.replace(hour=h, minute=mi)
        m.tick(at(9, 30))
        self.assertEqual(m._read().get('picks'), [])
        m.tick(at(9, 46))
        self.prints.round['rows'][-1]['price'] = 105.06
        m.tick(at(10, 0))
        self.prints.round['rows'][-1]['price'] = 100.98
        m.tick(at(10, 2))
        p = next(x for x in m.board()['picks'] if x['symbol'] == 'STOCK1')
        self.assertEqual((p['entry'], p['moved'], p['result']), (102., 4., -1.))
        self.assertEqual(len(m._read()['picks']), M.SHOWN)

    def test_yesterdays_quotes_are_not_shown_as_today(self):
        self.prints.round['day'] = '2026-12-16'
        self.assertEqual((self.svc.movers.board()['status'], self.svc.movers.wanted()), ('WAITING', []))


class WarningTests(unittest.TestCase):
    def test_traps_are_listed_for_the_side_they_hurt(self):
        t = dict(buyers=['Failed breakout above 100'], sellers=['Breakdown sellers trapped'], false_breakout_risk=['Heavy call OI just above'])
        self.assertEqual(EC.warnings(t, 1), ['Failed breakout above 100', 'Heavy call OI just above'])
        self.assertEqual(EC.warnings(t, -1)[0], 'Breakdown sellers trapped')
        self.assertEqual(EC.warnings(None, 1, [dict(side=1, text='spike'), dict(side=-1, text='other')]), ['spike'])

    def test_a_wide_spread_is_a_no(self):
        lv = dict(strike=100., option='CE', entry=5., stop=4.6, targets=[5.6, 6., 6.6], rr_net=[1., 2., 3.], underlying_entry=100., underlying_stop=99., wide=False)
        self.assertEqual(EC.risk(lv, ('x',), None, 4., 2.5)['state'], 'NO')
        self.assertEqual(EC.risk(lv, ('x',), None, 2., 2.5)['state'], 'YES')


if __name__ == '__main__':
    unittest.main()
