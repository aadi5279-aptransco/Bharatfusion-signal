"""The ten sweep-and-retest conditions (insights/expiry/sweep.py) and the Index Options desk (live.py) on made-up prices. No Dhan calls."""
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import live as LV, sweep as SW, timing as TM
from insights.expiry.engine import ExpiryEngine
from insights.expiry.store import Store
from insights.option_math import price as black

DAY = datetime(2026, 12, 17, tzinfo=IST)                 # a Thursday
K = 10.                                                   # price units, so the candles are of a normal size
# The second day: closes as the story goes. Previous day's low is 700.
STORY = [706, 705.4, 706.2, 705, 704.2, 705.3, 706, 704.8, 703.6, 704.6, 705.2, 703.9, 702.4, 701.2, 701.9, 702.6, 701.4,        # lower highs towards the low
         700.4, 700.9,                                    # 18: the low is swept and reclaimed (see `low`)
         703.4, 705.6, 707.4,                             # strong candle with a gap, CHoCH and BOS
         705.4, 704.0, 704.9, 705.6, 706.8, 708.2, 709.5, 711, 712.5, 714, 715.5]


def candles(story=STORY, volume=5000., flip=False, drop=()):
    rows, t = [], []
    a = DAY-timedelta(days=1)
    for i in range(80):                                   # yesterday: 700 to 716
        c = 708+7*np.sin(i/8.)
        t.append(a+timedelta(minutes=540+5*i))
        rows.append([c-.3, c+.7, c-.7, c, 1000.])
    k = int(np.argmin([r[2] for r in rows]))
    rows[k][2] = 700.
    prev = 706.
    for i, c in enumerate(story):
        o = prev
        r = [o, max(o, c)+.35, min(o, c)-.35, c, 1000.]
        if i == 18:
            r[2] = 699.2                                  # below yesterday's low, closing back above it
        if i == 19:
            r[1], r[4] = c+.1, volume
        t.append(DAY+timedelta(minutes=540+5*i))
        rows.append(r)
        prev = c
    f = pd.DataFrame(rows, columns=['open', 'high', 'low', 'close', 'volume'], index=pd.DatetimeIndex(t))
    if flip:
        g = f.copy()
        g['open'], g['high'], g['low'], g['close'] = 1408-f.open, 1408-f.low, 1408-f.high, 1408-f.close
        f = g
    f[['open', 'high', 'low', 'close']] *= K
    return f


def calls(f, rule=SW.Rule(), side=None):
    b = SW.prepare(f, SW.MCX)
    return [x for s in (1, -1) if side in (None, s) for x in SW.walk(b, b['codes'][-1], s, rule)[0]]


class Sequence(unittest.TestCase):
    def test_all_ten_conditions_give_one_call_after_the_retest(self):
        f = candles()
        got = calls(f)
        self.assertEqual([x['side'] for x in got], [1])
        x = got[0]
        self.assertEqual(x['name'], "previous day's low")
        bars = dict(x['steps'])
        self.assertTrue(bars[2] <= bars[3] <= bars[4] < bars[8] <= x['bar'])
        self.assertTrue(all(bars[k] is not None for k in range(1, 11)))
        self.assertGreater(x['bar'], bars[6])                                        # not on the sweep, not on the break
        self.assertTrue(x['extreme'] > x['sl2'] and x['sl2'] < x['sl1'] < x['entry'] < x['targets'][0] < x['targets'][1] < x['targets'][2])

    def test_the_put_side_is_the_same_upside_down(self):
        up, down = calls(candles())[0], calls(candles(flip=True))
        self.assertEqual([x['side'] for x in down], [-1])
        x = down[0]
        self.assertEqual((x['bar'], x['name']), (up['bar'], "previous day's high"))
        self.assertTrue(x['sl2'] > x['sl1'] > x['entry'] > x['targets'][0] > x['targets'][1] > x['targets'][2])
        self.assertAlmostEqual(x['entry'], 1408*K-up['entry'], places=6)

    def test_one_missing_condition_is_enough_for_no_call(self):
        self.assertEqual(calls(candles(volume=1000.)), [])                           # 10: no volume behind the strong candle
        no_reclaim = STORY[:18]+[699.4, 699.0, 698.2, 697.5, 697, 696.4, 696]
        self.assertEqual(calls(candles(no_reclaim)), [])                             # 3: a real break
        no_retest = STORY[:22]+[708.2, 709.0, 709.9, 711.2, 712.4, 713.8, 715, 716.2]
        self.assertEqual(calls(candles(no_retest)), [])                              # 8: price never came back
        slow = STORY[:19]+[701.5, 702.1, 702.7, 703.2, 703.8, 704.3, 704.9, 705.4, 706, 705.2, 704.6, 705.4, 706.2]
        self.assertEqual(calls(candles(slow, volume=1000.)), [])                     # 4: no strong candle

    def test_dropping_a_condition_is_only_for_the_study(self):
        self.assertEqual(SW.Rule().need, (4, 5, 6, 7, 8, 9, 10))
        self.assertTrue(calls(candles(volume=1000.), SW.without(10)))

    def test_a_call_never_changes_when_more_candles_arrive(self):
        f = candles()
        full = calls(f)[0]
        for end in range(90, len(f)+1):
            got = calls(f.iloc[:end])
            if end <= full['bar']:
                self.assertEqual(got, [])
            else:
                self.assertEqual([(x['bar'], x['entry'], x['sl1'], x['sl2'], x['targets']) for x in got], [(full['bar'], full['entry'], full['sl1'], full['sl2'], full['targets'])])

    def test_the_screen_says_what_is_missing(self):
        f = candles()
        b = SW.prepare(f.iloc[:80+19], SW.MCX)
        steps, wait = SW.progress(SW.walk(b, b['codes'][-1], 1)[1], b)
        self.assertEqual([k for k, ok, *_ in steps if ok][:3], [1, 2, 3])
        self.assertIn('strong up candle', wait)
        b = SW.prepare(f.iloc[:80+10], SW.MCX)
        steps, wait = SW.progress(SW.walk(b, b['codes'][-1], 1)[1], b)
        self.assertIn("previous day's low 7,000", wait)
        high = SW.progress(SW.walk(SW.prepare(f, SW.MCX), 1, -1)[1], SW.prepare(f, SW.MCX))[1]
        self.assertNotIn('7,000', high)

    def test_outcome_books_half_at_sl1(self):
        f = candles()
        b = SW.prepare(f, SW.MCX)
        x = calls(f)[0]
        good = SW.follow(x, b, b['codes'][-1])
        self.assertGreater(good['stage'], 0)
        down = candles(STORY[:x['bar']-80+1]+[702, 699.5, 697, 695])
        b = SW.prepare(down, SW.MCX)
        y = SW.follow(x, b, b['codes'][-1])
        self.assertEqual(y['status'], 'SL2')
        self.assertIsNotNone(y['half'])


class Broker:
    """Crude Oil as told above, quoted at the clock's time."""
    def __init__(self, f):
        self.f, self.now, self.refuse, self.asked, self.px, self.iv = f, None, False, 0, {}, .35
        self.transport = SimpleNamespace(request=self.request)

    def configured(self):
        return True

    def spot(self):
        g = self.f[self.f.index <= self.now]
        return float(g.close.iloc[-1])

    def history(self, item, now, minutes, lookback_days, oi=False):
        self.asked += 1
        if self.refuse:
            raise RuntimeError('Dhan HTTP 429')
        return self.f[self.f.index+pd.Timedelta(minutes=5) <= pd.Timestamp(now)].copy()

    def expiry_list(self, item):
        return ['2027-01-15']

    def worth(self, strike, side):
        return round(black(self.spot(), strike, 29/365, self.iv, side), 1)

    def option_chain(self, item, expiry):
        s = self.spot()
        oc = {}
        for k in np.arange(round(s/50)*50-500, round(s/50)*50+501, 50):
            leg = {}
            for side in ('CE', 'PE'):
                p = self.worth(k, side)
                leg[side.lower()] = dict(security_id=f"{int(k)}{1 if side == 'CE' else 2}", last_price=p, previous_close_price=p, oi=1000., previous_oi=900., volume=500., top_bid_price=p-.5, top_ask_price=p+.5,
                                         implied_volatility=35.)
            oc[f'{k:.6f}'] = leg
        return dict(last_price=s, oc=oc)

    def request(self, method, path, body):
        out = {}
        for sid in body.get('MCX_COMM', []):
            if sid == 77:
                p = self.spot()
            else:
                p = self.px.get(str(sid)) or self.worth(sid//10, 'CE' if sid % 10 == 1 else 'PE')
            out[str(sid)] = dict(last_price=p, volume=9000., ohlc=dict(close=7000.), depth=dict(buy=[dict(price=p)], sell=[dict(price=p+.5)]))
        return dict(data=dict(MCX_COMM=out))


def desk(f, root):
    b = Broker(f)
    told = []
    service = SimpleNamespace(root=root, broker=b, event_center=SimpleNamespace(publish=lambda uid, title, body, tab: told.append((uid, title, body, tab))))
    e = ExpiryEngine(service, clock=lambda: b.now)
    item = dict(id='77', segment='MCX_COMM', instrument='FUTCOM', symbol='CRUDEOIL', kind='commodity', expiry='2027-01-19')
    e.resolve = lambda name, now, expiry=None: (item, 'commodity', 'CRUDEOIL', 'MCX', item, 100)
    e._open_now = lambda name, now: name == 'CRUDEOIL'
    e.agreement = lambda name, now: None                     # the tools together have their own tests, and read in the background
    d = e.desk
    d.quotes = {n: dict(last=1., at=DAY, close=1.) for n in ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX')}    # closed markets are not asked for again
    return d, b, told


def run(d, b, start, end, step=30):
    t = start
    while t <= end:
        b.now = t
        d.tick(t)
        t += timedelta(seconds=step)


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = candles()
        self.x = calls(self.f)[0]
        self.close = self.f.index[self.x['bar']].to_pydatetime()+timedelta(minutes=5)
        self.d, self.b, self.told = desk(self.f, self.tmp.name)
        whole_day = mock.patch.dict(TM.SIGNALS, {TM.MCX: ((540, 1435),)})             # the story plays in the morning, a quiet time of crude
        whole_day.start()
        self.addCleanup(whole_day.stop)

    def given(self):
        return [c for c in self.d.calls.get('CRUDEOIL', []) if c['status'] != 'SKIPPED']

    def test_closed_crude_shows_the_candles_price_or_none_but_never_an_old_quote(self):
        self.d.engine._open_now = lambda name, now: False
        self.b.now = self.close
        self.d.quotes["CRUDEOIL"] = dict(last=7225., at=self.b.now, close=7100.)
        price = lambda: next(r for r in self.d.board('CRUDEOIL', self.b.now)['rows'] if r['name'] == 'CRUDEOIL')['price']
        self.assertIsNone(price())
        self.d.engine.nearest['CRUDEOIL'] = dict(spot=7592.)
        self.assertEqual(price(), 7592.)

    def test_one_call_with_two_stops_and_three_targets_that_never_change(self):
        run(self.d, self.b, self.close-timedelta(minutes=40), self.close)
        self.assertEqual(self.given(), [])
        run(self.d, self.b, self.close+timedelta(seconds=30), self.close+timedelta(minutes=1))
        c = self.given()[0]
        self.assertEqual((c['side'], c['status'], c['lot']), ('CE', 'OPEN', 100))
        t = c['targets']
        self.assertTrue(c['sl2'] < c['sl1'] < c['entry'] < c['no_chase'] < t[0] < t[1] < t[2])
        self.assertGreaterEqual(c['sl1'], c['entry']*.85-.06)
        self.assertGreaterEqual(c['sl2'], c['entry']*.75-.06)
        fixed = {k: c[k] for k in ('side', 'contract', 'entry', 'sl1', 'sl2', 'targets', 'given')}
        self.b.iv = .345                                                             # the chain moves; the call does not
        run(self.d, self.b, self.close+timedelta(minutes=2), self.close+timedelta(minutes=9))
        self.assertEqual(len(self.given()), 1)
        self.assertEqual({k: self.given()[0][k] for k in fixed}, fixed)
        self.assertEqual(len([x for x in self.told if x[0].endswith(':given')]), 1)
        again, b2, _ = desk(self.f, self.tmp.name)                                   # a restart finds the same call
        b2.px[self.given()[0]['security_id']] = fixed['entry']
        b2.now = self.close+timedelta(minutes=10)
        again.tick(b2.now)
        self.assertEqual({k: again.calls['CRUDEOIL'][0][k] for k in fixed}, fixed)
        row = next(r for r in again.board('CRUDEOIL', b2.now)['rows'] if r['name'] == 'CRUDEOIL')
        self.assertEqual((row['word'], row['call']['contract']), ('CE', fixed['contract']))

    def open_call(self):
        run(self.d, self.b, self.close, self.close+timedelta(minutes=1))
        return self.given()[0]

    def test_stops_and_targets_are_followed(self):
        c = self.open_call()
        now = self.close+timedelta(minutes=2)
        sid, e = c['security_id'], c['entry']
        self.b.now, self.b.px[sid] = now, c['sl1']-.1
        self.d.tick(now)
        self.assertTrue(c['half'] and c['status'] == 'OPEN' and c['left'] == .5)
        self.b.px[sid] = c['targets'][0]+.1
        self.d.tick(now+timedelta(seconds=30))
        self.assertEqual((c['stage'], c['left']), (1, .25))
        self.b.px[sid] = e-.1
        self.d.tick(now+timedelta(seconds=60))
        self.assertEqual((c['status'], c['why']), ('CLOSED', 'TRAIL'))
        want = 100*((.5*(c['sl1']-.1)+.25*(c['targets'][0]+.1)+.25*(e-.1))/e-1-c['cost_per_lot']/(e*c['lot']))
        self.assertAlmostEqual(c['result_pct'], want, places=1)
        self.assertEqual([x[0].split(':')[-1] for x in self.told], ['given', 'sl1', 't1', 'closed'])

    def test_sl2_and_target_3_end_the_call(self):
        c = self.open_call()
        self.b.now = self.close+timedelta(minutes=2)
        self.b.px[c['security_id']] = c['sl2']-1
        self.d.tick(self.b.now)
        self.assertEqual((c['status'], c['why'], c['half']), ('CLOSED', 'SL2', True))
        d, b, _ = desk(self.f, tempfile.mkdtemp(dir=self.tmp.name))
        run(d, b, self.close, self.close+timedelta(minutes=1))
        c = d.calls['CRUDEOIL'][0]
        b.px[c['security_id']] = c['targets'][2]+1
        d.tick(b.now+timedelta(seconds=30))
        self.assertEqual((c['status'], c['why'], c['stage']), ('CLOSED', 'T3', 3))
        self.assertGreater(c['result_pct'], 0)

    def test_a_hanging_candle_request_does_not_hold_the_prices_of_an_open_call(self):
        """1 January 2027, 12:55: one slow answer stopped all prices for two minutes. The stop must be seen all the same."""
        c, hang, asked, before = self.open_call(), threading.Event(), threading.Event(), set(threading.enumerate())
        # Last of the clean-ups before the folder goes: both threads have ended, so nobody holds the small database in it.
        self.addCleanup(lambda: [t.join(15) for t in set(threading.enumerate())-before if t.name in ('IndexPrices', 'IndexDesk')])
        self.addCleanup(hang.set)
        self.b.now = self.close+timedelta(minutes=7)

        def slow(*a, **k):
            asked.set()
            hang.wait(20)
            raise RuntimeError('too late')
        self.b.history = slow
        with mock.patch.object(LV, 'EVERY', .05):
            self.d.start()
            self.addCleanup(self.d.stop)
            self.assertTrue(asked.wait(10))                                          # the candles hang from here on
            self.b.px[c['security_id']] = c['sl1']-.1
            until = time.monotonic()+10                                              # two rounds: a round waits two seconds at least
            while c['status'] == 'OPEN' and time.monotonic() < until:
                time.sleep(.02)
            self.assertEqual((c['status'], c['why'], c['last']), ('CLOSED', 'TRAIL', round(c['sl1']-.1, 2)))   # target 1 was reached before, so the stop was the entry
            self.assertTrue(self.d._turn.locked())                                   # and the candle request is still hanging

    def test_prices_come_faster_while_a_call_is_open(self):
        self.assertEqual(self.d.pace(), 30)
        c = self.open_call()
        self.assertEqual((self.d.pace(), self.d.board('CRUDEOIL', self.b.now)['every']), (10, 10))
        self.b.px[c['security_id']] = c['sl2']-1
        self.d.tick(self.b.now+timedelta(seconds=30))
        self.assertEqual((c['status'], self.d.pace()), ('CLOSED', 30))

    def test_an_old_setup_is_history_not_a_call(self):
        run(self.d, self.b, self.close+timedelta(minutes=11), self.close+timedelta(minutes=12))
        self.assertEqual(self.given(), [])
        row = next(r for r in self.d.board('CRUDEOIL', self.b.now)['rows'] if r['name'] == 'CRUDEOIL')
        self.assertEqual((row['word'], [x['side'] for x in row['earlier']]), ('WAIT', ['CE']))

    def test_no_call_in_the_quiet_time_of_the_index(self):
        with mock.patch.dict(TM.SIGNALS, {TM.MCX: ((840, 900), (1110, 1350))}):
            run(self.d, self.b, self.close, self.close+timedelta(minutes=1))
        self.assertEqual(self.given(), [])
        self.assertIn('quiet time', self.d.calls['CRUDEOIL'][0]['reason'])

    def test_expiry_day_and_wide_spreads_give_no_call(self):
        self.b.expiry_list = lambda item: ['2026-12-17', '2027-01-15']
        run(self.d, self.b, self.close, self.close+timedelta(minutes=1))
        self.assertEqual(self.given(), [])
        self.assertIn('expiry day', self.d.calls['CRUDEOIL'][0]['reason'])

    def test_refused_candles_are_built_from_prices_and_dhan_is_left_alone(self):
        start = self.close-timedelta(minutes=30)
        run(self.d, self.b, start, start+timedelta(minutes=1))
        self.b.refuse, asked = True, self.b.asked
        run(self.d, self.b, start+timedelta(minutes=5), start+timedelta(minutes=20))
        self.assertLessEqual(self.b.asked-asked, 5)                                  # one, two, four, eight minutes apart
        row = next(r for r in self.d.board('CRUDEOIL', self.b.now)['rows'] if r['name'] == 'CRUDEOIL')
        self.assertGreaterEqual(row['built'], 2)
        self.assertEqual(row['age'], 0)
        self.d.charts_until = 0.
        self.d.rest()
        self.assertIn('refusing', self.d.board('CRUDEOIL', self.b.now)['problem'])
        self.d.charts_until, self.b.refuse = 0., False
        run(self.d, self.b, self.b.now+timedelta(seconds=30), self.b.now+timedelta(seconds=60))
        row = next(r for r in self.d.board('CRUDEOIL', self.b.now)['rows'] if r['name'] == 'CRUDEOIL')
        self.assertEqual(row['built'], 0)

    def test_dhans_own_candle_is_waited_for_before_a_built_one_is_used(self):
        start = self.close-timedelta(minutes=30)
        run(self.d, self.b, start, start+timedelta(minutes=4, seconds=30))
        real = self.b.history
        self.b.history = lambda item, now, minutes, lookback_days, oi=False: real(item, now, minutes, lookback_days)[:-1]     # the newest candle is late
        row = lambda: next(r for r in self.d.board('CRUDEOIL', self.b.now)['rows'] if r['name'] == 'CRUDEOIL')
        run(self.d, self.b, start+timedelta(minutes=5), start+timedelta(minutes=6))
        self.assertEqual((row()['built'], row()['candle']), (0, start.isoformat()))
        run(self.d, self.b, start+timedelta(minutes=6, seconds=30), start+timedelta(minutes=6, seconds=30))
        self.assertEqual((row()['built'], row()['candle']), (1, (start+timedelta(minutes=5)).isoformat()))

    def test_a_stale_price_is_marked(self):
        b = self.b
        b.now = self.close
        self.d.tick(b.now)
        row = next(r for r in self.d.board('CRUDEOIL', self.close+timedelta(seconds=100))['rows'] if r['name'] == 'CRUDEOIL')
        self.assertTrue(row['stale'])
        b.transport.request = mock.Mock(side_effect=RuntimeError('down'))
        for i in range(3):
            self.d.tick(self.close+timedelta(seconds=30*(i+1)))
        self.assertIn('not answered', self.d.board('CRUDEOIL', self.close+timedelta(seconds=120))['problem'])


class StoreTest(unittest.TestCase):
    def test_calls_are_kept_by_day(self):
        with tempfile.TemporaryDirectory() as root:
            s = Store(root)
            c = dict(id='a', name='CRUDEOIL', bar='2026-12-17T11:00:00+05:30', status='OPEN')
            s.save_call(c)
            s.save_call(dict(c, status='CLOSED'))
            self.assertEqual([x['status'] for x in s.calls('CRUDEOIL', '2026-12-17')], ['CLOSED'])
            self.assertEqual(s.calls('CRUDEOIL', '2026-12-18'), [])


if __name__ == '__main__':
    unittest.main()
