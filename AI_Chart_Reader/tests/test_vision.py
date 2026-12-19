"""Picture reading scored against charts with KNOWN prices (tests/chartgen.py): price scale, current price, candles,
volume, indicator lines, cross-checks, and DATA INSUFFICIENT when the picture does not show enough."""
import io
import statistics
import unittest

from PIL import Image

from chartgen import random_candles, render
from engine.vision import ocr
from engine.vision.reader import read_picture
from engine.vision.scale import fit, numeric_texts


def score(reading, truth):
    """Per-candle pixel errors of open/high/low/close (candles partly hidden by writing are left out)."""
    pp = reading['price_scale']['price_per_px']
    items = reading['candles']['items']
    errs, wrong_dir, matched = [], 0, 0
    for c in truth['candles']:
        m = min(items, key=lambda d: abs(d['x'] - c['x']))
        if abs(m['x'] - c['x']) > 2 or m.get('partly_hidden'):
            continue
        matched += 1
        wrong_dir += (m['dir'] == 'up') != c['up']
        errs += [abs(m[k] - c[k]) / pp for k in 'ohlc' if m[k] is not None]
    errs.sort()
    return {'matched': matched, 'wrong_dir': wrong_dir, 'mean_px': statistics.mean(errs),
            'p95_px': errs[int(0.95 * (len(errs) - 1))], 'n': len(truth['candles'])}


CASES = {
    'light, see-through volume': {},
    'dark, volume pane': dict(theme='dark', volume='pane', pitch=8, body=5),
    'kite, Indian commas, RSI pane': dict(theme='kite', style='indian', ema2_n=50, sub_pane=True, volume=None),
    'two decimals, large': dict(style='plain', decimals=2, width=1200, height=640),
    'small font, small chart': dict(font_size=10, width=700, height=380, pitch=9, body=5),
    'wide candles, no price tag': dict(pitch=18, body=13, theme='dark', tag=False),
    'log scale': dict(log=True, pitch=5, body=3),
}


class KnownChartTests(unittest.TestCase):
    """Every chart style: scale within 1 %, every candle found and the right colour, prices within a pixel or two."""

    def test_known_charts(self):
        for k, (name, kw) in enumerate(CASES.items()):
            with self.subTest(name):
                data, truth = render(random_candles(160, seed=11 + k), **kw)
                r = read_picture(data)
                self.assertEqual(r['status'], 'READ', r.get('reason'))
                sc = r['price_scale']
                if truth['price_per_px']:
                    self.assertEqual(sc['scale'], 'linear')
                    self.assertAlmostEqual(sc['price_per_px'], truth['price_per_px'], delta=0.01 * truth['price_per_px'])
                else:
                    self.assertEqual(sc['scale'], 'log')
                got = score(r, truth)
                self.assertGreaterEqual(got['matched'], 0.95 * got['n'], got)
                self.assertEqual(got['wrong_dir'], 0, got)
                self.assertLess(got['mean_px'], 0.8, got)
                self.assertLess(got['p95_px'], 2.01, got)
                cur = r['current_price']
                if kw.get('tag', True):
                    self.assertEqual(cur['status'], 'READ')
                    self.assertEqual(cur['basis'], 'observed')
                    self.assertAlmostEqual(cur['value'], round(truth['current'], 2), places=2)
                else:
                    self.assertEqual(cur['status'], 'DATA INSUFFICIENT')      # never filled in from the candles
                for line in truth['lines']:
                    near = [ln for ln in r['lines'] if abs(ln['last_value'] - line['last']) <= 3 * sc['price_per_px']]
                    self.assertTrue(near, (line['last'], [ln['last_value'] for ln in r['lines']]))
                self.assertGreaterEqual(r['confidence'], 80)

    def test_volume_overlay_and_own_pane(self):
        data, truth = render(random_candles(120, seed=5))
        vol = read_picture(data)['volume']
        self.assertEqual((vol['status'], vol['placement']), ('READ', 'see-through, inside the price pane'))
        self.assertGreaterEqual(vol['matched_to_candles'], 0.95 * len(truth['candles']))
        self.assertIn('relative only', vol['basis'])                      # no absolute volume is claimed
        data, truth = render(random_candles(120, seed=6), volume='pane', theme='dark')
        r = read_picture(data)
        self.assertEqual(r['volume']['placement'], 'own pane')
        self.assertLess(r['layout']['price_pane'][3], truth['plot_h'])  # the price pane stops at the volume pane

    def test_lower_pane_labels_do_not_bend_the_scale(self):
        data, truth = render(random_candles(120, seed=7), sub_pane=True, volume=None)
        sc = read_picture(data)['price_scale']
        unused = {t['text'] for t in sc['labels'] if not t['used']}
        self.assertTrue({'70', '30'} <= unused | {t['text'] for t in sc['labels']})
        self.assertNotIn('70', {t['text'] for t in sc['labels'] if t['used']})
        self.assertAlmostEqual(sc['price_per_px'], truth['price_per_px'], delta=0.01 * truth['price_per_px'])

    def test_jpeg_pictures_still_read(self):
        data, truth = render(random_candles(160, seed=56), fmt='jpeg')
        r = read_picture(data)
        self.assertEqual(r['current_price']['value'], round(truth['current'], 2))
        got = score(r, truth)
        self.assertGreaterEqual(got['matched'], 0.9 * got['n'])
        self.assertEqual(got['wrong_dir'], 0)
        self.assertLess(got['mean_px'], 2.5, got)


class BrowserPictureTests(unittest.TestCase):
    """A real Edge screenshot of tests/fixtures/truth_chart.html (seed 77), drawn by the browser's canvas."""

    def test_browser_drawn_chart(self):
        from pathlib import Path
        from chartgen import canvas_page_data
        _, truth = canvas_page_data(random_candles(160, seed=77))
        data = (Path(__file__).parent / 'fixtures' / 'browser_canvas_chart.png').read_bytes()
        r = read_picture(data, {})
        self.assertEqual(r['status'], 'READ')
        self.assertEqual(r['current_price']['value'], truth['current'])
        # the EMA is drawn soft (anti-aliased): its lighter edge shades are one line, not three
        self.assertEqual(len(r['lines']), 1, [(ln['colour'], ln['cover']) for ln in r['lines']])
        self.assertLess(abs(r['lines'][0]['last_value'] - truth['ema_last']) / truth['price_per_px'], 3)
        pp = r['price_scale']['price_per_px']
        errs = []
        for c in truth['candles']:
            m = min(r['candles']['items'], key=lambda d: abs(d['x'] - (c['x'] + 0.5)))
            if abs(m['x'] - (c['x'] + 0.5)) <= 2 and not m.get('partly_hidden'):
                errs += [abs(m[k] - c[k]) / pp for k in 'ohlc']
        self.assertGreater(len(errs), 0.9 * 4 * len(truth['candles']))
        self.assertLess(statistics.mean(errs), 1.0)


class CrossCheckTests(unittest.TestCase):
    def setUp(self):
        self.data, self.truth = render(random_candles(140, seed=21))
        last = self.truth['candles'][-1]
        self.legend = {'basis': 'observed', 'source': 'chart legend', 'open': round(last['o'], 2), 'high': round(last['h'], 2),
                       'low': round(last['l'], 2), 'close': round(last['c'], 2)}

    def checks(self, r):
        return {c['what']: c['ok'] for c in r['cross_checks']}

    def test_matching_legend_passes(self):
        r = read_picture(self.data, {'legend_ohlc': self.legend, 'pointer_over_chart': False})
        got = self.checks(r)
        for name in ('Last candle high vs chart legend', 'Last candle low vs chart legend',
                     'Last candle open vs chart legend', 'Last candle close vs chart legend', 'Price tag vs legend close',
                     'Price tag sits at its own price on the fitted scale', 'Price tag level matches the last candle close'):
            self.assertIs(got.get(name), True, (name, r['cross_checks']))

    def test_wrong_legend_is_flagged_not_hidden(self):
        pp = self.truth['price_per_px']
        wrong = dict(self.legend, close=round(self.legend['close'] + 40 * pp, 2))
        good = read_picture(self.data, {'legend_ohlc': self.legend})
        bad = read_picture(self.data, {'legend_ohlc': wrong})
        self.assertIs(self.checks(bad)['Last candle close vs chart legend'], False)
        self.assertLess(bad['confidence'], good['confidence'])
        self.assertLessEqual(bad['confidence'], 60)                  # the page disagrees: never sounds sure
        self.assertTrue(any('legend disagree' in w for w in bad['warnings']))
        self.assertEqual(good['warnings'], [])

    def test_mouse_over_chart_skips_the_legend_check(self):
        r = read_picture(self.data, {'legend_ohlc': self.legend, 'pointer_over_chart': True})
        self.assertIsNone(self.checks(r)['Legend vs last candle'])

    def test_line_named_from_the_legend_colour(self):
        line = self.truth['lines'][0]
        meta = {'texts': {'colored_texts': [{'text': f"{line['last']:,.2f}", 'color': list(line['colour']),
                                             'row': f"EMA 20 close {line['last']:,.2f}"}]}}
        r = read_picture(self.data, {'pointer_over_chart': False}, meta)
        named = [ln for ln in r['lines'] if ln.get('name')]
        self.assertEqual(named[0]['name'], 'EMA 20 close')
        self.assertIs(self.checks(r)['Line EMA 20 close vs its legend value'], True)


class InsufficientTests(unittest.TestCase):
    def png(self, draw):
        img = Image.new('RGB', (800, 450), (255, 255, 255))
        draw(img)
        buf = io.BytesIO()
        img.save(buf, 'PNG')
        return buf.getvalue()

    def test_blank_picture(self):
        r = read_picture(self.png(lambda img: None))
        self.assertEqual(r['status'], 'DATA INSUFFICIENT')
        self.assertIn('price', r['reason'])
        self.assertEqual(r['confidence'], 0)

    def test_text_page_is_not_a_chart(self):
        from PIL import ImageDraw
        from chartgen import font

        def draw(img):
            d = ImageDraw.Draw(img)
            for i, line in enumerate(['Order book', 'Bid 120 Ask 121', 'Positions closed', 'Total 4,500']):
                d.text((40, 40 + 40 * i), line, fill=(0, 0, 0), font=font(16))
        self.assertEqual(read_picture(self.png(draw))['status'], 'DATA INSUFFICIENT')

    def test_not_a_picture(self):
        self.assertEqual(read_picture(b'not a picture')['status'], 'DATA INSUFFICIENT')
        self.assertEqual(read_picture(b'')['status'], 'DATA INSUFFICIENT')


class TextTests(unittest.TestCase):
    def test_axis_numbers(self):
        self.assertEqual(ocr.axis_number('24,400'), (24400.0, 0))
        self.assertEqual(ocr.axis_number('1,24,400.50'), (124400.5, 2))
        self.assertEqual(ocr.axis_number('24400.00'), (24400.0, 2))
        self.assertEqual(ocr.axis_number('−12.5'), (-12.5, 1))
        self.assertEqual(ocr.axis_number('24,4O0'), (24400.0, 0))         # O read for 0
        for text in ('1.2M', '45%', '10:15', 'NIFTY', '', 'O24,123.45'):
            self.assertIsNone(ocr.axis_number(text), text)
        self.assertTrue(ocr.is_time_label('10:15') and ocr.is_time_label('Sep') and ocr.is_time_label('2025'))
        self.assertFalse(ocr.is_time_label('24,400'))

    def test_comma_read_as_full_stop_is_recovered(self):
        rows = [('26,000', 100), ('26.500', 50), ('25,500', 150), ('25,000', 200)]
        texts = [{'text': t, 'conf': 0.9, 'x0': 0, 'x1': 40, 'y0': y - 5, 'y1': y + 5, 'cx': 20, 'cy': y} for t, y in rows]
        labels = numeric_texts(texts)
        for t in labels:
            t['y'] = t['cy']
        scale, inliers, outliers, rms = fit(labels)
        self.assertEqual(len(inliers), 4)
        self.assertAlmostEqual(scale.price(50), 26500, places=3)
        self.assertEqual(next(t for t in labels if t['text'] == '26.500')['read_as'], 26.5)


if __name__ == '__main__':
    unittest.main()
