"""Phase 10: trap and trend-change checks from the chart's own candles (engine/signals.py)."""
import random
import unittest

from chartgen import random_candles, render
from engine import overlay, signals as SG
from engine.enrich import link_reading, picture_signals
from engine.store import Store
from engine.vision.reader import read_picture
from test_coords import PARSED, FakeLink, app_rows, levels_body


def bars(rows):
    """[(o, h, l, c), ...] -> the series."""
    o, h, l, c = (list(x) for x in zip(*rows))
    return SG.series(o, h, l, c)


def run(S):
    kn = SG.Known(S)
    return {j: SG.events(S, j, kn) for j in range(1, S['n'])}


def kinds(ev, j):
    return [e['kind'] for e in ev.get(j, [])]


def base(n=30, start=100.0):
    """A gentle zig-zag so swing points exist."""
    out, p = [], start
    for i in range(n):
        step = 0.6 if (i // 4) % 2 == 0 else -0.5
        o, c = p, p+step
        out.append((o, max(o, c)+0.3, min(o, c)-0.3, c))
        p = c
    return out


class Checks(unittest.TestCase):
    def test_bull_trap_and_sweep(self):
        rows = base()
        S = bars(rows)
        hs = [s for s in S['swings'] if s['kind'] == 'H']
        top = max(s['price'] for s in hs[-2:])
        last = rows[-1][3]
        rows += [(last, top+0.2, last-0.2, top-1.0), (top-1.0, top+1.2, top-1.1, top+0.8),   # closes above the swing high ...
                 (top+0.8, top+0.9, top-1.5, top-1.2)]                                       # ... and back below: a bull trap
        ev = run(bars(rows))
        self.assertIn('BULL TRAP', kinds(ev, len(rows)-1))
        trap = next(e for e in ev[len(rows)-1] if e['kind'] == 'BULL TRAP')
        self.assertEqual(trap['dir'], -1)
        self.assertAlmostEqual(trap['level'], top+1.2)                                       # the trap's extreme
        rows2 = base()
        S2 = bars(rows2)
        sh = [s for s in S2['swings'] if s['kind'] == 'H'][-1]['price']
        p = rows2[-1][3]
        rows2 += [(p, p+0.1, p-0.3, p-0.2), (sh-0.6, sh+2.0, sh-0.8, sh-0.5)]                 # long wick through, close back below
        self.assertIn('SWEEP HIGH', kinds(run(bars(rows2)), len(rows2)-1))

    def test_compression_and_its_breakout(self):
        rows = base(40)
        p = rows[-1][3]
        rows += [(p, p+0.05, p-0.05, p+0.01) for _ in range(8)]                              # ranges shrink to a tenth
        ev = run(bars(rows))
        self.assertIn('COMPRESSION', kinds(ev, len(rows)-1))
        hi = max(r[1] for r in rows[-10:])
        rows.append((p, hi+1.0, p-0.02, hi+0.8))
        self.assertIn('COMPRESSION BREAKOUT UP', kinds(run(bars(rows)), len(rows)-1))

    def test_extended_and_change_of_character(self):
        rows = base(40)
        p = rows[-1][3]
        for _ in range(6):
            rows.append((p, p+3.2, p-0.1, p+3.0))
            p += 3.0
        self.assertIn('EXTENDED', kinds(run(bars(rows)), len(rows)-1))
        up, p = [], 100.0
        for leg in (6, -3, 6, -3, 6, -3):                                                     # higher highs and higher lows
            for _ in range(4):
                step = leg/4
                up.append((p, max(p, p+step)+0.2, min(p, p+step)-0.2, p+step))
                p += step
        S = bars(up)
        hl = [s for s in S['swings'] if s['kind'] == 'L' and s['known'] < len(up)][-1]['price']
        up.append((p, p+0.1, hl-1.5, hl-1.0))
        self.assertIn('CHOCH DOWN', kinds(run(bars(up)), len(up)-1))

    def test_no_check_looks_ahead(self):
        rnd = random.Random(7)
        rows, p = [], 100.0
        for _ in range(220):
            o = p
            c = o + rnd.gauss(0, 1)
            rows.append((o, max(o, c)+abs(rnd.gauss(0, .5)), min(o, c)-abs(rnd.gauss(0, .5)), c))
            p = c
        full = run(bars(rows))
        for j in range(40, 219, 7):
            part = run(bars(rows[:j+1]))
            self.assertEqual([(e['kind'], e['dir']) for e in part.get(j, [])], [(e['kind'], e['dir']) for e in full.get(j, [])], j)

    def test_verdicts_follow_the_timeframe(self):
        self.assertTrue(SG.verdict('BEAR TRAP', '1D')['works'])
        self.assertFalse(SG.verdict('BEAR TRAP', '15m')['works'])
        self.assertFalse(SG.verdict('CHOCH UP', '1D')['works'])
        self.assertIn('Not tested', SG.verdict('SWEEP LOW', '1W')['line'])
        self.assertIn('lost', SG.TESTED)


class OnThePicture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=9)
        cls.data, _ = render(cls.candles)
        cls.rows = app_rows(cls.candles)

    def test_every_reading_gets_them_with_or_without_the_app(self):
        for link in (None, FakeLink(self.rows, levels_body(self.candles), down=True)):
            r = read_picture(self.data)
            link_reading(r, PARSED, link)
            s = r['signals']
            self.assertEqual(s['status'], 'READ')
            self.assertIn('without the BharatSignal app', s['source'])
            self.assertIn(s['context']['trend'], ('up-trend', 'down-trend', 'range'))
            self.assertEqual(Store.summary(r)['signals']['status'], 'READ')

    def test_placed_and_drawn(self):
        r = read_picture(self.data)
        s = picture_signals(r, '5m')
        r['signals'] = dict(s, items=s['items'] or [dict(kind='SWEEP LOW', dir=1, level=r['candles']['items'][-2]['l'], x=r['candles']['items'][-2]['x'],
                                                         y=100.0, y_low=None, y_high=None, tested=SG.verdict('SWEEP LOW', '5m'))])
        shapes = [x for x in overlay.build(r)['shapes'] if x['layer'] == 'signals']
        self.assertTrue(shapes)
        self.assertIn('watch-only', shapes[0]['label']) if shapes[0]['type'] == 'seg' else None


if __name__ == '__main__':
    unittest.main()
