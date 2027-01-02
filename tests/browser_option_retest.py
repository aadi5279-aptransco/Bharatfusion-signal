"""The breakout and retest section of both option tabs in a real browser: empty, signals, chart, filter, phone width. All prices are made up."""
from datetime import timedelta
from pathlib import Path
import logging
import os
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from browser_runtime import executable
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights.api import create_app
from insights.option_retest_finder import OptionRetest
from insights.service import InsightsService
from insights.tests.test_break_retest import BREAKOUT, HISTORY, TRAP, candles, flip, quiet
from insights.tests.test_option_retest_finder import UP, Broker, at, contracts, scaled


def run():
    shots=os.getenv('BHARATSIGNAL_SCREENSHOTS');logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory(ignore_cleanup_errors=True) as root:
        oil=[quiet(58,k) for k in range(24)]+[BREAKOUT+[BREAKOUT[-1]]*(58-len(BREAKOUT))]
        broker=Broker({'IDX_I-13':scaled(candles(HISTORY+[UP[:3]+BREAKOUT[3:]]),250),'NSE_EQ-101':scaled(candles(HISTORY+[BREAKOUT]),10),'NSE_EQ-102':scaled(candles(HISTORY+[TRAP]),10),'MCX_COMM-901':scaled(flip(candles(oil,opens=540)),70)})
        svc=InsightsService(root=root);finder=svc.option_retest=OptionRetest(broker,root,set,contracts=contracts)
        server=make_server('127.0.0.1',0,create_app(svc),threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
                page=browser.new_page(viewport=dict(width=1280,height=900))
                errors=[];page.on('pageerror',lambda exc: errors.append(str(exc)))
                page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
                def opened(tab):
                    page.goto(f'http://127.0.0.1:{server.server_port}')
                    page.locator('.sidebar nav').get_by_role('button',name=tab).click()
                    return page.get_by_role('region',name='Breakout and retest signals')
                for tab in ('Index Options','F&O Stocks'):
                    view=opened(tab)
                    for text in ('No open signal.','No level has been broken and is waiting.','No failed breakout today.','Live record: no signal given in time yet.'):
                        expect(view.get_by_text(text,exact=False)).to_be_visible()
                now=at('10:00:20')
                while now<=at('11:30:25'):
                    broker.now=now;finder.main(now);finder.shares(now,lambda: now);now+=timedelta(minutes=5)
                assert len(finder.records)>=3,finder.records.keys()
                view=opened('Index Options');cards=view.get_by_role('article');expect(cards.first).to_be_visible()
                expect(view.get_by_text('BUY NIFTY 15 DEC',exact=False)).to_be_visible();expect(view.get_by_text('BUY CRUDE OIL 16 DEC',exact=False)).to_be_visible()
                for label in ('Buy near','Stop loss','Target 1','Target 2','Price now'): expect(cards.first.get_by_text(label,exact=True)).to_be_visible()
                view.get_by_label('Show').select_option('PE');expect(cards).to_have_count(1);expect(view.get_by_text('CRUDE OIL 16 DEC',exact=False)).to_be_visible();view.get_by_label('Show').select_option('All')
                # The existing strategies stay on the page below it.
                for title in ('Underlying chart evidence','Existing rule-based research candidates'): expect(page.get_by_text(title,exact=False).first).to_be_attached()
                if shots: view.screenshot(path=str(Path(shots)/'option-retest.png'))
                cards.first.get_by_role('button',name='Show chart').click();chart=view.get_by_role('region',name='Retest chart for',exact=False)
                expect(chart.locator('canvas').first).to_be_visible();page.wait_for_timeout(600)
                if shots: chart.screenshot(path=str(Path(shots)/'option-retest-chart.png'))
                page.locator('.sidebar nav').get_by_role('button',name='F&O Stocks').click();expect(page.get_by_role('heading',name='F&O stock options',exact=False).first).to_be_visible()
                expect(page.get_by_text('No open signal.',exact=False).or_(page.get_by_role('article')).first).to_be_visible();expect(page.get_by_role('region',name='Retest chart for',exact=False)).to_have_count(0)        # A chart belongs to its own tab.
                view=opened('Index Options');cards=view.get_by_role('article');cards.first.get_by_role('button',name='Show chart').click();chart=view.get_by_role('region',name='Retest chart for',exact=False);expect(chart).to_have_count(1)
                chart.get_by_role('button',name='Close chart').click();expect(chart).to_have_count(0)
                view=opened('F&O Stocks');expect(view.get_by_text('BUY ACME 29 DEC',exact=False)).to_be_visible();expect(view.get_by_role('table',name='Traps today').get_by_text('Upward: CE buyers trapped').first).to_be_visible()
                for s in view.locator('summary').all(): s.click()
                if shots: view.screenshot(path=str(Path(shots)/'option-retest-stocks.png'))
                text=view.inner_text()
                for wrong in ('undefined','NaN','null','[object','Infinity'): assert wrong not in text,(wrong,text[:400])
                page.set_viewport_size(dict(width=390,height=844))
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),'The page scrolls sideways on a phone'
                if shots: page.screenshot(path=str(Path(shots)/'option-retest-phone.png'));view.screenshot(path=str(Path(shots)/'option-retest-phone-full.png'))
                assert not errors,errors
                for bad in ('option-retest/chart?segment=NSE_EQ&id=../x','option-retest?tab=other'): assert page.request.get(f'http://127.0.0.1:{server.server_port}/api/v1/market-insights/{bad}').status==400
                browser.close()
        finally:
            svc.stop();server.shutdown();thread.join();server.server_close()
    print('Option retest: empty state, CE and PE signals, crude oil, traps, filter, chart and phone width passed.')


if __name__=='__main__':
    run()
