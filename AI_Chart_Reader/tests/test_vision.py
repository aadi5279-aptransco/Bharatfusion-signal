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


class CandleGridTests(unittest.TestCase):
    """Found on live TradingView charts on 21 Dec 2026: of about 160 candles 5 px wide, only 11 were kept ("dropped off
    the grid": 156), so every picture-only drawing and trap check said DATA INSUFFICIENT. The grid was measured from the
    right-most piece, which was the 1 px edge of the price tag, and with a rounded spacing (12 px for a true 12.12)."""

    @staticmethod
    def picture(stretch=1.0, sliver=True):
        data, truth = render(random_candles(220, seed=7), width=1150, height=560, pitch=6, body=5)
        img = Image.open(io.BytesIO(data)).convert('RGB')
        if stretch != 1.0:                            # a display scale: the spacing is no longer a whole pixel
            img = img.resize((round(img.width * stretch), img.height), Image.NEAREST)
        if sliver:                                    # 1 px of a green price tag near the pane's right edge, off the grid
            x = round((truth['plot_w'] - 7) * stretch)
            green = tuple(int(truth['colours']['up'].lstrip('#')[i:i + 2], 16) for i in (0, 2, 4)) \
                if isinstance(truth['colours']['up'], str) else tuple(truth['colours']['up'])
            for y in range(240, 262):
                img.putpixel((x, y), green)
        out = io.BytesIO()
        img.save(out, 'PNG')
        return out.getvalue(), truth

    def test_fractional_spacing_and_a_stray_sliver(self):
        data, truth = self.picture(stretch=1.0217)
        c = read_picture(data)['candles']
        self.assertGreaterEqual(c['count'], len(truth['candles']) - 2, c.get('dropped_off_grid'))
        self.assertLessEqual(c['dropped_off_grid'], 2)
        self.assertAlmostEqual(c['pitch_px'], 6 * 1.0217, delta=0.05)
        self.assertNotIn('1-2 px wide', c.get('warning') or '')

    def test_sliver_is_not_the_last_candle(self):
        data, truth = self.picture()
        c = read_picture(data)['candles']
        self.assertEqual(c['count'], len(truth['candles']))
        self.assertGreaterEqual(c['slivers_left_out'], 1)
        self.assertGreaterEqual(c['items'][-1]['w_px'], 4)

    def test_grid_fit_alone(self):
        from engine.vision.candles import _on_grid
        pieces = [{'cx': 3.0 + 12.15 * k, 'w': 9} for k in range(60)] + [{'cx': 3.0 + 12.15 * 59.5, 'w': 1}]
        kept, pitch, dropped = _on_grid(sorted(pieces, key=lambda c: c['cx']), 12.0, 9)
        self.assertEqual((len(kept), dropped), (60, 1))
        self.assertAlmostEqual(pitch, 12.15, delta=0.01)

    def test_grid_fit_over_hundreds_of_candles(self):
        """Seen live on Dhan, 29 Dec 2026: 349 candles 4.227 px apart were measured as 3.44 px, so none got its time."""
        from engine.vision.candles import _on_grid
        for true in (3.493, 4.23, 4.379, 6.13):
            for start in (0.0, 2.2):
                pieces = [{'cx': float(round(start + true * k)), 'w': 3} for k in range(int(1470 / true))]
                kept, pitch, dropped = _on_grid(pieces, 4.0 if true < 5 else 6.0, 3)
                self.assertAlmostEqual(pitch, true, delta=0.005)
                self.assertEqual(dropped, 0)

    def test_touching_candles_are_counted_one_by_one(self):
        """At 3.5 px neighbours of one colour touch: 6 px wide, taken for one piece off the grid (69 of 308 on Dhan's chart)."""
        import numpy as np
        from engine.vision.candles import find_candles
        from engine.coords import Map
        rng, n, up, down = np.random.default_rng(5), 380, (8, 153, 129), (242, 54, 69)
        img = np.full((400, 1400, 3), 255, np.uint8)
        y = 200 + np.cumsum(rng.integers(-6, 7, n)).clip(-150, 150)
        for k in range(n):
            x, h = round(20 + 3.493 * k), int(rng.integers(8, 24))
            img[y[k]:y[k] + h, x:x + 3] = up if k % 5 in (0, 3) else down        # one touching pair in five
        got = find_candles(img, Map('linear', 1000.0, -0.5))[0]
        self.assertAlmostEqual(got['pitch_px'], 3.49, delta=0.01)
        self.assertGreaterEqual(got['count'], n - 6)
        self.assertLessEqual(got['count'], n)


class PriceTagAmongIndicatorTagsTests(unittest.TestCase):
    """Seen live on Angel One, 21 Dec 2026: six tags on the price scale (Ichimoku, EMA, OI profile and the price). The
    price tag's pastel teal was close to an Ichimoku line's green, so it was handed to that line and an Ichimoku value
    was read as the current price. The price tag is the one at the last candle's close."""

    def test_price_tag_is_the_one_at_the_last_close(self):
        import chartgen
        from PIL import ImageDraw
        chartgen.THEMES['angel'] = dict(chartgen.THEMES['light'], line=(122, 188, 125))
        try:
            data, truth = render(random_candles(120, seed=11), theme='angel', tag=False, width=1000, height=560)
        finally:
            del chartgen.THEMES['angel']
        img = Image.open(io.BytesIO(data)).convert('RGB')
        d, fnt = ImageDraw.Draw(img), chartgen.font(12)
        close = truth['candles'][-1]['c']
        lows, highs = [c['l'] for c in truth['candles']], [c['h'] for c in truth['candles']]
        other = close + 0.3 * (max(highs) - min(lows)) if close < (max(highs) + min(lows)) / 2 else close - 0.3 * (max(highs) - min(lows))

        def tag(price, fill):
            y = truth['f'](price)
            d.rectangle([truth['plot_w'], round(y - 10), img.width - 1, round(y + 10) - 1], fill=fill)
            d.text((truth['plot_w'] + 8, y), f'{price:,.2f}', fill=(19, 23, 34), font=fnt, anchor='lm')
        tag(other, (250, 161, 164))           # an indicator's tag, pink, nowhere near the last close
        tag(close, (131, 204, 192))           # the price tag, pastel teal like the indicator line's green
        out = io.BytesIO()
        img.save(out, 'PNG')
        cur = read_picture(out.getvalue())['current_price']
        self.assertEqual(cur['status'], 'READ', cur.get('reason'))
        self.assertAlmostEqual(cur['value'], round(close, 2), delta=0.011)

    def dhan_like(self, price_tag=True, lower_tag=True):
        """Seen live on Dhan's chart, 29 Dec 2026: tags hardly wider than their text, a pivot tag further up, and an
        indicator in the pane below with its own tag (-3.67). That tag, and once the pivot's, was read as the price."""
        import chartgen
        from PIL import ImageDraw
        data, truth = render(random_candles(120, seed=11), tag=False, width=1000, height=560, sub_pane=True, ema_n=None)
        img = Image.open(io.BytesIO(data)).convert('RGB')
        d, fnt = ImageDraw.Draw(img), chartgen.font(12)
        close = truth['candles'][-1]['c']
        lows, highs = [c['l'] for c in truth['candles']], [c['h'] for c in truth['candles']]
        other = close + 0.3 * (max(highs) - min(lows)) if close < (max(highs) + min(lows)) / 2 else close - 0.3 * (max(highs) - min(lows))

        def tag(y, text, fill, wider=0):
            w = d.textlength(text, font=fnt) + wider
            d.rectangle([truth['plot_w'] + 5, round(y - 9), truth['plot_w'] + 10 + w, round(y + 9)], fill=fill)
            d.text((truth['plot_w'] + 8, y), text, fill=(255, 255, 255), font=fnt, anchor='lm')
        tag(truth['f'](other), f'{other:,.2f}', (200, 110, 40))
        tag(truth['f'](other) + 60, f'{other + 1:,.2f}', (120, 60, 200))         # pushed away from its own place
        if price_tag:
            tag(truth['f'](close), f'{close:,.2f}', truth['colours']['up' if truth['last_up'] else 'down'])
        if lower_tag:
            tag((truth['pane_h'] + truth['plot_h']) / 2, '-3.67', (128, 0, 0), wider=12)
        out = io.BytesIO()
        img.save(out, 'PNG')
        return read_picture(out.getvalue()), round(close, 2)

    def test_tags_no_wider_than_their_text(self):
        got, close = self.dhan_like()
        self.assertEqual(got['current_price']['status'], 'READ', got['current_price'].get('reason'))
        self.assertAlmostEqual(got['current_price']['value'], close, delta=0.011)

    def test_border_is_found_when_the_pane_below_starts_with_a_label(self):
        """Seen live on Dhan, 29 Dec 2026: the lower pane's top label (200.00) stood just under the border, snapped onto
        it, and the border was skipped as a grid line, so the indicator's bars were read as candles."""
        import chartgen
        from PIL import ImageDraw
        data, truth = render(random_candles(120, seed=11), width=1000, height=560, sub_pane=True, ema_n=None)
        img = Image.open(io.BytesIO(data)).convert('RGB')
        d, fnt = ImageDraw.Draw(img), chartgen.font(12)
        d.text((truth['plot_w'] + 8, truth['pane_h'] + 5), '200.00', fill=(19, 23, 34), font=fnt, anchor='lm')
        out = io.BytesIO()
        img.save(out, 'PNG')
        got = read_picture(out.getvalue())
        self.assertAlmostEqual(got['layout']['price_pane'][3], truth['pane_h'], delta=2)
        self.assertAlmostEqual(got['current_price']['value'], round(truth['candles'][-1]['c'], 2), delta=0.011)

    def test_border_through_the_label_of_the_pane_below(self):
        """Seen live on Dhan's NIFTY chart, 29 Dec 2026: the border cut the lower pane's top label (150.00) in half, was
        skipped as a grid line, and the Squeeze Momentum bars were read as candles. A grid line there is still no border."""
        import chartgen
        from PIL import ImageDraw
        data, truth = render(random_candles(120, seed=11), width=1000, height=560, sub_pane=True, ema_n=None)
        for name, colour, border in (('border', None, truth['pane_h']), ('grid line', chartgen.THEMES['light']['grid'], None)):
            with self.subTest(name):
                img = Image.open(io.BytesIO(data)).convert('RGB')
                d, fnt = ImageDraw.Draw(img), chartgen.font(12)
                if colour:
                    d.line([(0, truth['pane_h']), (truth['plot_w'] - 1, truth['pane_h'])], fill=colour)
                d.text((truth['plot_w'] + 8, truth['pane_h'] + 2), '150.00', fill=(19, 23, 34), font=fnt, anchor='lm')
                out = io.BytesIO()
                img.save(out, 'PNG')
                pane = read_picture(out.getvalue())['layout']['price_pane']
                if border is None:
                    self.assertGreater(pane[3], truth['pane_h'] + 20)
                else:
                    self.assertAlmostEqual(pane[3], border, delta=2)

    def test_an_indicator_tag_is_never_the_price(self):
        for kwargs in (dict(price_tag=False), dict(price_tag=False, lower_tag=False)):
            got, close = self.dhan_like(**kwargs)
            cur = got['current_price']
            self.assertNotEqual(cur.get('value'), -3.67)
            if cur['status'] == 'READ':                       # one tag at its own value may stand; nothing else may
                ok = {c['what']: c['ok'] for c in got['cross_checks']}
                self.assertTrue(ok['Price tag sits at its own price on the fitted scale'])


if __name__ == '__main__':
    unittest.main()
