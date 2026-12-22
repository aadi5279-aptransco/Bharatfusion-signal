"""Near misses and hostile candles for every one of the 50 catalogue patterns.

Each positive shape has a partner that breaks exactly the property that defines it.
"""
from dataclasses import replace
from datetime import datetime, timedelta
import unittest

from patterns import Bar, Context, PatternConfig, scan
from patterns.candles import CANDLE_NAMES, detect as candle_shapes
from patterns.charts import CHART_NAMES, detect as chart_shapes
from patterns.tests.test_charts import CFG, path
from patterns.tests.test_engine import IST, daily, flat

DOWN, UP = (104, 104.2, 99.8, 100), (100, 104.2, 99.8, 104)
CANDLES = {  # name: (positive, near miss)
    'Doji': ([(100, 101, 99, 100.01)], [(100, 101, 99, 100.5)]),
    'Dragonfly Doji': ([(100, 100.1, 97, 100.02)], [(100, 101, 99, 100.02)]),
    'Gravestone Doji': ([(100, 103, 99.9, 100.02)], [(100, 101, 99, 100.02)]),
    'Hammer': ([(100, 100.5, 98, 100.4)], [(100, 101.5, 98, 100.4)]),
    'Hanging Man': ([(100, 100.5, 98, 100.4)], [(100, 101.5, 98, 100.4)]),
    'Inverted Hammer': ([(100, 102.4, 99.9, 100.4)], [(100, 102.4, 98.9, 100.4)]),
    'Shooting Star': ([(100, 102.4, 99.9, 100.4)], [(100, 102.4, 98.9, 100.4)]),
    'Bullish Marubozu': ([(100, 102, 100, 102)], [(100, 103, 99, 102)]),
    'Bearish Marubozu': ([(102, 102, 100, 100)], [(102, 103, 99, 100)]),
    'Spinning Top': ([(100, 102, 98, 100.5)], [(100, 102, 98, 102)]),
    'Bullish Engulfing': ([DOWN, (99.9, 104.5, 99.8, 104.4)], [DOWN, (99.9, 103.5, 99.8, 103)]),
    'Bearish Engulfing': ([UP, (104.1, 104.2, 99.5, 99.6)], [UP, (104.1, 104.2, 100.5, 101)]),
    'Piercing': ([DOWN, (99.7, 103.2, 99.6, 103)], [DOWN, (99.7, 101.6, 99.6, 101.5)]),
    'Dark Cloud': ([UP, (104.3, 104.4, 100.8, 101)], [UP, (104.3, 104.4, 102.4, 102.5)]),
    'Bullish Harami': ([DOWN, (101, 101.7, 100.9, 101.5)], [DOWN, (99.5, 101.2, 99.4, 101)]),
    'Bearish Harami': ([UP, (103, 103.1, 102.3, 102.5)], [UP, (104.5, 104.6, 102.8, 103)]),
    'Tweezer Bottom': ([DOWN, (100, 103.2, 99.8, 103)], [DOWN, (100, 103.2, 98.8, 103)]),
    'Tweezer Top': ([UP, (104, 104.2, 100.8, 101)], [UP, (104, 105.2, 100.8, 101)]),
    'Morning Star': ([DOWN, (99.6, 100, 99.4, 99.8), (100, 103.2, 99.9, 103)], [DOWN, (99.6, 100, 99.4, 99.8), (100, 101.6, 99.9, 101.5)]),
    'Evening Star': ([UP, (104.2, 104.6, 104, 104.4), (104, 104.1, 100.8, 101)], [UP, (104.2, 104.6, 104, 104.4), (104, 104.1, 102.4, 102.5)]),
    'Three White Soldiers': ([(100, 102.1, 99.9, 102), (101, 103.1, 100.9, 103), (102, 104.1, 101.9, 104)],
                             [(100, 102.1, 99.9, 102), (101, 103.1, 100.9, 103), (103, 103.1, 100.9, 101)]),
    'Three Black Crows': ([(104, 104.1, 101.9, 102), (103, 103.1, 100.9, 101), (102, 102.1, 99.9, 100)],
                          [(104, 104.1, 101.9, 102), (103, 103.1, 100.9, 101), (101, 103.1, 100.9, 103)]),
    'Three Inside Up': ([DOWN, (101, 101.7, 100.9, 101.5), (101.6, 104.6, 101.5, 104.5)], [DOWN, (101, 101.7, 100.9, 101.5), (101.6, 103.6, 101.5, 103.5)]),
    'Three Inside Down': ([UP, (103, 103.1, 102.3, 102.5), (102.4, 102.5, 99.4, 99.5)], [UP, (103, 103.1, 102.3, 102.5), (102.4, 102.5, 100.4, 100.5)]),
}
RISING, FALLING = [60+i for i in range(35)], [150-i for i in range(35)]
BOWL = [90+10*((i-20)/20)**2 for i in range(41)]


def line(values):
    return daily([(v, v+.1, v-.1, v) for v in values])


def dry(bars):
    return tuple(replace(x, volume=10000 if i > len(bars)-7 else 100000) for i, x in enumerate(bars))


def session(skip=(), last=(100, 102.2, 99.9, 102)):
    old, start = datetime(2026, 11, 20, 9, 15, tzinfo=IST), datetime(2026, 11, 23, 9, 15, tzinfo=IST)
    rows = [(old+timedelta(minutes=5*i), (100, 101, 99, 100)) for i in range(30)]
    rows += [(start+timedelta(minutes=5*i), (100, 101, 99, 100)) for i in range(3) if i not in skip]
    rows.append((start+timedelta(minutes=15), last))
    return tuple(Bar(t, t+timedelta(minutes=5), *v, 300000 if n == len(rows)-1 else 100000) for n, (t, v) in enumerate(rows))


RANGES = daily([(100, 102, 98, 100)]*270+[(100, 101, 99, 100), (100, 100.5, 99.5, 100), (103, 104, 102, 103)])
SAME = daily([(100, 102, 98, 100)]*40)
CHARTS = {  # name: (positive bars, near-miss bars)
    'Double Top': (path([105, 95, 105, 100]), path([105, 95, 109, 100])),
    'Double Bottom': (path([95, 105, 95, 100]), path([95, 105, 91, 100])),
    'Triple Top': (path([105, 95, 105, 95, 105, 100]), path([105, 95, 105, 95, 109, 100])),
    'Triple Bottom': (path([95, 105, 95, 105, 95, 100]), path([95, 105, 95, 105, 91, 100])),
    'Head and Shoulders': (path([105, 95, 112, 95, 105, 100]), path([105, 95, 105, 95, 105, 100])),
    'Inverse Head and Shoulders': (path([95, 105, 88, 105, 95, 100]), path([95, 105, 95, 105, 95, 100])),
    'Ascending Triangle': (path([110, 95, 110, 98, 110, 101, 110, 103]), path([110, 95, 113, 98, 116, 101, 119, 104])),
    'Descending Triangle': (path([105, 90, 102, 90, 99, 90, 97, 90]), path([105, 90, 102, 87, 99, 84, 96, 81])),
    'Symmetrical Triangle': (path([110, 90, 108, 92, 106, 94, 104, 96]), path([110, 90, 110, 90, 110, 90, 110, 90])),
    'Rectangle': (path([110, 90, 110, 90, 110, 90, 110, 90]), path([110, 90, 108, 92, 106, 94, 104, 96])),
    'Rising Wedge': (path([110, 100, 112, 104, 114, 108, 116, 112]), path([110, 100, 116, 101, 122, 102, 128, 103])),
    'Falling Wedge': (path([110, 100, 106, 98, 102, 96, 98, 94]), path([110, 100, 109, 94, 108, 88, 107, 82])),
    'Bull Flag': (path([110, 105, 109, 104, 108, 103, 107, 102], RISING), path([110, 105, 109, 104, 108, 103, 107, 102], FALLING)),
    'Bear Flag': (path([90, 95, 91, 96, 92, 97, 93, 98], FALLING), path([90, 95, 91, 96, 92, 97, 93, 98], RISING)),
    'Bull Pennant': (path([110, 100, 109, 101, 108, 102, 107, 103], RISING), path([110, 100, 109, 101, 108, 102, 107, 103], FALLING)),
    'Bear Pennant': (path([100, 90, 99, 91, 98, 92, 97, 93], FALLING), path([100, 90, 99, 91, 98, 92, 97, 93], RISING)),
    'VCP': (dry(path([90, 110, 95, 109, 99, 108, 103, 107])), dry(path([100, 104, 98, 108, 94, 114, 90, 110]))),
    'Rounding Bottom': (line(BOWL+[100.2]), line([90+i*.25 for i in range(42)])),
    'Cup and Handle': (line(BOWL+[99, 98, 98.5, 99, 101]), line(BOWL+[97, 95, 94, 95, 101])),
    'Darvas Box': (path([105, 95, 105, 100]), line([100+i for i in range(50)])),
    '52-week Breakout': (RANGES, RANGES[-200:]),
    'All-time High Breakout': (RANGES, RANGES),  # The near miss is missing evidence, not a different shape.
    'NR4': (RANGES, SAME), 'NR7': (RANGES, SAME), 'Inside Bar': (RANGES, SAME),
    'Opening Range Breakout': (session(), session(skip=(0,))),
}


def candle_names(bars, config=PatternConfig()):
    return {s.name for s in candle_shapes(bars, len(bars)-1, 2, config)}


def chart_names(name, bars, positive=True):
    return {s.name for s in chart_shapes(bars, '5m' if name == 'Opening Range Breakout' else 'daily', 2, CFG,
                                         Context(all_time_history=positive and name == 'All-time High Breakout'))}


def every():
    for name, (yes, _) in CANDLES.items():
        yield name, daily(flat()+yes), 'daily'
    for name, (yes, _) in CHARTS.items():
        yield name, yes, '5m' if name == 'Opening Range Breakout' else 'daily'

class FixtureTests(unittest.TestCase):
    def test_every_catalogue_pattern_has_both_fixtures(self):
        self.assertEqual(set(CANDLES), set(CANDLE_NAMES))
        self.assertEqual(set(CHARTS), set(CHART_NAMES))

    def test_candles_detect_the_shape_and_reject_the_near_miss(self):
        for name, (yes, no) in CANDLES.items():
            with self.subTest(name=name):
                self.assertIn(name, candle_names(daily(flat()+yes)))
                self.assertNotIn(name, candle_names(daily(flat()+no)))

    def test_charts_detect_the_shape_and_reject_the_near_miss(self):
        for name, (yes, no) in CHARTS.items():
            with self.subTest(name=name):
                self.assertIn(name, chart_names(name, yes))
                self.assertNotIn(name, chart_names(name, no, positive=False))

class HostileCandleTests(unittest.TestCase):
    def test_nan_or_impossible_candle_is_refused_for_every_pattern(self):
        for name, bars, frame in every():
            with self.subTest(name=name):
                for change in (dict(close=float('nan')), dict(volume=float('inf')), dict(low=bars[-1].high+1), dict(open=-1.)):
                    with self.assertRaises(ValueError):
                        scan(bars[:-1]+(replace(bars[-1], **change),), frame, bars[-1].closed_at, CFG)

    def test_short_history_never_produces_a_pattern(self):
        for name, bars, frame in every():
            with self.subTest(name=name):
                self.assertEqual(scan(bars[-12:], frame, bars[-1].closed_at, CFG), ())

    def test_circuit_locked_or_zero_volume_last_candle_never_confirms(self):
        for name, bars, frame in every():
            price = bars[-1].close
            locked = replace(bars[-1], open=price, high=price, low=price, close=price, circuit_locked=True)
            for last in (locked, replace(bars[-1], volume=0)):
                with self.subTest(name=name):
                    found = scan(bars[:-1]+(last,), frame, bars[-1].closed_at, CFG)
                    self.assertFalse([p.pattern for p in found if p.confirmed or p.entry is not None])

    def test_zero_range_candle_has_no_candlestick_shape(self):
        for name, (yes, _) in CANDLES.items():
            with self.subTest(name=name):
                price = yes[-1][3]
                self.assertEqual(candle_names(daily(flat()+yes[:-1]+[(price,)*4])), set())

    def test_equal_highs_and_lows_are_not_narrow_or_inside(self):
        names = chart_names('NR4', SAME)
        self.assertFalse(names & {'NR4', 'NR7', 'Inside Bar'})

    def test_price_gap_between_candles_keeps_plans_ordered(self):
        for gap in (.8, 1.25):
            bars = daily(flat()+[tuple(v*gap for v in (100, 101, 99, 100))]*2)
            for p in scan(bars, 'daily', bars[-1].closed_at, CFG):
                if p.confirmed:
                    sign = 1 if p.direction == 'BUY' else -1
                    self.assertGreater(sign*(p.entry-p.stop), 0)
                    self.assertGreater(sign*(p.target-p.entry), 0)

    def test_missing_intraday_candle_blocks_confirmation(self):
        bars = session()
        broken = bars[:31]+bars[32:]
        self.assertFalse(any(p.confirmed and p.pattern == 'Opening Range Breakout' for p in scan(broken, '5m', broken[-1].closed_at, CFG)))


if __name__ == '__main__':
    unittest.main()