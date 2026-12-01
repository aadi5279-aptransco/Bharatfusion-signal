"""Exercise the production bundle and local research routes on synthetic saved data."""
from contextlib import ExitStack
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import jsonify, request
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import WorkbenchStore
from insights.api import create_app
from insights.tests.test_price_basis import DAYS, DID, receipt


def run():
    with TemporaryDirectory() as tmp, ExitStack() as setup:
        directory = Path(tmp)
        reports = WorkbenchStore(directory/'reports.sqlite')
        sessions = EvidenceStore(directory/'sessions.sqlite')
        prices = EvidenceStore(directory/'prices.sqlite')
        report = reports.save(dict(dataset_id=DID, instrument=dict(symbol='EXAMPLE', segment='NSE_EQ',instrument='EQUITY'),
            holdout_start='2026-11-23T00:00:00+05:30', status='PREPARED_RESEARCH_ONLY', research_bars=216,
            excluded_session_rows=0, blockers=[], detections=[], audit={'sessions':[
                dict(date=day, present=72, classification='OBSERVED_GRID_COMPLETE') for day in DAYS]}))
        rid = report['report_id']
        for day in DAYS:
            row = receipt(day)
            row.pop('receipt_id')
            row.update(report_id=rid, checked_at=day+'T17:00:00+05:30', stock_futures={'status':'NO_TRADED_FUTURE_FOUND'})
            row['cash']['status']='BOUNDS_AGREE'
            sessions.save(row)
        for module in ('workbench','price_basis','cash_costs'):
            setup.enter_context(patch('insights.alpha.'+module+'.WorkbenchStore', return_value=reports))
        for module in ('session_evidence','price_basis','cash_costs'):
            setup.enter_context(patch('insights.alpha.'+module+'.EvidenceStore', return_value=sessions))
        setup.enter_context(patch('insights.alpha.price_basis.review_store', return_value=prices))
        fetch=setup.enter_context(patch('insights.alpha.price_basis.download', return_value=b'[]'))
        app = create_app(Mock())

        @app.before_request
        def background_data():
            path=request.path
            if path.endswith('/europe-markets'):
                return jsonify(markets=[])
            if path.endswith('/notifications'):
                return jsonify(alerts=[], unread=0)
            if path.endswith('/model-health'):
                return jsonify(research_reports=[report])
            if path.startswith('/api/') and '/research/' not in path:
                return jsonify({})

        server=make_server('127.0.0.1',0,app,threaded=True)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        setup.callback(server.server_close)
        setup.callback(server.shutdown)
        with sync_playwright() as pw:
            chrome=which('google-chrome') or which('chromium')
            browser=pw.chromium.launch(executable_path=chrome, args=['--no-sandbox'])
            page=browser.new_page()
            errors=[]
            def page_error(exc):
                errors.append(str(exc))
                print('Browser error:', exc, flush=True)
            page.on('pageerror',page_error)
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
            fetch.assert_called_once()
            assert not errors, errors
            browser.close()
        print('Production UI passed. Saved report opened, price review persisted and downloaded, two-leg charges displayed.')


if __name__=='__main__':
    run()
