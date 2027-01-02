import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np

from insights.config import IST
from insights.smart_money import swing_edge as SE, swing_edge_study as W
from insights.trade_guide import guide


def candles(rows):
    """rows: (open, high, low, close) per session for one share -> four (n, 1) arrays."""
    a = np.array(rows, dtype=float)
    return tuple(a[:, k:k+1] for k in range(4))


FLAT = (100, 101, 99, 100)


class StateOf(unittest.TestCase):
    def test_waiting_until_the_trigger_is_crossed(self):
        o, h, l, c = candles([FLAT]*3)
        s = SE.state_of(o, h, l, c, 0, 0, 102, 95, 2.)
        self.assertEqual(s['state'], 'WAITING')
        self.assertEqual(s['left'], W.WAIT-2)

    def test_expired_after_the_waiting_time(self):
        o, h, l, c = candles([FLAT]*(W.WAIT+2))
        self.assertEqual(SE.state_of(o, h, l, c, 0, 0, 102, 95, 2.)['state'], 'EXPIRED')

    def test_stop_before_the_trigger_cancels(self):
        o, h, l, c = candles([FLAT, (100, 101, 94, 95)])
        self.assertEqual(SE.state_of(o, h, l, c, 0, 0, 102, 95, 2.)['state'], 'CANCELLED')

    def test_no_chasing_a_gap(self):
        o, h, l, c = candles([FLAT, (106, 108, 105, 107)])
        self.assertEqual(SE.state_of(o, h, l, c, 0, 0, 102, 95, 2.)['state'], 'GAPPED')

    def test_in_trade_then_target(self):
        o, h, l, c = candles([FLAT, (101, 103, 100.5, 102.5), (102.5, 104, 102, 103.5)])
        s = SE.state_of(o, h, l, c, 0, 0, 102, 96, 2.)
        self.assertEqual((s['state'], s['entry'], s['target']), ('IN TRADE', 102, 114))
        self.assertEqual(s['left'], W.HOLD-2)
        o, h, l, c = candles([FLAT, (101, 103, 100.5, 102.5), (103, 115, 102, 114)])
        s = SE.state_of(o, h, l, c, 0, 0, 102, 96, 2.)
        self.assertEqual((s['state'], s['exit']), ('TARGET', 114))
        self.assertAlmostEqual(s['net'], 100*(114/102-1)-.5, places=2)

    def test_stop_after_entry_and_a_gap_below_it(self):
        o, h, l, c = candles([FLAT, (101, 103, 100.5, 102.5), (93, 94, 92, 93)])
        s = SE.state_of(o, h, l, c, 0, 0, 102, 96, 2.)
        self.assertEqual((s['state'], s['exit']), ('STOP', 93))

    def test_time_exit_after_twenty_sessions(self):
        rows = [FLAT, (101, 103, 100.5, 102.5)]+[(103, 104, 102, 103)]*(W.HOLD)
        o, h, l, c = candles(rows)
        s = SE.state_of(o, h, l, c, 0, 0, 102, 96, None)
        self.assertEqual((s['state'], s['exit']), ('TIME', 103))

    def test_risk_outside_the_tested_range_is_watch_only(self):
        o, h, l, c = candles([FLAT, (101, 103, 100.5, 102.5)])
        self.assertEqual(SE.state_of(o, h, l, c, 0, 0, 102, 80, 2.)['state'], 'SKIP')
        o, h, l, c = candles([FLAT])
        self.assertEqual(SE.state_of(o, h, l, c, 0, 0, 102, 80, 2.)['state'], 'SKIP')      # Known before any entry.


class LiveStep(unittest.TestCase):
    ROW = dict(symbol='ACME', id='1', setup='reclaim', state='WAITING', trigger=102., stop=96., target=114.)

    def test_trigger_crossed_today(self):
        r = SE.live_step(self.ROW, dict(last_price=103, day_open=101, day_high=103.5, day_low=100.8))
        self.assertEqual((r['state'], r['entry'], r['target'], r['provisional']), ('IN TRADE', 102, 114, True))

    def test_stop_hit_today(self):
        row = dict(self.ROW, state='IN TRADE', entry=102.)
        r = SE.live_step(row, dict(last_price=95.5, day_open=99, day_high=99.5, day_low=95))
        self.assertEqual((r['state'], r['exit']), ('STOP', 96.))

    def test_no_quote_leaves_the_row(self):
        self.assertEqual(SE.live_step(self.ROW, None), self.ROW)


class FakeBroker:
    def __init__(self):
        self.calls = 0

    def market_quotes(self, items, now):
        self.calls += 1
        return {'1': dict(last_price=103, day_open=101, day_high=103.5, day_low=100.8)}


class Snapshot(unittest.TestCase):
    def setUp(self):
        SE._QUOTES.update(at=0., data={})
        self.home = Path(tempfile.mkdtemp())
        row = dict(LiveStep.ROW, left=3, listed='2026-12-14', risk_pct=5.9, rs=90, close=100.5, risk_notes=[])
        (self.home/'swing_edge.json').write_text(json.dumps(dict(status='OK', asof='2026-12-15', rows=[row])), 'utf-8')

    def test_live_prices_move_the_state_and_every_row_has_a_guide(self):
        b = FakeBroker()
        d = SE.snapshot(self.home, b, datetime(2026, 12, 16, 11, 0, tzinfo=IST), live=True)
        r = d['rows'][0]
        self.assertEqual((b.calls, r['state'], r['price']), (1, 'IN TRADE', 103))
        self.assertIn('In trade', r['guide']['headline'])
        self.assertTrue(any('lost money' in s for s in r['guide']['steps']))
        self.assertEqual(len(d['setups']), len(SE.NAMES))

    def test_no_quotes_outside_market_hours(self):
        b = FakeBroker()
        r = SE.snapshot(self.home, b, datetime(2026, 12, 16, 18, 0, tzinfo=IST), live=False)['rows'][0]
        self.assertEqual((b.calls, r['state']), (0, 'WAITING'))
        self.assertIn('Wait', r['guide']['headline'])

    def test_missing_file(self):
        d = SE.snapshot(self.home/'none', None, None)
        self.assertEqual(d['rows'], [])
        self.assertIn('EVENING', d['status'])


class Guide(unittest.TestCase):
    PLAN = dict(side='BUY', entry=100., stop=95., target=110.)

    def test_waiting_names_the_entry_and_stop(self):
        g = guide(dict(self.PLAN, state='WAITING', entry_by='11:15'), price=98)
        self.assertEqual(g['tone'], 'wait')
        self.assertIn('₹100.00', g['headline'])
        self.assertTrue(any('11:15' in s for s in g['steps']))

    def test_reaching_the_stop_side_first_voids_the_plan(self):
        self.assertIn('Cancelled', guide(dict(self.PLAN, state='WAITING'), price=94)['headline'])

    def test_in_trade_r_multiple_and_tone(self):
        self.assertEqual(guide(dict(self.PLAN, state='IN TRADE'), price=105)['r'], 1.0)
        self.assertEqual(guide(dict(self.PLAN, state='IN TRADE'), price=96)['tone'], 'warn')
        self.assertEqual(guide(dict(self.PLAN, state='IN TRADE'), price=109)['tone'], 'good')

    def test_sell_side(self):
        plan = dict(side='SELL', entry=100., stop=104., target=96., state='IN TRADE')
        self.assertEqual(guide(plan, price=98)['r'], .5)
        self.assertEqual(guide(dict(plan, state='WAITING'), price=101)['headline'][:4], 'Wait')

    def test_closing_rule_reminder(self):
        g = guide(dict(self.PLAN, state='IN TRADE', exit_rule='otherwise close at 15:15'), price=101, minutes_left=10)
        self.assertTrue(any('10 minutes' in s for s in g['steps']))

    def test_finished_trades(self):
        self.assertEqual(guide(dict(self.PLAN, state='TARGET', net=9.5))['tone'], 'good')
        self.assertEqual(guide(dict(self.PLAN, state='STOP'))['tone'], 'bad')
        self.assertIn('not a tested trade', guide(dict(self.PLAN, state='SKIP'))['headline'])


if __name__ == '__main__':
    unittest.main()
