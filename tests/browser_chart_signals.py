"""Analyse and Stock Research charts in a real browser: Crude Oil, the Renko chart, open interest by strike, 3 minutes, BUY and SELL. All prices are made up."""
from contextlib import ExitStack
from datetime import datetime
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser_runtime import executable
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights.ai_dashboard import market, signal_results
from insights.api import create_app
from insights.service import InsightsService
from insights.tests.test_analyse_renko import MASTER, NOW, Broker
from insights.tests.test_chart_signals import EVERY, days, walk


class Market(Broker):
    def option_chain(self, item, expiry):
        spot = self.history(item, NOW, minutes=5).close.iloc[-1]
        leg = lambda side, k, oi: {side: dict(security_id=f'{side}{k}', oi=oi, previous_oi=oi-400, top_ask_price=2.1, top_bid_price=2., volume=900)}
        middle = round(spot)
        return dict(last_price=spot, oc={str(middle+k): {**leg('ce', middle+k, 5000+900*max(0, k)), **leg('pe', middle+k, 5000+900*max(0, -k))} for k in range(-30, 31)})


def run():
    shots = os.getenv('BHARATSIGNAL_SCREENSHOTS')
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    frames = {'1m': walk(1, 8, size=.05), '3m': walk(3, 8, size=.09), '5m': walk(5), '15m': walk(15), '60m': walk(60, 250, size=.5), '1d': days()}
    measured = {k: dict(off=None, text='Measured on made-up prices.', rows=[dict(period='A', trades=10, won=50, net=-.02, low=-.1, high=.06)]) for k in EVERY}
    measured['share', '1d'] = dict(measured['share', '1d'], off='The rule lost money on this chart.')
    with TemporaryDirectory(ignore_cleanup_errors=True) as root, ExitStack() as hold:
        for fix in (patch.dict('sys.modules', data=SimpleNamespace(_MASTER=MASTER)), patch('insights.api.datetime', wraps=datetime), patch('insights.service.datetime', wraps=datetime),
                    patch.object(market, 'history', side_effect=lambda t, tf: frames[tf]), patch.object(signal_results, 'TESTED', measured)):
            got = hold.enter_context(fix)
            if hasattr(got, 'now'):
                got.now.return_value = NOW
        broker = Market()
        svc = InsightsService(broker, root)
        svc.instruments = broker.instruments
        server = make_server('127.0.0.1', 0, create_app(svc), threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as driver:
                browser = driver.chromium.launch(executable_path=executable(), args=['--no-sandbox'])
                page = browser.new_page(viewport=dict(width=1280, height=900))
                errors = []
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)

                def opened(tab):
                    page.goto(f'http://127.0.0.1:{server.server_port}')
                    page.locator('.sidebar nav').get_by_role('button', name=tab).click()

                opened('Analyse')
                page.get_by_role('button', name='CRUDE OIL', exact=False).click()
                expect(page.get_by_role('heading', name='Renko chart · 1 minute · CRUDE OIL')).to_be_visible()
                renko = page.locator('.renko')
                expect(renko.locator('canvas').first).to_be_visible()
                expect(renko.get_by_text('chosen for CRUDE OIL', exact=False)).to_be_attached()
                table = renko.get_by_role('table', name='Renko support and resistance')
                for side in ('Support', 'Resistance'):
                    expect(table.get_by_role('cell', name=side, exact=True).first).to_be_visible()
                size = renko.get_by_label('Box size')
                chosen = size.input_value()
                other = next(v for v in size.locator('option').evaluate_all('rows=>rows.map(r=>r.value)') if v != chosen)
                size.select_option(other)
                expect(renko.get_by_text(f'Each brick is {float(other):g} points', exact=False)).to_be_visible()
                # BUY and SELL on the bricks. NIFTY's own box size carries a warning, the best one does not.
                expect(renko.get_by_role('region', name='Renko buy and sell signals').get_by_role('table', name='Renko signals on past data')).to_be_visible()
                page.get_by_role('button', name='NIFTY', exact=False).first.click()
                expect(page.get_by_role('heading', name='Renko chart · 1 minute · NIFTY')).to_be_visible()
                arrows = renko.get_by_role('region', name='Renko buy and sell signals')
                expect(arrows.get_by_text('the rule lost money on indices', exact=False)).to_be_visible()
                rows = arrows.get_by_role('table', name='Renko signals of the last three days').or_(arrows.get_by_role('article'))
                expect(rows.first).to_be_visible()
                if shots:
                    renko.screenshot(path=str(Path(shots)/'renko-signals.png'))
                expect(size.locator('option', has_text='(fixed size)')).to_have_count(1)            # The 25-point box.
                chart = page.locator('.analyse-chart')
                expect(chart.locator('canvas').first).to_be_visible()
                for tf, name in (('3m', 'Buy and sell signals, 3m'), ('15m', 'Buy and sell signals, 15m'), ('5m', 'Buy and sell signals, 5m')):
                    chart.get_by_label('Timeframe', exact=True).select_option(tf)
                    expect(chart.get_by_role('region', name=name)).to_be_visible()
                expect(chart.get_by_text('Market closed', exact=False)).to_be_visible()
                expect(chart.locator('.zone-list li').or_(chart.get_by_text('No open buy or sell zone', exact=False)).first).to_be_visible()
                expect(chart.get_by_text('Shaded bands are buy zones', exact=False)).to_be_visible()
                if shots:
                    chart.screenshot(path=str(Path(shots)/'analyse-timeframe-chart.png'))
                arrows.get_by_role('button', name='Use ', exact=False).click()
                expect(arrows.get_by_text('the rule lost money on indices', exact=False)).to_have_count(0)
                page.get_by_role('button', name='CRUDE OIL', exact=False).click()
                expect(page.get_by_role('heading', name='Renko chart · 1 minute · CRUDE OIL')).to_be_visible()
                # The candlestick chart stays beside the Renko chart, now with a choice of timeframe.
                expect(page.get_by_role('heading', name='Price chart · BUY and SELL signals · CRUDE OIL')).to_be_visible()
                expect(page.locator('.analyse-chart').get_by_text('NSE trading hours only', exact=False)).to_be_visible()
                ladder = page.locator('.oi-ladder')
                expect(ladder.locator('.oi-row')).to_have_count(21)
                expect(ladder.locator('.oi-row.atm')).to_have_count(1)
                expect(ladder.locator('.oi-price')).to_have_count(1)
                strikes = [float(x.replace(',', '')) for x in ladder.locator('.oi-row > b').all_text_contents()]
                assert strikes == sorted(strikes, reverse=True), strikes
                call, put = (ladder.locator('.oi-row').first.locator(f'.oi-side.{s} i').bounding_box() for s in ('call', 'put'))
                assert call['width'] > call['height'] and call['x']+call['width'] < put['x'], (call, put)      # Bars lie flat: calls left, puts right.
                ladder.locator('.oi-row').nth(4).hover()
                expect(ladder.get_by_role('status')).to_contain_text('Call OI')
                ladder.get_by_label('Strikes shown').select_option('all')
                expect(ladder.locator('.oi-row')).to_have_count(61)
                ladder.get_by_text('Numbers as a table').click()
                expect(ladder.get_by_role('table', name='Open interest by strike')).to_be_visible()
                if shots:
                    page.screenshot(path=str(Path(shots)/'analyse-crude.png'), full_page=True)
                page.set_viewport_size(dict(width=390, height=844))
                page.wait_for_function('document.documentElement.scrollWidth<=innerWidth+1', timeout=5000)      # The charts follow a new window size a moment later.
                page.set_viewport_size(dict(width=1280, height=900))

                opened('AI Dash board')
                view = page.get_by_role('region', name='AI Dash board research')
                view.get_by_role('navigation').get_by_role('button', name='Stock Research').click()
                box = view.get_by_label('Timeframe')
                assert box.locator('option').all_text_contents() == ['1 minute', '3 minutes', '5 minutes', '15 minutes', '1 hour', '1 day']
                view.get_by_label('Stock or index symbol').fill('NIFTY')
                view.get_by_role('button', name='Open chart').click()
                box.select_option('3m')
                expect(view.get_by_role('heading', name='NIFTY · 3m')).to_be_visible()
                calls = view.get_by_role('region', name='Buy and sell signals')
                expect(calls.get_by_text('Earlier signals on this chart', exact=False)).to_be_visible()
                expect(calls.get_by_role('cell', name='BUY', exact=False).or_(calls.get_by_role('cell', name='SELL', exact=False)).first).to_be_visible()
                expect(calls.get_by_text('Measured on made-up prices.')).to_be_visible()
                box.select_option('60m')
                expect(view.get_by_role('heading', name='NIFTY · 60m')).to_be_visible()
                if shots:
                    view.screenshot(path=str(Path(shots)/'stock-research.png'))
                tick = view.get_by_label('Buy and sell signals', exact=True).and_(view.locator('input'))
                expect(tick).to_be_checked()
                tick.uncheck()
                expect(calls).to_have_count(0)
                tick.check()
                view.get_by_label('Stock or index symbol').fill('RELIANCE')
                view.get_by_role('button', name='Open chart').click()
                box.select_option('1d')
                expect(calls.get_by_text('The rule lost money on this chart.', exact=False)).to_be_visible()
                expect(calls.get_by_text('Earlier signals on this chart', exact=False)).to_be_visible()        # The warning does not hide them.
                page.set_viewport_size(dict(width=390, height=844))
                page.wait_for_function('document.documentElement.scrollWidth<=innerWidth+1', timeout=5000)      # The charts follow a new window size a moment later.
                assert not errors, errors
                browser.close()
        finally:
            svc.stop()
            server.shutdown()
            thread.join()
            server.server_close()
    print('Crude Oil, Renko chart, open interest by strike, 3 minutes, and BUY and SELL signals passed.')


if __name__ == '__main__':
    run()
