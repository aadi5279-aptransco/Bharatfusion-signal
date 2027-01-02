"""The Triple EMA section of the Swing Trades tab in a real browser: empty, full, chart, filters, phone width. All prices are made up."""
from datetime import datetime, timedelta
from pathlib import Path
import logging
import os
import sys
from tempfile import TemporaryDirectory
from threading import Thread

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from browser_runtime import executable
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights import gap_finder
from insights.api import create_app
from insights.config import IST
from insights.service import InsightsService
from insights.tests.test_triple_ema import candles, flip
from insights.tests.test_triple_ema_finder import HOLIDAYS, Broker, breakout
from insights.triple_ema_finder import TripleEma


def run():
    shots=os.getenv('BHARATSIGNAL_SCREENSHOTS');logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory(ignore_cleanup_errors=True) as root:
        # The made-up prices end on a past session, so the page's own clock is always later.
        last=gap_finder.step(datetime.now(IST).date(),HOLIDAYS,-1)
        full=breakout();rise=full[-1]+1.5*np.arange(1,17)
        series={'NSE_EQ-21':candles(full+[full[-1]]*2),'IDX_I-21':flip(candles(full+[full[-1]]*2)),    # A fresh Buy share and a fresh Sell index.
                'NSE_EQ-22':candles(full[:-1]+[full[-3]]*3),                                           # One close beyond, then back: still waiting.
                'NSE_EQ-23':candles(full+list(rise)),'NSE_EQ-24':candles([100.]*294)}                   # Running past the target; too little history.
        broker=Broker(series,last);svc=InsightsService(root=root);finder=svc.triple_ema=TripleEma(broker,root,lambda: HOLIDAYS)
        server=make_server('127.0.0.1',0,create_app(svc),threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
                page=browser.new_page(viewport=dict(width=1280,height=900))
                errors=[];page.on('pageerror',lambda exc: errors.append(str(exc)))
                page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
                def opened():
                    page.goto(f'http://127.0.0.1:{server.server_port}')
                    page.locator('.sidebar nav').get_by_role('button',name='Swing Trades').click()
                    return page.get_by_role('region',name='Triple EMA strategy')
                view=opened()
                for text in ('No new signal on the latest candles.','No pullback is waiting for a breakout.','No trade is open.','Live record: no signal yet.'):
                    expect(view.get_by_text(text,exact=False)).to_be_visible()
                broker.now=datetime(last.year,last.month,last.day,20,0,tzinfo=IST);finder.tick(broker.now);assert 'Checked 4' in finder.status,finder.status
                view=opened()
                new=view.get_by_role('table',name='Triple EMA new signals');expect(new.get_by_role('row')).to_have_count(3)
                expect(new.get_by_text('Buy',exact=True)).to_be_visible();expect(new.get_by_text('Sell',exact=True)).to_be_visible()
                waiting=view.get_by_role('table',name='Triple EMA waiting');expect(waiting.get_by_text('0 of 2')).to_be_visible()
                view.get_by_label('Direction').select_option('SELL');expect(new.get_by_role('row')).to_have_count(2);expect(waiting).to_have_count(0)
                view.get_by_label('Direction').select_option('All')
                # The existing strategies stay on the page below it.
                for title in ('Swing Opportunity Finder','Swing Trading Guide','Swing setups'): expect(page.get_by_text(title,exact=False).first).to_be_visible()
                if shots: view.screenshot(path=str(Path(shots)/'triple-ema.png'))
                new.get_by_role('button').first.click();chart=view.get_by_role('region',name='Triple EMA chart for',exact=False)
                expect(chart.locator('canvas').first).to_be_visible();page.wait_for_timeout(600)
                if shots: chart.screenshot(path=str(Path(shots)/'triple-ema-chart.png'))
                chart.get_by_role('button',name='Close chart').click();expect(chart).to_have_count(0)
                for s in view.locator('summary').all(): s.click()
                text=view.inner_text()
                for wrong in ('undefined','NaN','null','[object','Infinity'): assert wrong not in text,(wrong,text[:400])
                page.set_viewport_size(dict(width=390,height=844))
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),'The page scrolls sideways on a phone'
                if shots: page.screenshot(path=str(Path(shots)/'triple-ema-phone.png'))
                assert not errors,errors
                bad=page.request.get(f'http://127.0.0.1:{server.server_port}/api/v1/market-insights/triple-ema/chart?segment=NSE_EQ&id=../x&frame=1H');assert bad.status==400
                browser.close()
        finally:
            svc.stop();server.shutdown();thread.join();server.server_close()
    print('Triple EMA: empty state, signals, waiting list, filters, chart and phone width passed.')


if __name__=='__main__':
    run()