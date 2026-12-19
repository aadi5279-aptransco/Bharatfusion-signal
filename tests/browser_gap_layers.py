"""The trap, level and gap-up layers in a real browser: lists, notes, empty states, phone width. All shares are made up."""
from datetime import date, datetime, timedelta
from pathlib import Path
import logging
import os
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from browser_runtime import executable
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights import gap_finder, gap_study
from insights.api import create_app
from insights.config import IST
from insights.gap_finder import GapFinder
from insights.service import InsightsService
from insights.tests.test_gap_finder import HOLIDAYS, Market


def run():
    shots=os.getenv('BHARATSIGNAL_SCREENSHOTS');logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory(ignore_cleanup_errors=True) as source, TemporaryDirectory(ignore_cleanup_errors=True) as root, patch.object(gap_study,'MIN_TURNOVER',1e6):
        # The made-up market ends on the last real session, so the page's own clock sees a current list.
        last=datetime.now(IST).date()
        if not gap_finder.trading(last,HOLIDAYS): last=gap_finder.step(last,HOLIDAYS,-1)
        market=Market(source,last=last)
        before=gap_finder.step(last,HOLIDAYS,-1)
        svc=InsightsService(root=root);finder=svc.gap_finder=GapFinder(market,root,lambda: HOLIDAYS)
        server=make_server('127.0.0.1',0,create_app(svc),threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        def at(day,clock):
            h,m=map(int,clock.split(':'));market.now=datetime(day.year,day.month,day.day,h,m,5,tzinfo=IST);finder.tick(market.now)
        try:
            with sync_playwright() as driver:
                browser=driver.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
                page=browser.new_page(viewport=dict(width=1280,height=900))
                errors=[];page.on('pageerror',lambda exc: errors.append(str(exc)))
                page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
                def opened():
                    page.goto(f'http://127.0.0.1:{server.server_port}')
                    page.locator('.sidebar nav').get_by_role('button',name='BTST').click()
                    return page.get_by_role('region',name='Gap-up finder')
                view=opened()
                expect(view.get_by_text('The next list appears here at about 2:50 PM')).to_be_visible()
                expect(view.get_by_text('The daily record appears after the first evening update.')).to_be_visible()
                for day in (before,last):
                    for clock in ('08:00','12:00','13:50','14:50'): at(day,clock)
                at(last,'18:05')                 # The evening update settles the earlier list.
                listed=finder.view(market.now)['current']['rows']
                # An existing BTST candidate keeps its own card and only gains a note.
                with svc._lock: svc._snapshots['btst-closing']=dict(status='PRELIMINARY BTST WATCHLIST',candidates=[dict(symbol=listed[1]['symbol'],instrument_id=listed[1]['id'],status='WATCH',research_score=55)],confirmed=[])
                view=opened()
                table=view.get_by_role('table',name='Gap-up list',exact=True)
                expect(table.get_by_role('row')).to_have_count(11)
                expect(table.get_by_text(listed[0]['symbol'],exact=True)).to_be_visible()
                expect(view.get_by_text('Live record')).to_be_visible()
                gainers=view.get_by_role('table',name='Daily top gainers')
                expect(gainers.get_by_role('row')).to_have_count(11)
                sessions=view.get_by_label('Session')
                assert sessions.locator('option').count()==gap_finder.SESSIONS
                sessions.select_option(index=5)
                expect(gainers.get_by_text('No list that day').first).to_be_visible()
                expect(page.get_by_text('Also number 2 on today’s gap-up list')).to_be_visible()
                expect(page.get_by_text('NEW · BTST Closing Strength',exact=False)).to_be_visible()
                text=view.inner_text()
                assert '-0.0%' not in text
                for wrong in ('undefined','NaN','null','[object','Infinity'): assert wrong not in text,(wrong,text[:400])
                if shots: view.screenshot(path=str(Path(shots)/'gap-finder.png'))
                page.set_viewport_size(dict(width=390,height=844))
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),'The page scrolls sideways on a phone'
                if shots: page.screenshot(path=str(Path(shots)/'gap-finder-phone.png'))
                assert not errors,errors
                browser.close()
        finally:
            svc.stop();server.shutdown();thread.join();server.server_close()
    print('Gap-up layer: empty state, list, record, month table, BTST note and phone width passed.')


if __name__=='__main__':
    run()