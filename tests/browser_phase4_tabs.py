"""Exercise the built Market Insights UI and real Flask tab routes without a Dhan account."""
from pathlib import Path
from browser_runtime import executable
from tempfile import TemporaryDirectory
from threading import Thread
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights.api import create_app
from insights.service import InsightsService
from insights.tests.test_phase4_tabs import NOW, observation, plan


def run():
    with TemporaryDirectory() as folder:
        svc=InsightsService(root=folder)
        svc.tab_integration.store.import_records([observation({'gift_nifty':25000},subject='MARKET')])
        issued=plan()
        svc.tab_integration.clock=lambda:NOW
        svc.tab_integration.prepare('intraday',issued,NOW,set(),{})
        svc.analyse=lambda symbol,now,expiry:dict(symbol=symbol,evidence_rows=[issued['tab_evidence']],
                model_identity='NSE_EQ:2885',charts=[],candles=[])
        svc.analyse_renko=lambda symbol,now,expiry,box:dict(symbol=symbol,box=5.,usual=5.,choices=[5.],bricks=[dict(time=1795059000,minute=1795059000,open=100.,close=105.,low=100.,high=105.)],
                levels=[],previous=[],last=105.,trend='Up',run=1,reverses_at=95.,sessions=1,asof='2026-11-20T10:00:00+05:30',live=False)
        svc.analyse_choices=lambda *a,**kw:dict(indices=[],gainers=[],losers=[],fno_symbols=[],coverage=0,universe=0)
        svc.stock_scanner._write('snapshot',dict(rows=[dict(symbol='RELIANCE',company='Reliance',key='NSE_EQ:2885',
            exchange='NSE',security_id='2885',asof='2026-11-20',price=100,fno=True,evidence_version=1,
            detections=issued['charts'][0]['patterns'])],coverage={}))
        app=create_app(svc)
        server=make_server('127.0.0.1',0,app,threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
                page=browser.new_page()
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
                page.on('response',lambda res: errors.append(f'HTTP {res.status} {res.url.split("?")[0]}') if res.status>=500 else None)
                page.goto('http://127.0.0.1:'+str(server.server_port))
                nav=page.get_by_role('navigation')
                panels={'Dashboard':'Market context and top opportunities','Positional':'Positional setup evidence',
                    'Premarket analysis':'Premarket watchlist evidence','Intraday':'Intraday setup evidence','BTST':'Overnight setup evidence',
                    'FII Stock Deals':'Disclosed trades and chart evidence','Index Options':'Index option setup evidence',
                    'F&O Stocks':'Stock option setup evidence','Swing Trades':'Swing setup evidence','Multibagger':'Base and fundamental evidence',
                    'Track Record':'Signal outcomes after costs'}
                for tab,title in panels.items():
                    nav.get_by_role('button',name=tab,exact=False).click()
                    panel=page.get_by_role('region',name=title,exact=True)
                    expect(panel).to_be_visible()
                    if tab=='Track Record':
                        expect(panel.get_by_text('1 recorded rule issues.',exact=False)).to_be_visible()
                        expect(panel.get_by_text('RELIANCE · BUY',exact=True)).to_be_visible()
                nav.get_by_role('button',name='Scanner').click()
                page.locator('.scanner-view-tabs').get_by_role('button',name='Pattern evidence',exact=True).click()
                page.locator('.scanner-table summary').filter(has_text='Inside Bar').click()
                expect(page.locator('.scanner-table').get_by_text('Why this setup',exact=True)).to_be_visible()
                expect(page.get_by_role('link',name='Export filtered CSV')).to_be_visible()
                nav.get_by_role('button',name='Analyse').click()
                page.get_by_label('Instrument symbol').fill('RELIANCE')
                page.get_by_role('button',name='Analyse stock / ATM option').click()
                analyse=page.get_by_role('region',name='Chart and model evidence')
                expect(analyse.get_by_text('RELIANCE · BUY',exact=True)).to_be_visible()
                analyse.get_by_text('Why this setup').click()
                expect(analyse.get_by_text('Closed above range',exact=True)).to_be_visible()
                assert not errors,errors
                browser.close()
        finally:
            server.shutdown();thread.join();server.server_close()
    print('All 13 Phase 4 production tab views passed in Chromium, including scanner detail, analysis and the track record.')


if __name__=='__main__':
    run()
