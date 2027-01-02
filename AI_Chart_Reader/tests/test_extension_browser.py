"""The real extension in a real browser (Edge or Chrome on this PC) against chart pages shaped like the broker sites.

Runs only with CHART_READER_BROWSER_TEST=1 (RUN_FULL_TEST.bat sets it) because it starts a browser and takes about a
minute. Pages are served by the test itself, so no broker site is visited and nothing leaves this PC.
"""
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
import warnings
from pathlib import Path

from chartgen import canvas_page_data, random_candles
from helpers import read_png

HOME = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / 'fixtures'
GREEN_OUTLINE = (34, 197, 94)


def find_browser():
    for env in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
        root = os.environ.get(env)
        if not root:
            continue
        for rel in ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe'):
            p = Path(root) / rel
            if p.is_file():
                return str(p)
    return shutil.which('msedge') or shutil.which('chrome') or shutil.which('chromium')


def tv_page(symbol='NIFTY', interval='1M', legend='Nifty 50 Index', left=40, top=80, w=900, h=500,
            title='NIFTY 24,180.55 ▲ +0.24% Unnamed'):
    html = (FIX / 'tv_chart.html').read_text(encoding='utf-8')
    for k, v in dict(SYMBOL=symbol, INTERVAL=interval, LEGEND=legend, LEFT=left, TOP=top, W=w, H=h, TITLE=title).items():
        html = html.replace(f'__{k}__', str(v))
    return html


def framed(src, left, top, w, h):
    html = (FIX / 'framed_top.html').read_text(encoding='utf-8')
    for k, v in dict(SRC=src, LEFT=left, TOP=top, W=w, H=h).items():
        html = html.replace(f'__{k}__', str(v))
    return html


def truth_page(symbol='NIFTY', interval='5m'):
    data, truth = canvas_page_data(random_candles(160, seed=77))
    html = (FIX / 'truth_chart.html').read_text(encoding='utf-8')
    for k, v in dict(SYMBOL=symbol, INTERVAL=interval, TITLE=f'{symbol} {data["tag"]}', DATA=json.dumps(data)).items():
        html = html.replace(f'__{k}__', str(v))
    return html, truth


TRUTH_HTML, TRUTH = truth_page()

PAGES = {
    'https://in.tradingview.com/chart/truth/': TRUTH_HTML,
    'https://in.tradingview.com/chart/abc/': tv_page(),
    'https://kite.zerodha.com/chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345': framed('/chart/frame.html', 30, 100, 1000, 560),
    'https://kite.zerodha.com/chart/frame.html': tv_page(symbol='', interval='5m', legend='NIFTY26JAN24000CE', left=0, top=0, w=1000, h=560, title='frame'),
    'https://groww.in/charts/nifty': framed('https://s.tradingview.com/widgetembed/?symbol=NSE%3ANIFTY&interval=15', 50, 120, 960, 540),
    'https://s.tradingview.com/widgetembed/': tv_page(symbol='', interval='15', legend='NIFTY', left=0, top=0, w=960, h=540, title='widget'),
    'https://web.dhan.co/chart': (FIX / 'svg_chart.html').read_text(encoding='utf-8'),
    'https://kite.zerodha.com/dashboard': '<!DOCTYPE html><title>Kite</title><body><h1>Dashboard</h1><p>No chart here.</p></body>',
}


def serve(route):
    url = route.request.url.split('?')[0].split('#')[0]
    body = PAGES.get(url)
    if body is None:
        return route.fulfill(status=404, body='not found', content_type='text/plain')
    return route.fulfill(status=200, body=body, content_type='text/html; charset=utf-8')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Browser:
    """One browser with the extension loaded, plus a local engine on a free port."""

    def __init__(self, grant_all_sites=True, off_switch=False, env=None, link=None, version=None):
        from playwright.sync_api import sync_playwright
        import uvicorn
        from engine.app import create_app
        warnings.filterwarnings('ignore', category=DeprecationWarning)
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        ext = tmp / 'extension'
        shutil.copytree(HOME / 'extension', ext)
        if grant_all_sites:   # stands in for the user pressing "Allow capture without a click" in Settings
            m = json.loads((ext / 'manifest.json').read_text(encoding='utf-8'))
            m['host_permissions'] = m['host_permissions'] + ['<all_urls>']
            m['version'] = version or m['version']
            (ext / 'manifest.json').write_text(json.dumps(m), encoding='utf-8')
        self.ext = ext
        self.port = free_port()
        self.app = create_app(tmp / 'data', on_exit=(lambda: setattr(self.server, 'should_exit', True)) if off_switch else None,
                              link=link)
        self.store = self.app.state.store
        self.server = uvicorn.Server(uvicorn.Config(self.app, host='127.0.0.1', port=self.port, log_level='warning'))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        self.pw = sync_playwright().start()
        self.ctx = self.pw.chromium.launch_persistent_context(
            str(tmp / 'profile'), executable_path=find_browser(), headless=True, no_viewport=True,
            env={**os.environ, **(env or {})},
            args=[f'--disable-extensions-except={ext}', f'--load-extension={ext}', '--headless=new',
                  '--window-size=1400,900', '--disable-features=DisableLoadExtensionCommandLineSwitch'])
        for host in ('https://in.tradingview.com/**', 'https://kite.zerodha.com/**', 'https://groww.in/**',
                     'https://s.tradingview.com/**', 'https://web.dhan.co/**'):
            self.ctx.route(host, serve)
        self.sw = self.ctx.service_workers[0] if self.ctx.service_workers else self.ctx.wait_for_event('serviceworker', timeout=15000)
        self.sw.evaluate(f"chrome.storage.local.set({{settings: {{serverUrl: 'http://127.0.0.1:{self.port}'}}}})")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def open(self, url):
        self.page.goto(url)
        self.page.wait_for_timeout(700)     # content script loads at document idle
        tabs = self.sw.evaluate("async () => (await chrome.tabs.query({})).map(t => [t.id, t.url || '', t.active])")
        mine = [t for t in tabs if not t[1].startswith('chrome-extension')]
        match = [t for t in mine if t[1].split('?')[0] == url.split('?')[0]] or mine
        self.tab = match[0][0]
        return self.tab

    def popup(self):
        """The popup page in its own small window, so the chart tab stays the one on screen in its window."""
        with self.ctx.expect_page() as info:
            self.sw.evaluate(f"chrome.windows.create({{url: chrome.runtime.getURL('popup.html?tab={self.tab}'), type: 'popup', width: 420, height: 820}})")
        page = info.value
        page.wait_for_load_state()
        page.wait_for_timeout(400)
        return page

    def message(self, page, msg):
        return page.evaluate('m => chrome.runtime.sendMessage(m)', msg)

    def frames(self):
        return self.store.frames(100)

    def wait_frames(self, count, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            got = self.frames()
            if len(got) >= count:
                return got
            time.sleep(0.25)
        return self.frames()

    def close(self):
        try:
            self.ctx.close()
        finally:
            self.pw.stop()
            self.server.should_exit = True
            self.thread.join(timeout=5)
            self.tmp.cleanup()


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class ExtensionInBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed (RUN_FULL_TEST.bat installs it).')
        if not find_browser():
            raise unittest.SkipTest('Neither Edge nor Chrome was found on this PC.')
        cls.b = Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()

    def setUp(self):
        self.b.sw.evaluate("chrome.storage.local.remove('regions')")

    def start(self, url):
        b = self.b
        b.open(url)
        before = len(b.frames())
        pop = b.popup()
        pop.click('#btnToggle')
        frames = b.wait_frames(before + 1)
        self.assertGreater(len(frames), before, f'no picture reached the engine from {url}')
        return pop, frames[0]

    def stop(self, pop):
        self.b.message(pop, {'type': 'popup:stop', 'tabId': self.b.tab})
        pop.close()

    def picture(self, frame_id):
        data, mime = self.b.store.image(frame_id)
        self.assertEqual(mime, 'image/png')
        return read_png(data)

    def test_tradingview_chart_is_found_cropped_and_read(self):
        pop, frame = self.start('https://in.tradingview.com/chart/abc/')
        try:
            self.assertFalse(pop.is_visible('#oldVersion'), 'same version, but the popup says the extension is old')
            dpr = self.b.page.evaluate('devicePixelRatio')
            self.assertEqual((frame['width'], frame['height']), (round(900 * dpr), round(500 * dpr)))
            w, h, rows = self.picture(frame['id'])
            for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (2, 2)):
                px = rows[y][x]
                self.assertGreater(min(px), 235, f'corner {x},{y} is {px}: page outside the chart, or the outline, got in')
            full = self.b.store.frame(frame['id'])
            parsed = full['parsed']
            self.assertEqual(parsed['instrument']['symbol'], 'NIFTY')
            self.assertEqual(parsed['timeframe']['code'], '1Mo')
            self.assertEqual(parsed['chart']['library'], 'TradingView')
            self.assertTrue(parsed['chart']['includes_price_axis'])
            self.assertEqual(parsed['legend_ohlc']['close'], 24180.55)
            self.assertNotIn('AB1234', json.dumps(full))                          # account text never read
            pop.wait_for_timeout(2200)
            self.assertEqual(pop.inner_text('#stateText'), 'Monitoring')
            self.assertIn('NIFTY 50', pop.inner_text('#instrument'))
            self.assertIn('1 month', pop.inner_text('#timeframe'))
            self.assertIn('from interval button', pop.inner_text('#timeframe'))
            self.assertIn('Engine on', pop.inner_text('#engineText'))
            self.assertTrue(pop.is_visible('#preview'))
            self.assertEqual(self.b.page.locator('[data-ai-chart-reader="overlay"]').count(), 1)
            status = self.b.store.status()
            self.assertTrue(any(s['live'] for s in status['sources']))
            # The dashed outline is on screen now; a new picture must still be exactly the clean chart.
            visible = self.b.page.evaluate("""() => getComputedStyle(document.querySelector('[data-ai-chart-reader="overlay"]')).visibility""")
            self.assertEqual(visible, 'visible')
            count = len(self.b.frames())
            self.b.message(pop, {'type': 'popup:capture', 'tabId': self.b.tab})
            again = self.b.wait_frames(count + 1)[0]
            self.assertEqual(self.b.store.frame(again['id'])['sha256'], full['sha256'])
        finally:
            self.stop(pop)

    def test_new_symbol_is_sent_at_once(self):
        pop, first = self.start('https://in.tradingview.com/chart/abc/')
        try:
            self.b.page.evaluate("""() => {
                document.getElementById('header-toolbar-symbol-search').textContent = 'BANKNIFTY';
                document.querySelector('[data-name="legend-source-title"]').textContent = 'Nifty Bank Index';
                document.title = 'BANKNIFTY 52,100.00 ▲ +0.10% Unnamed'; }""")
            end = time.time() + 10
            keys = set()
            while time.time() < end and 'BANKNIFTY|1Mo' not in keys:
                keys = {f['chart_key'] for f in self.b.frames()}
                time.sleep(0.25)
            self.assertIn('BANKNIFTY|1Mo', keys)
        finally:
            self.stop(pop)

    def test_kite_chart_inside_a_same_site_frame(self):
        pop, frame = self.start('https://kite.zerodha.com/chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345')
        try:
            dpr = self.b.page.evaluate('devicePixelRatio')
            self.assertEqual((frame['width'], frame['height']), (round(1000 * dpr), round(560 * dpr)))
            parsed = self.b.store.frame(frame['id'])['parsed']
            self.assertEqual(parsed['chart']['region'], {'x': 30, 'y': 100, 'w': 1000, 'h': 560})
            self.assertEqual((parsed['instrument']['kind'], parsed['instrument']['strike']), ('option', 24000.0))
            self.assertEqual(parsed['timeframe']['code'], '5m')
            self.assertEqual(parsed['instrument_checks'], [])
            self.assertNotIn('AB1234', json.dumps(parsed))
        finally:
            self.stop(pop)

    def test_chart_inside_another_sites_frame(self):
        pop, frame = self.start('https://groww.in/charts/nifty')
        try:
            parsed = self.b.store.frame(frame['id'])['parsed']
            self.assertEqual(parsed['chart']['region'], {'x': 50, 'y': 120, 'w': 960, 'h': 540})
            self.assertEqual(parsed['chart']['library'], 'TradingView')
            self.assertEqual(parsed['instrument']['symbol'], 'NIFTY')
            self.assertEqual(parsed['timeframe']['code'], '15m')
            self.assertEqual(parsed['broker']['name'], 'Groww')
        finally:
            self.stop(pop)

    def test_svg_chart_price_scale_and_missing_timeframe(self):
        pop, frame = self.start('https://web.dhan.co/chart')
        try:
            parsed = self.b.store.frame(frame['id'])['parsed']
            self.assertEqual(parsed['chart']['library'], 'Highcharts')
            self.assertEqual(parsed['instrument']['symbol'], 'NIFTY')
            self.assertEqual(parsed['timeframe'], {'status': 'DATA INSUFFICIENT'})
            scale = parsed['price_scale']
            self.assertEqual((scale['status'], scale['scale']), ('READ', 'linear'))
            self.assertAlmostEqual(scale['price_per_px'], 2.0, places=2)
            pop.wait_for_timeout(2200)
            self.assertEqual(pop.inner_text('#timeframe'), 'DATA INSUFFICIENT')
        finally:
            self.stop(pop)

    def test_page_without_a_chart(self):
        b = self.b
        b.open('https://kite.zerodha.com/dashboard')
        before = len(b.frames())
        pop = b.popup()
        try:
            pop.click('#btnToggle')
            pop.wait_for_timeout(2500)
            self.assertEqual(pop.inner_text('#stateText'), 'No chart found')
            self.assertIn('Select chart area', pop.inner_text('#note'))
            self.assertEqual(len(b.frames()), before)
        finally:
            self.stop(pop)

    def test_hand_selected_area(self):
        b = self.b
        b.open('https://in.tradingview.com/chart/abc/')
        b.sw.evaluate("chrome.storage.local.set({regions: {'in.tradingview.com': {fx: 0.1, fy: 0.2, fw: 0.5, fh: 0.5}}})")
        vw, vh, dpr = b.page.evaluate('[innerWidth, innerHeight, devicePixelRatio]')
        before = len(b.frames())
        pop = b.popup()
        try:
            pop.click('#btnCapture')
            frames = b.wait_frames(before + 1)
            f = frames[0]
            self.assertAlmostEqual(f['width'], 0.5 * vw * dpr, delta=2)
            self.assertAlmostEqual(f['height'], 0.5 * vh * dpr, delta=2)
            self.assertEqual(b.store.frame(f['id'])['parsed']['chart']['method'], 'manual')
        finally:
            pop.close()

    def test_canvas_chart_is_read_against_known_prices(self):
        b = self.b
        pop, frame = self.start('https://in.tradingview.com/chart/truth/')
        try:
            self.assertTrue(b.app.state.worker.wait_idle(60))
            r = b.store.latest_reading(frame['chart_key'])
            self.assertEqual(r['status'], 'READ', r.get('reason'))
            sc = r['price_scale']
            self.assertAlmostEqual(sc['price_per_px'], TRUTH['price_per_px'], delta=0.01 * TRUTH['price_per_px'])
            self.assertEqual(r['current_price']['value'], TRUTH['current'])           # the tag, as printed
            items = r['candles']['items']
            errs, found = [], 0
            for c in TRUTH['candles']:
                m = min(items, key=lambda d: abs(d['x'] - (c['x'] + 0.5)))
                if abs(m['x'] - (c['x'] + 0.5)) > 2 or m.get('partly_hidden'):
                    continue
                found += 1
                self.assertEqual(m['dir'] == 'up', c['up'])
                errs += [abs(m[k] - c[k]) / sc['price_per_px'] for k in 'ohlc']
            self.assertGreaterEqual(found, 0.9 * len(TRUTH['candles']))
            self.assertLess(sum(errs) / len(errs), 1.0)
            checks = {c['what']: c['ok'] for c in r['cross_checks']}
            for name in ('Last candle close vs chart legend', 'Price tag vs legend close', 'Line EMA 20 close vs its legend value'):
                self.assertIs(checks.get(name), True, (name, r['cross_checks']))
            ema = [ln for ln in r['lines'] if ln.get('name') == 'EMA 20 close']
            self.assertEqual(len(r['lines']), 1, [(ln['colour'], ln.get('name')) for ln in r['lines']])
            self.assertTrue(ema, r['lines'])
            self.assertEqual(r['warnings'], [])
            self.assertLess(abs(ema[0]['last_value'] - TRUTH['ema_last']) / sc['price_per_px'], 3)
            pop.wait_for_timeout(2500)
            self.assertIn(f"{TRUTH['current']:,.2f}".replace(',', ''), pop.inner_text('#rPrice').replace(',', ''))
            self.assertIn('READ', pop.inner_text('#readConf'))
        finally:
            self.stop(pop)

    def test_another_tab_in_front_pauses_and_sends_nothing(self):
        b = self.b
        pop, _ = self.start('https://in.tradingview.com/chart/abc/')
        try:
            win = b.sw.evaluate(f'async () => (await chrome.tabs.get({b.tab})).windowId')
            other = b.sw.evaluate(f"async () => (await chrome.tabs.create({{windowId: {win}, url: 'about:blank', active: true}})).id")
            count = len(b.frames())
            b.message(pop, {'type': 'popup:capture', 'tabId': b.tab})
            pop.wait_for_timeout(2500)
            self.assertEqual(pop.inner_text('#stateText'), 'Paused')
            self.assertIn('not the selected tab', pop.inner_text('#note'))
            self.assertEqual(len(b.frames()), count)
            src = [s for s in b.store.status()['sources'] if s['state'] == 'paused']
            self.assertTrue(src, 'the engine was not told that watching paused')
            self.assertFalse(src[0]['live'])
            b.sw.evaluate(f'chrome.tabs.remove({other})')
            b.sw.evaluate(f'chrome.tabs.update({b.tab}, {{active: true}})')
        finally:
            self.stop(pop)


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class ChartCoveredAndDelayedTests(unittest.TestCase):
    """Seen live on 21 Dec 2026: TradingView's ad-blocker and sign-up boxes covered half the chart and the half-hidden
    chart was read as if nothing were wrong, with the drawings painted over the box; and its "15 min delayed" badge was
    not passed on. A box over the chart must pause the pictures (and hide the drawings) and say so; a delay badge must
    be shown."""

    @classmethod
    def setUpClass(cls):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed.')
        if not find_browser():
            raise unittest.SkipTest('No browser.')
        cls.b = Browser()
        cls.b.sw.evaluate(f"chrome.storage.local.set({{settings: {{serverUrl: 'http://127.0.0.1:{cls.b.port}', captureSec: 3}}}})")

    @classmethod
    def tearDownClass(cls):
        cls.b.close()

    def test_a_box_over_the_chart_pauses_and_says_so(self):
        b = self.b
        b.open('https://in.tradingview.com/chart/abc/')
        pop = b.popup()
        b.message(pop, {'type': 'popup:start', 'tabId': b.tab})
        self.assertTrue(b.wait_frames(1))
        b.page.evaluate("""() => {
            const r = document.querySelector('.chart-container').getBoundingClientRect();
            const d = document.createElement('div');
            d.id = 'signup'; d.setAttribute('role', 'dialog');
            Object.assign(d.style, {position: 'fixed', left: (r.left + r.width * 0.3) + 'px', top: (r.top + r.height * 0.15) + 'px',
              width: (r.width * 0.5) + 'px', height: (r.height * 0.7) + 'px', background: '#fff', zIndex: 100});
            d.textContent = 'Join the community!';
            document.body.append(d);
        }""")
        end = time.time() + 15
        while time.time() < end and pop.inner_text('#stateText') != 'Chart covered':
            pop.wait_for_timeout(500)
        self.assertEqual(pop.inner_text('#stateText'), 'Chart covered')
        self.assertIn('covered by a dialog box', pop.inner_text('#note'))
        frames = len(b.frames())
        pop.wait_for_timeout(7000)
        self.assertEqual(len(b.frames()), frames, 'pictures were taken while a box covered the chart')
        b.page.evaluate("() => document.getElementById('signup').remove()")
        end = time.time() + 15
        while time.time() < end and pop.inner_text('#stateText') == 'Chart covered':
            pop.wait_for_timeout(500)
        self.assertEqual(pop.inner_text('#stateText'), 'Monitoring')
        b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
        pop.close()

    def test_a_box_inside_the_charts_own_frame_pauses_too(self):
        """Seen live on Dhan, 29 Dec 2026: Symbol Search opens inside the chart's frame, was not noticed, and the half
        hidden chart was read. Checked for a frame of the same site and for one of another site."""
        b = self.b
        for url, inner in (('https://kite.zerodha.com/chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345', '/chart/frame.html'),
                           ('https://groww.in/charts/nifty', 's.tradingview.com')):
            with self.subTest(url=url):
                b.open(url)
                pop = b.popup()
                b.message(pop, {'type': 'popup:start', 'tabId': b.tab})
                end = time.time() + 15
                while time.time() < end and pop.inner_text('#stateText') != 'Monitoring':
                    pop.wait_for_timeout(300)
                self.assertEqual(pop.inner_text('#stateText'), 'Monitoring')
                frame = next(f for f in b.page.frames if inner in f.url)
                frame.evaluate("""() => {
                    const d = document.createElement('div');
                    d.id = 'search'; d.setAttribute('data-dialog-name', 'Symbol Search');
                    Object.assign(d.style, {position: 'fixed', left: '30%', top: '12%', width: '52%', height: '80%', background: '#fff', zIndex: 100});
                    d.textContent = 'Symbol Search'; document.body.append(d);
                }""")
                end = time.time() + 15
                while time.time() < end and pop.inner_text('#stateText') != 'Chart covered':
                    pop.wait_for_timeout(300)
                self.assertEqual(pop.inner_text('#stateText'), 'Chart covered')
                self.assertIn('covered by a dialog box', pop.inner_text('#note'))
                frame.evaluate("() => document.getElementById('search').remove()")
                end = time.time() + 15
                while time.time() < end and pop.inner_text('#stateText') == 'Chart covered':
                    pop.wait_for_timeout(300)
                self.assertEqual(pop.inner_text('#stateText'), 'Monitoring')
                b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
                pop.close()

    def test_delay_badge_is_shown(self):
        b = self.b
        b.open('https://in.tradingview.com/chart/abc/')
        b.page.evaluate("""() => {
            const s = document.createElement('span'); s.textContent = '15 min delayed';
            document.querySelector('[data-name="legend-series-item"]').append(s);
        }""")
        pop = b.popup()
        end = time.time() + 10
        while time.time() < end and 'behind the market' not in pop.inner_text('#checks'):
            pop.wait_for_timeout(500)
        self.assertIn('15 minutes behind the market', pop.inner_text('#checks'))
        pop.close()


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class OldExtensionTests(unittest.TestCase):
    """Seen live on 29 Dec 2026: the files were updated and the popup showed the engine's new version, but Chrome went on
    running the old extension, because Reload had not been pressed on it."""

    def test_popup_says_the_extension_is_old_and_reloads_it(self):
        from engine import config
        if not find_browser():
            raise unittest.SkipTest('No browser.')
        b = Browser(version='0.10.0')
        try:
            b.open('https://in.tradingview.com/chart/abc/')
            pop = b.popup()
            pop.wait_for_selector('#oldVersion:not(.hidden)', timeout=8000)
            said = pop.inner_text('#oldText')
            self.assertIn('0.10.0', said)
            self.assertIn(config.VERSION, said)
            self.assertTrue(b.message(pop, {'type': 'popup:start', 'tabId': b.tab})['ok'])
            frame = b.wait_frames(1)[0]
            self.assertEqual(b.store.frame(frame['id'])['parsed']['extension_version'], '0.10.0')
            m = json.loads((b.ext / 'manifest.json').read_text(encoding='utf-8'))        # what the update puts on disk
            (b.ext / 'manifest.json').write_text(json.dumps({**m, 'version': config.VERSION}), encoding='utf-8')
            with b.ctx.expect_event('serviceworker', timeout=20000) as again:
                pop.click('#btnReload')
            self.assertEqual(again.value.evaluate('chrome.runtime.getManifest().version'), config.VERSION)
        finally:
            b.close()


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class EngineOffWhileMonitoringTests(unittest.TestCase):
    """Fixed 19 Dec 2026: Engine Off on the captures page turned the engine off but the extension kept monitoring, taking
    pictures nobody read, until Stop was pressed. Off from either place, while monitoring, must stop monitoring too."""

    def setUp(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed.')
        if not find_browser():
            raise unittest.SkipTest('No browser.')
        self.b = Browser(off_switch=True)
        self.b.sw.evaluate(f"chrome.storage.local.set({{settings: {{serverUrl: 'http://127.0.0.1:{self.b.port}', captureSec: 3}}}})")
        self.b.open('https://in.tradingview.com/chart/abc/')
        self.pop = self.b.popup()
        self.assertTrue(self.b.message(self.pop, {'type': 'popup:start', 'tabId': self.b.tab})['ok'])
        self.assertTrue(self.b.wait_frames(1))
        self.pop.wait_for_timeout(2500)
        self.assertEqual(self.pop.inner_text('#btnToggle'), 'Stop')

    def tearDown(self):
        self.b.close()

    def wait_not_monitoring(self, timeout=15):
        end = time.time() + timeout
        while time.time() < end and self.pop.inner_text('#btnToggle') != 'Start monitoring':
            self.pop.wait_for_timeout(500)
        return self.pop.inner_text('#btnToggle') == 'Start monitoring'

    def test_off_in_the_popup(self):
        self.pop.click('#btnEngine')
        self.b.thread.join(timeout=10)
        self.assertFalse(self.b.thread.is_alive(), 'the engine did not stop')
        self.assertTrue(self.wait_not_monitoring(5), 'monitoring went on after Engine Off')
        self.pop.wait_for_function("document.getElementById('engineText').textContent === 'Engine off'", timeout=3000)
        self.assertIn('engine was turned off', self.pop.inner_text('#note'))

    def test_off_on_the_captures_page(self):
        with self.b.ctx.expect_page() as info:          # its own window, so the chart stays the tab on screen
            self.b.sw.evaluate(f"chrome.windows.create({{url: 'http://127.0.0.1:{self.b.port}/', width: 900, height: 700}})")
        viewer = info.value
        viewer.wait_for_load_state()
        viewer.wait_for_selector('#btnOff:not([disabled])')
        viewer.once('dialog', lambda d: d.accept())
        viewer.click('#btnOff')
        self.b.thread.join(timeout=10)
        self.assertFalse(self.b.thread.is_alive(), 'the engine did not stop')
        self.assertTrue(self.wait_not_monitoring(), 'the extension went on monitoring after Engine Off on the captures page')
        self.assertIn('engine is off', self.pop.inner_text('#note'))
        self.assertEqual(self.pop.inner_text('#engineText'), 'Engine off')
        state = self.b.message(self.pop, {'type': 'popup:status', 'tabId': self.b.tab})
        self.assertFalse(state['monitoring'])


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class EngineSwitchTests(unittest.TestCase):
    """Engine Off and Engine On from the popup. On uses the helper that setup registers for this Windows user."""

    def test_off_then_on_from_the_popup(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed.')
        if not find_browser():
            raise unittest.SkipTest('No browser.')
        import urllib.request
        from tools import register_native_host as reg
        mine = str(reg.MANIFEST)
        before = reg.registered()
        added = any(v != mine for v in before.values())
        if added:
            reg.register()
        data = tempfile.TemporaryDirectory()
        b = Browser(off_switch=True, env={'CHART_READER_DATA': data.name})
        started_outside = False
        try:
            b.open('https://in.tradingview.com/chart/abc/')
            pop = b.popup()
            self.assertEqual(pop.inner_text('#btnEngine'), 'Engine Off')
            pop.click('#btnEngine')
            b.thread.join(timeout=10)
            self.assertFalse(b.thread.is_alive(), 'the engine did not stop')
            pop.wait_for_timeout(2500)
            self.assertEqual(pop.inner_text('#engineText'), 'Engine off')
            self.assertEqual(pop.inner_text('#btnEngine'), 'Engine On')
            pop.click('#btnEngine')                      # the helper starts a real engine process on the same port
            started_outside = True
            end = time.time() + 40
            while time.time() < end and 'Engine on' not in pop.inner_text('#engineText'):
                pop.wait_for_timeout(500)
            self.assertIn('Engine on (version', pop.inner_text('#engineText'))
            self.assertTrue((Path(data.name) / 'engine.log').is_file())
        finally:
            if started_outside:
                try:
                    req = urllib.request.Request(f'http://127.0.0.1:{b.port}/api/stop', data=b'{}', method='POST',
                                                 headers={'X-Chart-Reader': '1', 'Content-Type': 'application/json'})
                    urllib.request.urlopen(req, timeout=5).read()
                    time.sleep(2)
                except OSError:
                    pass
            b.close()
            if added:
                if any(before.values()):
                    pass                                  # someone else's registration was replaced by this folder's
                else:
                    reg.unregister()
            data.cleanup()


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class WithoutClickPermissionTests(unittest.TestCase):
    def test_capture_without_a_click_says_so(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed.')
        if not find_browser():
            raise unittest.SkipTest('No browser.')
        b = Browser(grant_all_sites=False)
        try:
            b.open('https://in.tradingview.com/chart/abc/')
            pop = b.popup()
            pop.click('#btnToggle')
            pop.wait_for_timeout(3000)
            self.assertEqual(pop.inner_text('#stateText'), 'Needs one click')
            self.assertIn('press the AI Chart Reader icon', pop.inner_text('#note'))
            self.assertEqual(b.frames(), [])
        finally:
            b.close()


if __name__ == '__main__':
    unittest.main()


@unittest.skipUnless(os.getenv('CHART_READER_BROWSER_TEST') == '1', 'browser run: use RUN_FULL_TEST.bat')
class DrawingsOnTheChartTests(unittest.TestCase):
    """Phase 5: the drawings over the broker's chart, in a real browser with the extension. The engine reads the truth
    chart and gets its candles, levels, drawings and other timeframes from a stand-in for the BharatSignal app."""

    URL = 'https://in.tradingview.com/chart/truth/'

    @classmethod
    def setUpClass(cls):
        try:
            import playwright  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('Playwright is not installed (RUN_FULL_TEST.bat installs it).')
        if not find_browser():
            raise unittest.SkipTest('Neither Edge nor Chrome was found on this PC.')
        from test_coords import FakeLink, app_rows, drawings_body, levels_body, mtf_body
        candles = random_candles(160, seed=77)                       # the candles the truth page paints
        rows = app_rows(candles)
        cls.b = Browser(link=FakeLink(rows, levels_body(candles), drawings=drawings_body(rows), mtf=mtf_body(rows)))

    @classmethod
    def tearDownClass(cls):
        cls.b.close()

    def region(self):
        return self.b.page.evaluate("""() => { const r = document.querySelector('.chart-markup-table').getBoundingClientRect();
                                             return {x: r.left, y: r.top, w: r.width, h: r.height}; }""")

    def differs(self, frame_id, margin=6):
        """Pixels of the chart area on screen that differ from the picture the engine received (the drawings)."""
        r = self.region()
        shot = read_png(self.b.page.screenshot(clip={'x': r['x'], 'y': r['y'], 'width': r['w'], 'height': r['h']}))
        kept = self.__dict__.setdefault('pictures', {})          # a repeat of the same picture is not kept for long
        if frame_id not in kept:
            kept[frame_id] = read_png(self.b.store.image(frame_id)[0])
        pic = kept[frame_id]
        w, h = min(shot[0], pic[0]), min(shot[1], pic[1])
        n = 0
        for y in range(margin, h - margin, 2):                       # the dashed outline sits on the border: left out
            a, b = shot[2][y], pic[2][y]
            for x in range(margin, w - margin, 2):
                if max(abs(a[x][i] - b[x][i]) for i in range(3)) > 40:
                    n += 1
        return n

    def wait_drawn(self, frame_id, timeout=25):
        end = time.time() + timeout
        while time.time() < end:
            n = self.differs(frame_id)
            if n > 300:
                return n
            time.sleep(0.5)
        return self.differs(frame_id)

    def test_drawings_come_back_after_stop_and_start_on_an_unchanged_chart(self):
        """Found on 29 Dec 2026: with the market closed the same picture is not read again, and its reading was no longer
        recognised after Stop and Start, so no drawings appeared until the chart moved."""
        b = self.b
        b.open(self.URL)
        pop = b.popup()
        try:
            for go in ('first start', 'after stop and start'):
                before = len(b.frames())
                end = time.time() + 10
                while time.time() < end and pop.inner_text('#btnToggle') != 'Start monitoring':
                    pop.wait_for_timeout(200)
                pop.click('#btnToggle')
                frame = b.wait_frames(before + 1)[0]
                self.assertTrue(b.app.state.worker.wait_idle(60))
                self.assertGreater(self.wait_drawn(frame['id'], 15), 300, f'no drawings: {go}')
                b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
        finally:
            pop.close()

    def test_leftover_drawings_never_get_into_a_picture(self):
        """Seen live on Dhan, 29 Dec 2026: after Reload the old copy's drawings stayed on the open page, got into every new
        picture and were read as the chart: a wrong price and no matched candles."""
        b = self.b
        b.open(self.URL)
        pop, before = b.popup(), len(b.frames())
        pop.click('#btnToggle')
        clean = b.store.frame(b.wait_frames(before + 1)[0]['id'])['sha256']
        try:
            b.page.evaluate("""() => {
                const d = document.createElement('div');
                d.setAttribute('data-ai-chart-reader', 'overlay');            // what an old copy leaves in the page
                Object.assign(d.style, {position: 'fixed', left: '20%', top: '30%', width: '40%', height: '30px', background: '#f00', zIndex: 2147483646, pointerEvents: 'none'});
                document.documentElement.append(d);
            }""")
            count = len(b.frames())
            b.message(pop, {'type': 'popup:capture', 'tabId': b.tab})
            again = b.wait_frames(count + 1)[0]
            self.assertEqual(b.store.frame(again['id'])['sha256'], clean, 'leftover drawings got into a picture')
        finally:
            b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
            pop.close()

    def test_reload_takes_the_drawings_away_and_needs_no_f5(self):
        b = self.b
        b.open(self.URL)
        pop = b.popup()
        before = len(b.frames())
        pop.click('#btnToggle')
        first = b.wait_frames(before + 1)[0]
        self.assertTrue(b.app.state.worker.wait_idle(60))
        self.assertGreater(self.wait_drawn(first['id']), 300, 'no drawings appeared over the chart')
        with b.ctx.expect_event('serviceworker', timeout=20000) as again:
            pop.evaluate('() => { setTimeout(() => chrome.runtime.reload(), 50); }')
        b.sw = again.value
        end = time.time() + 10
        while time.time() < end and self.differs(first['id']) > 60:
            time.sleep(0.5)
        self.assertLess(self.differs(first['id']), 60, 'the old copy left its drawings on the chart')
        pop = b.popup()                                              # same page, no F5
        try:
            count = len(b.frames())
            pop.click('#btnToggle')
            new = b.wait_frames(count + 1)
            self.assertGreater(len(new), count, 'no picture after Reload without F5')
            self.assertEqual(b.store.frame(new[0]['id'])['sha256'], b.store.frame(first['id'])['sha256'])
        finally:
            b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
            pop.close()

    def test_trendlines_button(self):
        """The button in the popup shows direction, support and resistance, and draws only the trendlines on the chart."""
        b = self.b
        b.open(self.URL)
        pop, before = b.popup(), len(b.frames())
        try:
            pop.click('#btnToggle')
            frame = b.wait_frames(before + 1)[0]
            self.assertTrue(b.app.state.worker.wait_idle(60))
            r = b.store.latest_reading(frame['chart_key'])
            t = r['trendlines']
            self.assertEqual(t['status'], 'READ')
            self.assertGreater(self.wait_drawn(frame['id'], 20), 300)
            usual = b.page.screenshot()
            self.assertFalse(pop.is_visible('#trendCard'))
            pop.click('#btnTrend')
            pop.wait_for_function("() => /UP|DOWN|SIDEWAYS/.test(document.getElementById('tlWord').textContent)", timeout=20000)
            self.assertIn(t['direction']['word'], pop.inner_text('#tlWord'))
            text = pop.inner_text('#trendCard')
            for side, mark in (('support', 'S1'), ('resistance', 'R1')):
                if t[side]:
                    self.assertIn(mark, text)
            self.assertIn('lost after costs', text)
            self.assertIn('Close', pop.inner_text('#btnTrend'))
            self.assertGreater(self.wait_drawn(frame['id'], 20), 200, 'no trendlines on the chart')
            self.assertNotEqual(b.page.screenshot(), usual, 'the button did not change what is drawn')
            pop.click('#btnTrend')
            pop.wait_for_function("() => document.getElementById('trendCard').classList.contains('hidden')", timeout=10000)
            self.assertFalse(b.sw.evaluate("async () => (await chrome.storage.local.get('trendMode')).trendMode"))
        finally:
            b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
            pop.close()

    def test_drawings_on_the_chart(self):
        b = self.b
        b.open(self.URL)
        pop, before = b.popup(), len(b.frames())
        pop.click('#btnToggle')
        frames = b.wait_frames(before + 1)
        self.assertGreater(len(frames), before, 'no picture reached the engine')
        self.assertTrue(b.app.state.worker.wait_idle(60))
        first = frames[0]
        r = b.store.latest_reading(first['chart_key'])
        self.assertEqual(r['chart_map']['status'], 'MATCHED', r['chart_map'].get('reason'))
        self.assertEqual(r['drawings']['status'], 'READ')
        self.assertEqual(r['mtf']['status'], 'READ')
        try:
            # 1. The drawings appear over the chart (the page screenshot now differs from the clean picture).
            n = self.wait_drawn(first['id'])
            self.assertGreater(n, 300, 'no drawings appeared over the chart')
            # 2. A picture taken while they are on screen is still exactly the clean chart.
            count = len(b.frames())
            b.message(pop, {'type': 'popup:capture', 'tabId': b.tab})
            again = b.wait_frames(count + 1)[0]
            self.assertEqual(b.store.frame(again['id'])['sha256'], b.store.frame(first['id'])['sha256'],
                             'the drawings got into a picture')
            # 3. A click on a drawing reaches the chart underneath: the layer never takes a click.
            b.page.evaluate("window.__clicks = 0; document.getElementById('c').addEventListener('click', () => window.__clicks++)")
            reg = self.region()
            zone = next(d for d in r['drawings']['items'] if d['type'] == 'zone')
            ratio = reg['w'] / r['size'][0]
            zx = reg['x'] + (zone['draw']['x1'] + 40) * ratio
            zy = reg['y'] + (zone['draw']['y1'] + zone['draw']['y2']) / 2 * ratio
            b.page.mouse.click(zx, zy)
            self.assertEqual(b.page.evaluate('window.__clicks'), 1)
            # 4. The toolbar's switch (last button, at the chart's right edge) hides and shows them.
            bx, by = reg['x'] + reg['w'] - 4 - 16, (reg['y'] - 24 + 10) if reg['y'] >= 26 else reg['y'] + 14
            b.page.mouse.click(bx, by)
            b.page.wait_for_timeout(300)
            self.assertLess(self.differs(first['id']), 60, 'the switch did not hide the drawings')
            self.assertEqual(b.page.evaluate('window.__clicks'), 1)        # the toolbar click did not reach the page
            b.page.mouse.click(bx, by)
            # back on; under load a picture being read may hide them for a few seconds first (seen once in a full run)
            self.assertGreater(self.wait_drawn(first['id'], 15), 300)
            # 5. Moving the chart (the mouse wheel) hides them at once; they return once the new picture is read.
            b.page.mouse.move(zx, zy)
            b.page.mouse.wheel(0, -120)
            b.page.wait_for_timeout(150)
            self.assertLess(self.differs(first['id']), 60, 'stale drawings stayed after the chart was scrolled')
            self.assertGreater(self.wait_drawn(first['id'], 30), 300, 'the drawings did not come back')
        finally:
            b.message(pop, {'type': 'popup:stop', 'tabId': b.tab})
            pop.close()
