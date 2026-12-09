"""Exercise the production bundle and local research routes on synthetic saved data."""
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from browser_runtime import executable
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from unittest.mock import Mock, patch
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
from flask import jsonify, request
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from insights.alpha import report_benchmarks, report_stress
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import WorkbenchStore
from insights.api import create_app
from insights.alpha.nse_evidence import MissingArchive, actions_url, archive_url, master_url
from insights.alpha.calendar import published_holiday
from insights.alpha.replay_eligibility import surveillance_url
from insights.tests.test_outcome_replay import csv_data, install_fixture, master, notice
from insights.tests.test_session_evidence import cash, future, market_file
from insights.tests.test_multi_validation import SECOND
from insights.tests.test_price_basis import DAYS, receipt
from insights.tests.test_research_benchmarks import daily_data, make_report, sources


def additional_stock_data(days=None):
    # Only the broker candles and archive bytes are fixtures. The application
    # prepares the report, verifies each source, replays and saves normally.
    days = days or ['2026-11-17','2026-11-18','2026-11-19','2026-11-20','2026-11-23']
    candles = [r for day in days for r in daily_data(day)]
    frame = pd.DataFrame(candles).set_index(pd.to_datetime([r['time'] for r in candles]))
    files = {}
    ordinary = dict(FinInstrmId=SECOND['id'],TckrSymb=SECOND['ticker'],ISIN=SECOND['isin'])
    for text in days[:-1]:
        day = date.fromisoformat(text)
        prior = day-timedelta(days=1)
        while prior.weekday()>=5 or published_holiday(SECOND,prior):
            prior -= timedelta(days=1)
        record = cash(TradDt=text,FinInstrmNm='Second',HghPric='131',LwPric='90',TtlTradgVol='10000000',**ordinary)
        files[archive_url('CM',day)] = market_file('CM',[record],day)
        files[archive_url('FO',day)] = market_file('FO',[future(TradDt=text,TckrSymb='SECOND')],day)
        files[master_url(day)] = files[master_url(prior)] = master(ElgbltyClsgAuctnSsn='1',**ordinary)
        files[surveillance_url(prior)] = csv_data(notice(Symbol='SECOND'))
        files[actions_url(day,'SECOND')] = b'[]'
    def download(url):
        if url not in files:
            raise MissingArchive('Synthetic archive is absent for this date.')
        return files[url]
    return frame,download


def seed_probability_history(stores, comparisons, stresses):
    """Build a longer synthetic history from the actual pattern, fill and stress engines."""
    sessions=[]
    day=date(2026,8,3)
    while len(sessions)<60:
        if day.weekday()<5 and not published_holiday(SECOND,day):
            sessions.append(day.isoformat())
        day+=timedelta(days=1)
    selections=[]
    for start in range(0,len(sessions),10):
        days=sessions[start:start+10]
        lookback=(date.fromisoformat(days[-1])-date.fromisoformat(days[0])).days+1
        for i in range(2):
            symbol='DEMO'+str(i)
            instrument=dict(SECOND,id=str(310+i),isin='INE333A0101'+str(i),ticker=symbol,symbol=symbol)
            def history(text):
                rows=daily_data(text)
                if (sessions.index(text)+i)%2:
                    rows[38].update(low=99.9,high=110,close=105)
                    rows[39].update(high=110,open=105,low=99,close=100)
                return rows
            with patch('insights.tests.test_research_benchmarks.IDENTITY',instrument),patch('insights.tests.test_research_benchmarks.daily_data',side_effect=history):
                rid=make_report(stores,days[:-1],days[-1],days[-1],lookback)
            benchmark=report_benchmarks.run(rid,**stores,fetch=sources,output=comparisons)
            receipt=report_stress.run(rid,benchmark['receipt_id'],**stores,comparisons=comparisons,output=stresses)
            selections.append(dict(report_id=rid,stress_id=receipt['receipt_id']))
    return selections


def run():
    with TemporaryDirectory() as tmp, ExitStack() as setup:
        directory = Path(tmp)
        replay_id, replay_inputs = install_fixture(directory)
        reports = WorkbenchStore(directory/'reports.sqlite')
        sessions = EvidenceStore(directory/'sessions.sqlite')
        prices = EvidenceStore(directory/'prices.sqlite')
        price_item = dict(symbol='EXAMPLE',segment='NSE_EQ',instrument='EQUITY')
        price_snapshot = replay_inputs['datasets'].save(dict(manifest=dict(instrument=price_item,timeframe='5m',
            as_of='2026-11-23T17:00:00+05:30',requested_days=7),rows=[]))
        report = reports.save(dict(dataset_id=price_snapshot['dataset_id'], instrument=price_item,
            holdout_start='2026-11-23T00:00:00+05:30', status='PREPARED_RESEARCH_ONLY', research_bars=216,
            excluded_session_rows=0, blockers=[], detections=[], audit={'sessions':[
                dict(date=day, present=72, classification='OBSERVED_GRID_COMPLETE') for day in DAYS]}))
        rid = report['report_id']
        for day in DAYS:
            row = receipt(day)
            row.pop('receipt_id')
            row.update(report_id=rid,dataset_id=price_snapshot['dataset_id'], checked_at=day+'T17:00:00+05:30', stock_futures={'status':'NO_TRADED_FUTURE_FOUND'})
            row['cash']['status']='BOUNDS_AGREE'
            sessions.save(row)
        for module in ('workbench','price_basis','cash_costs','session_replay','report_benchmarks'):
            setup.enter_context(patch('insights.alpha.'+module+'.WorkbenchStore', return_value=reports))
        for module in ('session_evidence','price_basis','cash_costs','session_replay','report_benchmarks'):
            setup.enter_context(patch('insights.alpha.'+module+'.EvidenceStore', return_value=sessions))
        setup.enter_context(patch('insights.alpha.price_basis.review_store', return_value=prices))
        fetch=setup.enter_context(patch('insights.alpha.price_basis.download', return_value=b'[]'))
        setup.enter_context(patch('insights.alpha.session_replay.DatasetStore',return_value=replay_inputs['datasets']))
        setup.enter_context(patch('insights.alpha.session_replay.replay_store',return_value=replay_inputs['output']))
        archives=setup.enter_context(patch('insights.alpha.session_replay.download',side_effect=replay_inputs['fetch']))
        bench='insights.alpha.report_benchmarks.'
        setup.enter_context(patch(bench+'DatasetStore',return_value=replay_inputs['datasets']))
        setup.enter_context(patch(bench+'replay_store',return_value=replay_inputs['output']))
        setup.enter_context(patch(bench+'benchmark_store',return_value=EvidenceStore(directory/'bench.sqlite')))
        benchmark_sources=setup.enter_context(patch(bench+'download',side_effect=sources))
        stress='insights.alpha.report_stress.'
        setup.enter_context(patch(stress+'WorkbenchStore',return_value=reports))
        setup.enter_context(patch(stress+'DatasetStore',return_value=replay_inputs['datasets']))
        setup.enter_context(patch(stress+'EvidenceStore',return_value=sessions))
        setup.enter_context(patch(stress+'replay_store',return_value=replay_inputs['output']))
        setup.enter_context(patch(stress+'benchmark_store',return_value=EvidenceStore(directory/'bench.sqlite')))
        setup.enter_context(patch(stress+'stress_store',return_value=EvidenceStore(directory/'stress.sqlite')))
        val = 'insights.alpha.validation_reports.'
        for name,store in (('WorkbenchStore',reports),('DatasetStore',replay_inputs['datasets']),('EvidenceStore',sessions),
                           ('replay_store',replay_inputs['output']),('benchmark_store',EvidenceStore(directory/'bench.sqlite')),
                           ('stress_store',EvidenceStore(directory/'stress.sqlite')),('validation_store',EvidenceStore(directory/'validation.sqlite'))):
            setup.enter_context(patch(val+name,return_value=store))
        setup.enter_context(patch('insights.alpha.workbench.DatasetStore',return_value=replay_inputs['datasets']))
        svc = Mock()
        svc.root = directory
        svc._job_lock = Lock()
        svc._lookup.return_value = SECOND
        svc.broker.history.return_value,second_archives = additional_stock_data()
        app = create_app(svc)

        @app.before_request
        def background_data():
            path=request.path
            if path.endswith('/europe-markets'):
                return jsonify(markets=[])
            if path.endswith('/notifications'):
                return jsonify(alerts=[], unread=0)
            if path.endswith('/model-health'):
                return jsonify(research_reports=reports.inventory())
            if path.startswith('/api/') and '/research/' not in path:
                return jsonify({})

        server=make_server('127.0.0.1',0,app,threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        setup.callback(server.server_close)
        setup.callback(server.shutdown)
        with sync_playwright() as pw:
            chrome=executable()
            browser=pw.chromium.launch(executable_path=chrome, args=['--no-sandbox'])
            page=browser.new_page()
            errors=[]
            def page_error(exc):
                errors.append(str(exc))
                print('Browser error:', exc, flush=True)
            page.on('pageerror',page_error)
            page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
            page.on('response',lambda res: errors.append(f'HTTP {res.status} {res.url.split("?")[0]}') if res.status>=500 else None)
            page.goto('http://127.0.0.1:'+str(server.server_port))

            def open_report():
                page.get_by_role('button',name='Model Health').click()
                page.get_by_text('Saved reports',exact=True).click()
                page.get_by_role('button',name='Open '+rid[:8]).click()

            open_report()
            page.get_by_role('button',name='Review price adjustments').click()
            expect(page.get_by_text('Exchange ranges match',exact=True)).to_be_visible()
            page.get_by_label('Buy price').fill('1360')
            page.get_by_label('Sell price').fill('1360')
            page.get_by_label('Shares',exact=True).fill('100')
            page.get_by_role('button',name='Estimate charges').click()
            expect(page.get_by_text('Estimated charges ₹95.40',exact=False)).to_be_visible()
            with page.expect_download() as file:
                page.get_by_text('Download price review',exact=True).click()
            saved=json.loads(file.value.path().read_text())
            assert saved['review']['report_id']==rid and len(saved['review']['sessions'])==3
            page.reload()
            open_report()
            expect(page.get_by_text('Exchange ranges match',exact=True)).to_be_visible()
            page.get_by_role('button',name='Open '+replay_id[:8]).click()
            page.get_by_role('button',name='Compare benchmarks').click()
            page.get_by_role('button',name='Prepare missing replays and compare').click()
            expect(page.get_by_text('Single-report diagnostic',exact=False)).to_be_visible()
            expect(page.get_by_text('Nifty 50 price index',exact=False)).to_be_visible()
            with page.expect_download() as benchmark_file:
                page.get_by_text('Download benchmark comparison',exact=True).click()
            comparison=json.loads(benchmark_file.value.path().read_text())['comparison']
            assert comparison['report_id']==replay_id and comparison['mode']=='SINGLE_REPORT_DIAGNOSTIC'
            assert comparison['random']['paths']==64 and comparison['holdout_evaluated'] is False
            page.get_by_role('button',name='Run stress tests').click()
            expect(page.get_by_text('Stress test saved.',exact=True)).to_be_visible()
            expect(page.get_by_role('rowheader',name='Double charges',exact=True).first).to_be_visible()
            page.get_by_text('Session results and concentration',exact=True).click()
            expect(page.get_by_role('columnheader',name='Net excluding this session')).to_be_visible()
            page.get_by_text('Gains and losses on completed trades',exact=True).click()
            page.get_by_label('Group results by').select_option('patterns')
            with page.expect_download() as stress_file:
                page.get_by_text('Download stress report',exact=True).click()
            result=json.loads(stress_file.value.path().read_text())['stress_report']
            assert result['benchmark_id']==comparison['receipt_id'] and result['preset_count']==12
            assert result['scenarios'][0]['net_inr']==comparison['rule']['net_inr']
            page.reload()
            page.get_by_role('button',name='Model Health').click()
            page.get_by_text('Saved reports',exact=True).click()
            page.get_by_role('button',name='Open '+replay_id[:8]).click()
            expect(page.get_by_role('cell',name='Stop',exact=True)).to_be_visible()
            expect(page.get_by_text('Bullish Engulfing',exact=False).first).to_be_visible()
            with page.expect_download() as replay_file:
                page.get_by_text('Download saved replays',exact=True).click()
            replay=json.loads(replay_file.value.path().read_text())
            assert replay['sessions'][0]['resolved']>0 and replay['sessions'][0]['report_id']==replay_id
            page.reload()
            page.get_by_role('button',name='Model Health').click()
            page.get_by_text('Saved reports',exact=True).click()
            page.get_by_role('button',name='Open '+replay_id[:8]).click()
            expect(page.get_by_role('cell',name='Stop',exact=True)).to_be_visible()
            expect(page.get_by_text('Single-report diagnostic',exact=False)).to_be_visible()
            expect(page.get_by_text('Download stress report',exact=True)).to_be_visible()
            assert benchmark_sources.call_count==2
            assert archives.call_count==2
            fetch.assert_called_once()
            page.get_by_text('Multi-stock validation',exact=True).click()
            page.get_by_role('checkbox',name=re.compile(replay_id[:8])).check()
            page.get_by_role('button',name='Run validation',exact=True).click()
            expect(page.get_by_role('heading',name='Single-stock result')).to_be_visible()
            archives.side_effect=second_archives
            page.get_by_label('Date template').select_option(replay_id)
            page.get_by_label('Additional stock').fill('SECOND')
            page.get_by_role('button',name='Add and verify stock').click()
            expect(page.get_by_text('SECOND is ready.',exact=False)).to_be_visible(timeout=90000)
            page.get_by_role('button',name='Run validation',exact=True).click()
            expect(page.get_by_role('heading',name='Multi-stock result')).to_be_visible()
            with page.expect_download() as validation_file:
                page.get_by_text('Download validation report',exact=True).click()
            validation=json.loads(validation_file.value.path().read_text())['validation']
            assert validation['securities']==2 and validation['unique_dates']==4 and validation['stock_sessions']==5
            assert validation['holdout_evaluated'] is False and validation['walk_forward']['folds']==[]
            page.get_by_text('Phase 3 model experiments',exact=True).click()
            page.get_by_role('button',name='Run model experiment').click()
            expect(page.get_by_role('heading',name='MORE HISTORY')).to_be_visible(timeout=30000)
            with page.expect_download() as lab_file:
                page.get_by_text('Download model experiment',exact=True).click()
            experiment=json.loads(lab_file.value.path().read_text())['experiment']
            assert experiment['model'] is None and experiment['research_dates'] and not experiment['holdout_evaluated']
            page.get_by_text('Shared portfolio · cash and F&O',exact=True).click()
            page.get_by_role('button',name='Run shared portfolio').click()
            expect(page.get_by_role('heading',name='SOURCE REVIEW')).to_be_visible(timeout=30000)
            with page.expect_download() as portfolio_file:
                page.get_by_text('Download model experiment',exact=True).click()
            portfolio=json.loads(portfolio_file.value.path().read_text())['experiment']
            assert portfolio['book_version'] and portfolio['model'] is None
            assert portfolio['frames']==['5m','15m','1h'] and any('uncovered' in b for b in portfolio['blockers'])
            before=(archives.call_count,benchmark_sources.call_count,svc.broker.history.call_count)
            svc.broker.history.assert_called_once()
            page.reload()
            page.get_by_role('button',name='Model Health').click()
            page.get_by_text('Multi-stock validation',exact=True).click()
            page.get_by_text('Saved validation reports',exact=True).click()
            page.get_by_role('button',name='Open validation '+validation['receipt_id'][:8]).click()
            expect(page.get_by_role('heading',name='Multi-stock result')).to_be_visible()
            assert before==(archives.call_count,benchmark_sources.call_count,svc.broker.history.call_count)
            expect(page.get_by_text('More history needed.',exact=True)).to_be_visible()
            second=next(m for m in validation['members'] if m['ticker']=='SECOND')
            page.get_by_label('Date template').select_option(second['report_id'])
            earlier_days=['2026-11-03','2026-11-04','2026-11-05','2026-11-06','2026-11-09',
                          '2026-11-11','2026-11-12','2026-11-13','2026-11-16']
            svc.broker.history.return_value,archives.side_effect=additional_stock_data(earlier_days)
            page.get_by_role('button',name='Add earlier history').click()
            expect(page.get_by_text('The earlier window ends 2026-11-16.',exact=False)).to_be_visible(timeout=90000)
            page.get_by_role('button',name='Run validation',exact=True).click()
            expect(page.get_by_role('heading',name='Probability and uncertainty')).to_be_visible(timeout=15000)
            with page.expect_download() as extended_file:
                page.get_by_text('Download validation report',exact=True).click()
            extended=json.loads(extended_file.value.path().read_text())
            from insights.alpha.report_check import inspect_export
            assert not inspect_export(extended)['issues']
            checked=extended['validation']['probability_check']
            assert checked['status']=='NEED_MODEL' and checked['metrics'] is None
            assert extended['validation']['unique_dates']==12
            assert checked['stages']['model']['resolved']==extended['validation']['pooled']['trades']
            assert svc.broker.history.call_count==2
            stores=dict(reports=reports,datasets=replay_inputs['datasets'],sessions=sessions,replays=replay_inputs['output'])
            longer=seed_probability_history(stores,EvidenceStore(directory/'bench.sqlite'),EvidenceStore(directory/'stress.sqlite'))
            panel=page.locator('.validation-panel')
            panel.get_by_role('button',name='Refresh report list').click()
            checked_boxes=panel.get_by_role('checkbox',checked=True)
            while checked_boxes.count():
                checked_boxes.first.uncheck()
            for item in longer:
                panel.get_by_role('checkbox',name=re.compile(item['report_id'][:8])).check()
            panel.get_by_role('button',name='Run validation',exact=True).click()
            expect(panel.get_by_text('Historical probability results.',exact=True)).to_be_visible(timeout=60000)
            panel.get_by_text('Calibration by probability band',exact=True).click()
            expect(panel.get_by_role('columnheader',name='Observed profitable')).to_be_visible()
            panel.get_by_text('Uncertainty coverage',exact=True).click()
            expect(panel.get_by_text('Nominal coverage 90.0%.',exact=False)).to_be_visible()
            panel.get_by_text('Historical trade predictions',exact=True).click()
            expect(panel.get_by_role('columnheader',name='Realised net R')).to_be_visible()
            with page.expect_download() as mature_file:
                panel.get_by_text('Download validation report',exact=True).click()
            export=json.loads(mature_file.value.path().read_text())
            assert not inspect_export(export)['issues']
            metrics=export['validation']['probability_check']['metrics']
            assert metrics['resolved']>=20 and metrics['complete_dates']>=10
            print('Synthetic probability test completed on',metrics['resolved'],'later trades and',metrics['complete_dates'],'dates.')
            assert not errors, errors
            browser.close()
        print('Production UI passed. Verified price reviews, replay, benchmarks, stress scenarios, breakdowns, a newly captured second stock, earlier historical capture, calibration and uncertainty on later trades, exact receipt downloads and offline reopen.')


if __name__=='__main__':
    run()
