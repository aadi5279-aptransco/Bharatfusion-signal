"""The smart money lists in five tabs and the FII / DII / Pro / Retail trend on the Dashboard, in a real browser. All prices are made up."""
from contextlib import ExitStack
from datetime import datetime
import logging
import os
import re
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
from insights.api import create_app
from insights.config import IST
from insights.service import InsightsService
from insights.smart_money import engine as G, panel as P
from insights.tests.test_analyse_renko import MASTER, Broker
from insights.tests.test_participant_trend import report
from insights.tests.test_smart_money import made_up

NOW = datetime(2026, 12, 15, 11, 20, tzinfo=IST)


def history():
    days = ['2026-12-02', '2026-12-03', '2026-12-04', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-14']
    out = {}
    for i, d in enumerate(days):
        oi = dict(FII=report(-800*i, -950*i, -8700*i), DII=report(40*i, 0, -200*i), PRO=report(300*i, 15800*i, -17700*i), CLIENT=report(470*i, -14900*i, 26600*i))
        out[d] = dict(oi=oi, vol=oi)
    return out


def run():
    shots = os.getenv('BHARATSIGNAL_SCREENSHOTS')
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory(ignore_cleanup_errors=True) as root, ExitStack() as hold:
        for fix in (patch.dict('sys.modules', data=SimpleNamespace(_MASTER=MASTER)), patch('insights.api.datetime', wraps=datetime), patch('insights.service.datetime', wraps=datetime)):
            got = hold.enter_context(fix)
            if hasattr(got, 'now'):
                got.now.return_value = NOW
        home = G.folder(root)
        made_up().save(home/'panel.npz')

        def nothing(day):
            raise P.SourceError('not published')
        daily = G.build(root, datetime(2026, 12, 14, 19, tzinfo=IST), log=lambda m: None, fetch=nothing, pause=0)
        broker = Broker()
        svc = InsightsService(broker, root)
        svc.instruments = broker.instruments
        sm = svc.smart_money
        sm.clock = lambda: NOW
        watch = dict(strong=daily['watch']['strong'][:2], weak=daily['watch']['weak'][:1])
        for r in watch['strong']+watch['weak']:
            r['volume20'] = 1e5
        q = lambda price, change, vwap, lo, hi: dict(last_price=price, change_pct=change, average_price=vwap, volume=9e4, day_low=lo, day_high=hi)
        ids = [r['symbol'] for r in watch['strong']+watch['weak']]
        for k, r in enumerate(watch['strong']+watch['weak']):
            r['id'] = str(k+1)
        quotes = {'1': q(102., 2., 101., 99., 102.5), '2': q(100., 0., 100.5, 99., 101.), '3': q(97., -3., 98., 96.5, 100.)}
        sm.update_live(watch, quotes, NOW)
        sm.footprints._state = dict(status='LIVE', checked=NOW.isoformat(), market=.4, universe=300, rows=[
            dict(symbol=ids[0], rvol=3.4, kind='Steady, algorithm-like', lean='UP', why=['held above VWAP', 'buyers closed the minutes', 'ahead of the average share'],
                 change=2.1, rel=1.7, price=102., vwap=101.2, node=100.9, book=1.8, delivery=58., delivery20=41.),
            dict(symbol=ids[2], rvol=2.3, kind='One big print', lean='', why=[], change=-.4, rel=-.8, price=97., quote_vwap=97.6, book=None, delivery=None)])
        hold.enter_context(patch.object(svc.participant_manager.store, 'history', return_value=history()))
        hold.enter_context(patch.object(svc.participant_manager, 'expiry_dates', return_value=['2026-12-01', '2026-12-08', '2026-12-15']))
        server = make_server('127.0.0.1', 0, create_app(svc), threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as driver:
                browser = driver.chromium.launch(executable_path=executable(), args=['--no-sandbox'])
                page = browser.new_page(viewport=dict(width=1280, height=900))
                errors = []
                page.on('pageerror', lambda exc: errors.append(str(exc)))

                def opened(tab):
                    page.goto(f'http://127.0.0.1:{server.server_port}')
                    page.locator('.sidebar nav').get_by_role('button', name=tab).click()

                opened('Dashboard')
                trend = page.get_by_label('Participant net changes and trend')
                table = trend.get_by_role('table', name='Participant net changes')
                expect(table).to_be_visible()
                for word in ('Sold Future', 'Bought Calls', 'Sold Puts', 'Bought Puts'):
                    expect(table.get_by_role('cell', name=word, exact=True).first).to_be_visible()
                expiries = trend.get_by_role('table', name='Trend for each expiry')
                expect(expiries.get_by_text('(running)', exact=False)).to_be_visible()
                expect(trend.get_by_text('not as a forecast', exact=False)).to_be_visible()
                expect(page.get_by_text('EURO STOXX', exact=False)).to_have_count(0)
                if shots:
                    page.locator('.participant-side').screenshot(path=str(Path(shots)/'participant-trend.png'))

                opened('Swing Trades')
                panel = page.get_by_label('Smart money · swing setups')
                expect(panel.get_by_role('heading', name='Smart money · swing setups')).to_be_visible()
                expect(panel.get_by_text('Near breakout', exact=True)).to_be_visible()
                expect(panel.get_by_text('Before the breakout · tight base', exact=True)).to_be_visible()
                expect(panel.get_by_text('Bought in the base and held 20 sessions', exact=False)).to_be_visible()
                expect(panel.get_by_text('lost money in both periods', exact=False).first).to_be_visible()
                panel.get_by_role('button', name=re.compile(r'^Near breakout')).click()
                expect(panel.get_by_role('table', name='Near breakout', exact=True)).to_be_visible()
                if shots:
                    panel.screenshot(path=str(Path(shots)/'smart-money-swing.png'))

                opened('Positional')
                panel = page.get_by_label('Smart money · positional')
                expect(panel.get_by_text('AI ranking (under test)', exact=True)).to_be_visible()
                expect(panel.get_by_text('Before the breakout · base under the 52-week high', exact=True)).to_be_visible()
                expect(panel.get_by_text('treat this as a watchlist', exact=False)).to_be_visible()
                expect(panel.get_by_text('not approved', exact=False).first).to_be_visible()

                opened('Multibagger')
                panel = page.get_by_label('Smart money · multibagger candidates')
                expect(panel.get_by_text('Multi-year breakouts', exact=True)).to_be_visible()
                expect(panel.get_by_text('SQGLP', exact=False)).to_be_visible()

                opened('Intraday')
                panel = page.get_by_label('Smart money · intraday')
                signals = panel.get_by_role('table', name='Intraday smart money signals')
                expect(signals).to_be_visible()
                expect(signals.get_by_role('cell', name=ids[0], exact=True)).to_be_visible()
                expect(signals.get_by_role('cell', name=ids[2], exact=True)).to_be_visible()
                expect(panel.get_by_role('table', name='Watched shares')).to_be_visible()
                prints = panel.get_by_role('region', name='Institutional footprints')
                table = prints.get_by_role('table', name='Shares with institutional footprints')
                expect(table.get_by_role('cell', name='3.4×', exact=True)).to_be_visible()
                expect(table.get_by_text('Leans up', exact=False)).to_be_visible()
                expect(table.get_by_role('cell', name='One big print', exact=True)).to_be_visible()
                expect(prints.get_by_text('use it as a tilt', exact=False)).to_be_visible()
                if shots:
                    prints.screenshot(path=str(Path(shots)/'institutional-footprints.png'))
                expect(panel.get_by_text('did not confirm it', exact=False)).to_be_visible()
                if shots:
                    panel.screenshot(path=str(Path(shots)/'smart-money-intraday.png'))

                opened('F&O Stocks')
                expect(page.get_by_label('Smart money · F&O stocks').get_by_role('heading', name='Smart money · F&O stocks')).to_be_visible()

                page.set_viewport_size(dict(width=390, height=844))
                opened('Dashboard')
                expect(page.get_by_role('table', name='Participant net changes')).to_be_visible()
                page.wait_for_function('document.documentElement.scrollWidth<=innerWidth+1', timeout=5000)
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
    print('SMART MONEY BROWSER CHECK PASSED')


if __name__ == '__main__':
    run()
