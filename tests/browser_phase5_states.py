"""Empty, failed and stale states, IST clocks, Indian numbers and the disclaimer on every tab."""
from pathlib import Path
import json
import re
from tempfile import TemporaryDirectory
from threading import Thread
import sys
from unittest.mock import patch

from browser_runtime import executable

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server
from insights import pattern_policy
from insights.api import create_app
from insights.service import InsightsService

TABS=('Dashboard','AI Dash board','Analyse','Premarket analysis','Intraday','BTST','Positional','Index Options','F&O Stocks','Swing Trades',
      'Multibagger','FII Stock Deals','Scanner','Track Record','Model Health')
RAW_CLOCK=re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d')
UNGROUPED_RUPEES=re.compile(r'₹\s?\d{5,}')


def page_text_issues(page):
    # Collapsed sections hold the evidence, so they are read too.
    page.evaluate("document.querySelectorAll('details').forEach(d=>{d.open=true})")
    text=page.locator('body').inner_text()
    issues=['unformatted time '+m for m in RAW_CLOCK.findall(text)[:3]]
    issues+=['ungrouped amount '+m for m in UNGROUPED_RUPEES.findall(text)[:3]]
    issues+=[w for w in ('undefined','NaN','[object Object]') if re.search(r'(?<!\w)'+re.escape(w)+r'(?!\w)',text)]
    return issues


def open_tab(page, name):
    page.locator('.sidebar nav').get_by_role('button',name=name,exact=False).first.click()
    expect(page.get_by_role('heading',name=name,exact=True).first).to_be_visible()


def visit_every_tab(page, pause=350):
    """Text problems by tab. Used with fixtures here and with real saved candles by the simulated day."""
    problems={}
    for name in TABS:
        open_tab(page,name)
        page.wait_for_timeout(pause)
        issues=page_text_issues(page)
        if not page.get_by_text('not investment advice',exact=False).first.is_visible():
            issues.append('disclaimer missing')
        if issues:
            problems[name]=issues
    return problems


def run():
    with TemporaryDirectory() as folder:
        policy=Path(folder)/'policy.json'
        rows=[dict(timeframe='daily',pattern='Doji',direction='BUY',trades=12345,win_rate=.401,expectancy_r=-.1051,profit_factor=.8,holdout_trades=210,
                   holdout_expectancy_r=-.08,enabled=False,reasons=['Loses money after costs'])]
        pattern_policy.write(rows,'0'*64,dict(tested_from='2016-11-01',tested_to='2025-11-28',holdout_from='2025-12-01',holdout_to='2026-12-07',stocks=170,costs='Fixture costs'),policy)
        svc=InsightsService(root=folder)
        svc._snapshots['dashboard']=dict(status='HISTORICAL SNAPSHOT — NOT LIVE',not_live=True,session_date='2026-12-08',data_asof='2026-12-08T15:25:00+05:30',
            updated_at='2026-12-08T20:00:00+05:30',data_age_minutes=275,indices=[dict(symbol='NIFTY 50',bias='BULLISH',score=40,session_change=.4,
            session_points=123456.5,session_date='2026-12-08',asof='2026-12-08T15:25:00+05:30',not_live=True)],sectors=[],coverage=dict(indices=1,sectors=0))
        for name in ('intraday','btst','index-options','fo-stocks','swing-trades','multibagger'):
            svc._snapshots[name]['updated_at']='2026-12-08T15:05:00+05:30'
        # Rows with large rupee amounts and server times, as real scans return them.
        stamp='2026-12-08T09:46:05.123456+05:30'
        svc._snapshots['pre-market'].update(candidates=[dict(symbol='WATCHED',ticker='WATCHED',setup_metrics=dict(average_turnover_cr=12345.67),
            setups=[dict(strategy='NR7',direction='WATCH',watch_above=123456.5,watch_below=120000.,score=50,reason='Narrow range')])])
        svc._snapshots['swing-trades'].update(
            opportunity_watch=[dict(symbol='WATCHED',setup='EMA21 pullback',close=123456.5,avg_traded_value_lakh=1234567.8)],
            guide_layer=[dict(symbol='WATCHED',matched_setups=['VCP'],asof=stamp,freshness='CURRENT',average_turnover_cr=23456.78,note='Fixture')])
        svc._snapshots['multibagger'].update(candidates=[dict(symbol='WATCHED',score=5,score_max=12,last_close=123456.5,market_cap_cr=1234567.,
            avg_daily_traded_value_lakh=345678.9,asof=stamp)])
        svc._snapshots['intraday'].update(liquidity=dict(nifty500=dict(status='READY',constituents=500,mapped=498,retrieved_at=stamp,origin='Fixture')))
        svc.fii_holdings_manager.import_csv(b'Symbol,Previous pct,Current pct,Previous quarter,Current quarter\r\nWATCHED,10,11.5,2026-06-30,2026-09-30\r\n')
        # No broker is configured here; its honest 503 is covered by the failure checks below.
        svc.analyse_choices=lambda *a,**kw: dict(indices=[],gainers=[],losers=[],fno_symbols=[],coverage=0,universe=0)
        app=create_app(svc)
        server=make_server('127.0.0.1',0,app,threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        try:
            with patch.object(pattern_policy,'PATH',policy), sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
                # A traveller's laptop must still show exchange time.
                context=browser.new_context(timezone_id='America/New_York',locale='en-US')
                page=context.new_page()
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('console',lambda m: errors.append(m.text) if m.type=='error' else None)
                failed=[]
                page.on('response',lambda r: failed.append(f'HTTP {r.status} '+r.url.replace(base,'')) if r.status>=500 else None)
                page.goto(base)
                expect(page.get_by_text('HISTORICAL SNAPSHOT — NOT LIVE',exact=False).first).to_be_visible()
                expect(page.get_by_text(re.compile(r'8 Dec 2026, 3:25\s?pm',re.I)).first).to_be_visible()
                expect(page.get_by_text('1,23,456.5',exact=False).first).to_be_visible()
                problems=visit_every_tab(page)
                assert not problems,json.dumps(problems,ensure_ascii=False)
                for name,shown in (('Premarket analysis','₹12,345.67 crore'),('Swing Trades','₹12,34,567.8 lakh'),('Swing Trades','₹23,456.78 Cr'),
                                   ('Multibagger','₹3,45,678.9 lakh')):
                    open_tab(page,name)
                    page.wait_for_timeout(350)
                    page.evaluate("document.querySelectorAll('details').forEach(d=>{d.open=true})")
                    expect(page.get_by_text(shown,exact=False).first).to_be_visible()
                open_tab(page,'Intraday')
                expect(page.get_by_text(re.compile(r'List retrieved: 8 Dec 2026, 9:46\s?am IST',re.I)).first).to_be_visible()
                open_tab(page,'Model Health')
                table=page.get_by_role('region',name='Chart patterns on past data')
                expect(table.get_by_text('No pattern passed every test',exact=False)).to_be_visible()
                expect(table.get_by_text('12,345',exact=True)).to_be_visible()
                expect(table.get_by_text('−0.11 R',exact=True)).to_be_visible()
                assert not errors,(errors,failed)
                # The tab service fails: say so, keep the disclaimer, recover on the next refresh.
                broken=re.compile('/api/v1/market-insights/(intraday|swing-trades|track-record|model-health)')
                page.route(broken,lambda r: r.fulfill(status=503,content_type='application/json',body='{"error":"Dhan data is unavailable"}'))
                for name in ('Intraday','Swing Trades','Track Record','Model Health'):
                    open_tab(page,name)
                    expect(page.get_by_text('Dhan data is unavailable',exact=False).first).to_be_visible()
                    expect(page.get_by_text('not investment advice',exact=False).first).to_be_visible()
                page.unroute(broken)
                open_tab(page,'Intraday')
                expect(page.get_by_text('Dhan data is unavailable',exact=False)).to_have_count(0)
                crashes=[e for e in errors if '503' not in e]
                assert not crashes,crashes
                browser.close()
        finally:
            server.shutdown();thread.join();server.server_close()
    print('Every tab passed empty, failed and stale states with IST times, Indian numbers and the disclaimer.')


if __name__=='__main__':
    run()