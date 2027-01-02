"""Local Flask API. Does not expose Dhan credentials or order endpoints."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
import csv,io,json,re
from insights.config import IST,API_BIND
from insights.service import InsightsService,DISCLAIMER


def _content_id(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


PIECE=16384   # Bytes sent at a time. See tests/test_page_delivery.py for why.


def create_app(service=None):
    from flask import Flask,request,jsonify,send_from_directory
    path=Path(__file__).resolve().parent.parent/'web'/'dist'
    app=Flask(__name__,static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=2_100_000,JSON_SORT_KEYS=False)
    service=service or InsightsService()
    app.extensions['insights_service']=service
    @app.get('/api/v1/market-insights/model-health')
    def model_health():
        from insights.alpha import health
        from insights.alpha.datasets import DatasetStore
        from insights.alpha.workbench import WorkbenchStore
        try:
            from insights.alpha.lab_registry import Registry
            from insights.config import ROOT
            root=getattr(service,'root',None)
            registry=Registry(root if isinstance(root,(str,Path)) else ROOT)
            state=registry.status()
            model=health()
            program=registry.records(('ENROLLED','PAUSED'),limit=1)
            model['automatic_training']=bool(program and program[0]['kind']=='ENROLLED')
            if state['latest_freeze']:
                from insights.alpha.model_lab import code_hash
                model.update(champion=state['champion'],challenger=state['latest_freeze']['receipt'],
                             status='PAPER CHAMPION' if state['champion'] else 'FROZEN MODEL IN FORWARD OBSERVATION')
                if not state['champion'] and state['latest_freeze']['code_hash']!=code_hash():
                    model['status']='MODEL VERSION CHANGED — RERUN EXPERIMENT'
            from insights import pattern_policy
            return jsonify(**model,datasets=DatasetStore().inventory(),research_reports=WorkbenchStore().inventory(),pattern_tests=pattern_policy.summary())
        except Exception:return jsonify(error='Research dataset inventory unavailable; inspect local storage'),503

    @app.post('/api/v1/market-insights/research/capture')
    def research_capture():
        from insights.alpha.datasets import capture
        if request.remote_addr not in ('127.0.0.1','::1'):
            return jsonify(error='Local requests only'),403
        from urllib.parse import urlsplit
        if urlsplit(request.host_url).hostname not in ('127.0.0.1','localhost','::1'):
            return jsonify(error='Local host required'),403
        origin=request.headers.get('Origin')
        if origin and origin!=request.host_url.rstrip('/'):
            return jsonify(error='Same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body) not in ({'symbol','days'},{'symbol','days','end_date'}):
            return jsonify(error='Provide a symbol, calendar days and optional historical end date.'),400
        try:return jsonify(capture(service,body['symbol'],body['days'],datetime.now(IST),end_date=body.get('end_date')))
        except ValueError as exc:return jsonify(error=str(exc)[:160]),400
        except Exception:return jsonify(error='Snapshot failed; check Dhan data access and local storage. No dataset was certified.'),503
    @app.post('/api/v1/market-insights/research/repair')
    def research_repair():
        from insights.alpha.repair import repair
        from urllib.parse import urlsplit
        if (request.remote_addr not in ('127.0.0.1','::1') or
            urlsplit(request.host_url).hostname not in ('127.0.0.1','localhost','::1') or
            request.headers.get('Origin',request.host_url.rstrip('/'))!=request.host_url.rstrip('/')):
            return jsonify(error='Local same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'dataset_id'}:
            return jsonify(error='Provide dataset_id'),400
        try:return jsonify(repair(service,body['dataset_id'],datetime.now(IST)))
        except ValueError:return jsonify(error='Invalid or unsupported snapshot; no repair performed'),400
        except Exception:return jsonify(error='Repair failed; check local data access and storage. No training approval granted.'),503
    def research_local():
        from urllib.parse import urlsplit
        return (request.remote_addr in ('127.0.0.1','::1') and
                urlsplit(request.host_url).hostname in ('127.0.0.1','localhost','::1') and
                request.headers.get('Origin',request.host_url.rstrip('/'))==request.host_url.rstrip('/'))

    from insights.alpha.validation_api import register as register_validation
    register_validation(app,service,research_local)
    from insights.alpha.lab_api import register as register_model_lab
    register_model_lab(app,service,research_local)
    from insights.ai_dashboard.api import register as register_ai_dashboard
    register_ai_dashboard(app,service,research_local)
    from insights.tab_api import register as register_tabs,describe
    register_tabs(app,service,research_local)
    def with_evidence(tab,data):
        from insights.service import _holiday_set
        return describe(service,tab,data,datetime.now(IST),_holiday_set())

    from insights.alpha.report_jobs import ReportJobs, ReportQueueFull
    from insights.alpha.workbench import PreparationInputError

    def run_report(dataset_id, holdout_start, progress):
        from insights.alpha.workbench import prepare_saved
        return prepare_saved(service, dataset_id, holdout_start, progress=progress)

    report_jobs = ReportJobs(run_report)

    @app.get('/api/v1/market-insights/research/prepare')
    def research_prepare_help():
        # Otherwise the GET catch-all serves the React dashboard for this URL.
        if not research_local():
            return jsonify(error='Local same-origin requests only'), 403
        return jsonify(error='Open Model Health, select a snapshot and holdout date, then click Prepare research report.'), 405, {'Allow': 'POST, OPTIONS'}

    @app.post('/api/v1/market-insights/research/prepare')
    def research_prepare():
        from flask import url_for
        from insights.alpha.workbench import WorkbenchStore
        if not research_local(): return jsonify(error='Local same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'dataset_id','holdout_start'}:
            return jsonify(error='Provide dataset_id and holdout_start'),400
        try:
            job = report_jobs.submit(body['dataset_id'], body['holdout_start'])
        except PreparationInputError as exc:
            return jsonify(error=str(exc)), 400
        except ReportQueueFull:
            return jsonify(error='Three research reports are already running or queued. Try again when one finishes.'), 429, {'Retry-After': '2'}
        except RuntimeError:
            return jsonify(error='Could not start the research worker. Please retry.'), 503
        preferences = {p.strip().lower() for p in request.headers.get('Prefer', '').split(',')}
        if 'respond-async' in preferences:
            state = report_jobs.status(job.job_id)
            code = 200 if state['status'] in ('READY', 'FAILED') else 202
            return jsonify(state), code, {'Location': url_for('research_job', job_id=job.job_id),
                                         'Cache-Control': 'no-store'}
        # Older installed frontends and scripts expect the finished report on POST.
        job.done.wait()
        if job.error:
            return jsonify(error=job.error), job.error_code
        try:
            return jsonify(WorkbenchStore().view(job.report_id))
        except Exception:
            return jsonify(error='The saved report could not be opened. Check Saved reports in Model Health.'), 503

    @app.get('/api/v1/market-insights/research/jobs/<job_id>')
    def research_job(job_id):
        if not research_local():
            return jsonify(error='Local same-origin requests only'), 403
        state = report_jobs.status(job_id)
        if state is None:
            return jsonify(error='This job is no longer tracked. Check Saved reports or prepare it again.'), 404
        return jsonify(state), 200, {'Cache-Control': 'no-store'}

    @app.get('/api/v1/market-insights/research/report/<report_id>')
    def research_report(report_id):
        from insights.alpha.workbench import WorkbenchStore
        if not research_local():return jsonify(error='Local same-origin requests only'),403
        try:return jsonify(WorkbenchStore().view(report_id))
        except ValueError:return jsonify(error='Report missing or corrupt'),404
        except Exception:return jsonify(error='Research report unavailable'),503

    import sqlite3
    from threading import Lock
    evidence_lock = Lock()

    @app.route('/api/v1/market-insights/research/report/<report_id>/evidence', methods=['GET', 'POST'])
    def session_evidence(report_id):
        from insights.alpha.session_evidence import EvidenceStore, verify_day
        from insights.alpha.workbench import WorkbenchStore
        if not research_local():
            return jsonify(error='Local same-origin requests only'), 403
        if not _content_id(report_id):
            return jsonify(error='Invalid report ID.'), 400
        if request.method in ('GET', 'HEAD'):
            try:
                WorkbenchStore().read(report_id)
            except ValueError:
                return jsonify(error='Report missing or corrupt.'), 404
            except (OSError, sqlite3.Error):
                return jsonify(error='Saved report storage is unavailable.'), 503
            try:
                return jsonify(sessions=EvidenceStore().latest(report_id)), 200, {'Cache-Control': 'no-store'}
            except (ValueError, OSError, sqlite3.Error):
                return jsonify(error='Saved evidence could not be read.'), 503
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {'date'} or not isinstance(body['date'], str):
            return jsonify(error='Provide one research session date.'), 400
        if not evidence_lock.acquire(blocking=False):
            return jsonify(error='Another NSE evidence request is running. Try again shortly.'), 409
        try:
            return jsonify(verify_day(report_id, body['date'])), 200, {'Cache-Control': 'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            app.logger.exception('Unable to store or verify research session evidence')
            return jsonify(error='The historical evidence check failed. Check local storage and retry.'), 503
        finally:
            evidence_lock.release()

    @app.route('/api/v1/market-insights/research/report/<report_id>/price-basis', methods=['GET', 'POST'])
    def report_price_basis(report_id):
        from insights.alpha.price_basis import build_review, saved_review
        if not research_local():
            return jsonify(error='Local same-origin requests only.'), 403
        if request.method != 'POST':
            try:
                return jsonify(saved_review(report_id)), 200, {'Cache-Control': 'no-store'}
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            except (OSError, sqlite3.Error):
                return jsonify(error='Saved price review is unavailable.'), 503
        if request.get_json(silent=True) != {}:
            return jsonify(error='Dates and source identity are taken from the saved report.'), 400
        if not evidence_lock.acquire(blocking=False):
            return jsonify(error='Another NSE evidence check is in progress. Retry when it finishes.'), 409
        try:
            return jsonify(build_review(report_id)), 200, {'Cache-Control': 'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, sqlite3.Error):
            return jsonify(error='Could not read or save the price review.'), 503
        finally:
            evidence_lock.release()

    @app.route('/api/v1/market-insights/research/report/<report_id>/outcomes', methods=['GET', 'POST'])
    def historical_outcomes(report_id):
        from insights.alpha.session_replay import run_day, saved
        if not research_local():
            return jsonify(error='Local same-origin requests only.'), 403
        if request.method != 'POST':
            try:
                return jsonify(saved(report_id)), 200, {'Cache-Control': 'no-store'}
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            except (OSError, sqlite3.Error):
                return jsonify(error='Saved replays are unavailable.'), 503
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {'date'} or not isinstance(body['date'], str):
            return jsonify(error='Select one research session date.'), 400
        if not evidence_lock.acquire(blocking=False):
            return jsonify(error='Another historical check is running. Retry after it finishes.'), 409
        try:
            return jsonify(run_day(report_id, body['date'])), 200, {'Cache-Control': 'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, sqlite3.Error):
            return jsonify(error='Could not read or save the historical replay.'), 503
        finally:
            evidence_lock.release()

    @app.route('/api/v1/market-insights/research/report/<report_id>/benchmarks', methods=['GET','POST'])
    def report_benchmarks(report_id):
        from insights.alpha.report_benchmarks import run, saved
        if not research_local():
            return jsonify(error='Local same-origin requests only.'),403
        if request.method!='POST':
            receipt = request.args.get('receipt')
            if receipt is not None and not _content_id(receipt):
                return jsonify(error='Invalid benchmark receipt.'),400
            try:
                result=saved(report_id) if receipt is None else saved(report_id, receipt_id=receipt)
                if request.args.get('download')=='1':
                    result={k:result[k] for k in ('export_type','comparison','inputs_changed')}
                return jsonify(result),200,{'Cache-Control':'no-store'}
            except ValueError as exc:
                return jsonify(error=str(exc)),400
            except (OSError,sqlite3.Error):
                return jsonify(error='The saved benchmark could not be opened.'),503
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'reference_report_id'}:
            return jsonify(error='Provide the earlier report ID, or null for a single report.'),400
        reference=body['reference_report_id']
        if reference is not None and not _content_id(reference):
            return jsonify(error='Invalid earlier report ID.'),400
        if not evidence_lock.acquire(blocking=False):
            return jsonify(error='Another historical check is in progress. Retry when it finishes.'),409
        try:
            return jsonify(run(report_id,reference)),200,{'Cache-Control':'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)),400
        except (OSError,sqlite3.Error):
            return jsonify(error='Could not read or save the historical comparison.'),503
        finally:
            evidence_lock.release()

    @app.route('/api/v1/market-insights/research/report/<report_id>/stress', methods=['GET','POST'])
    def report_stress(report_id):
        from insights.alpha.report_stress import run, saved
        if not research_local():
            return jsonify(error='Local same-origin requests only.'), 403
        if not _content_id(report_id):
            return jsonify(error='Invalid report ID.'), 400
        if request.method != 'POST':
            receipt = request.args.get('receipt')
            if receipt is not None and not _content_id(receipt):
                return jsonify(error='Invalid stress report receipt.'), 400
            try:
                return jsonify(saved(report_id, receipt)), 200, {'Cache-Control':'no-store'}
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            except (OSError, sqlite3.Error):
                return jsonify(error='The saved stress test could not be opened.'), 503
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {'benchmark_id'} or not _content_id(body['benchmark_id']):
            return jsonify(error='Select one saved benchmark comparison.'), 400
        if not evidence_lock.acquire(blocking=False):
            return jsonify(error='Another historical check is running. Retry when it finishes.'), 409
        try:
            return jsonify(run(report_id, body['benchmark_id'])), 200, {'Cache-Control':'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, sqlite3.Error):
            return jsonify(error='Could not read the local evidence or save the stress test.'), 503
        finally:
            evidence_lock.release()

    @app.post('/api/v1/market-insights/research/report/<report_id>/cost-preview')
    def report_cost_preview(report_id):
        from insights.alpha.cash_costs import estimate
        if not research_local():
            return jsonify(error='Local same-origin requests only.'), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {'day', 'buy', 'sell', 'quantity'}:
            return jsonify(error='Provide a session, buy price, sell price and quantity.'), 400
        try:
            return jsonify(estimate(report_id, **body)), 200, {'Cache-Control': 'no-store'}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, sqlite3.Error):
            return jsonify(error='Saved session evidence is unavailable.'), 503

    @app.post('/api/v1/market-insights/research/review')
    def research_review():
        from insights.alpha.workbench import WorkbenchStore
        if not research_local():return jsonify(error='Local same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'report_id','review_id','verdict','note'}:
            return jsonify(error='Provide report_id, review_id, verdict and note'),400
        try:return jsonify(WorkbenchStore().review(**body,now=datetime.now(IST).isoformat()))
        except (ValueError,TypeError):return jsonify(error='Invalid review; choose a detection, verdict and note'),400
        except Exception:return jsonify(error='Review could not be saved'),503

    from insights.app_controls import register
    register(app)
    from insights.data_layer.transport import first
    from insights.ready import MARK,Ready
    # What is asked for on a page goes before the requests of the background scans at Dhan.
    @app.before_request
    def _asked_first():first(not request.headers.get(MARK))
    @app.teardown_request
    def _asked_done(_error=None):first(False)
    def _a_market_is_open():
        try:return any(service.expiry._open_now(n,datetime.now(IST)) for n in ('NIFTY','CRUDEOIL'))
        except Exception:return True
    ready=app.extensions['ready']=Ready(app,_a_market_is_open)
    # The lists made ready in the background (insights/ready.py) are there at once; everything else is worked out as before.
    @app.before_request
    def _ready():
        got=ready.answer(request.path,request.query_string.decode('latin-1')) if request.method=='GET' and not request.headers.get(MARK) else None
        if got:return app.response_class(got[0],mimetype='application/json',headers={'X-Kept-Seconds':str(got[1])})
    @app.before_request
    def limit_requests():
        # Only the CSV import needs a larger body than existing endpoints.
        if request.path not in ('/api/v1/market-insights/qglp/import','/api/v1/market-insights/fii-holdings/import','/api/v1/market-insights/scanner/metadata') and (request.content_length or 0)>16384:
            return jsonify(error='Request too large'),413
        if request.method=='POST' and request.path.startswith(('/api/v1/market-insights/index-options/','/api/v1/market-insights/notifications/', '/api/v1/market-insights/events/','/api/v1/market-insights/qglp/','/api/v1/market-insights/fii-holdings/','/api/v1/market-insights/scanner/','/api/v1/market-insights/positional/','/api/v1/technical/paper','/api/v1/expiry/')):
            if request.remote_addr not in ('127.0.0.1','::1'):
                return jsonify(error='Local requests only'),403
            origin=request.headers.get('Origin')
            if origin and origin!=request.host_url.rstrip('/'):
                return jsonify(error='Same-origin requests only'),403

    @app.get('/api/v1/market-insights/premarket-followthrough')
    def premarket_followthrough():
        snap=service.premarket_followthrough.snapshot()
        # The screen lists each saved pass by its status and setups; the per-share rows of every pass stay on the server
        # (they made this answer about 600 KB, fetched again on every poll).
        passes={k:dict(status=v.get('status'),signals=v.get('signals') or [],historical=v.get('historical'),updated_at=v.get('updated_at'))
                for k,v in (snap.get('passes') or {}).items() if isinstance(v,dict)}
        return jsonify(with_evidence('pre-market-live',dict(snap,passes=passes)))

    @app.get('/api/v1/market-insights/event-calendar')
    def event_calendar():return jsonify(service.event_center.snapshot())

    @app.get('/api/v1/market-insights/notifications')
    def notifications():return jsonify(service.event_center.notifications())

    @app.post('/api/v1/market-insights/notifications/read')
    def notifications_read():
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body) not in ({'through'},{'id'}):return jsonify(error='Provide through or id'),400
        value=next(iter(body.values()))
        if type(value) is not int or not 0<=value<=9223372036854775807:return jsonify(error='Invalid notification identifier'),400
        try:
            if 'id' in body:service.event_center.mark_read(notification_id=value)
            else:service.event_center.mark_read(value)
            return jsonify(status='OK',**service.event_center.notifications())
        except Exception:return jsonify(error='Could not mark notifications read'),503

    @app.get('/api/v1/market-insights/notifications/desktop')
    def desktop_settings():return jsonify(service.desktop.snapshot())

    @app.post('/api/v1/market-insights/notifications/desktop')
    def desktop_save():
        try:return jsonify(service.desktop.save(request.get_json(silent=True)))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except OSError:return jsonify(error='The choice could not be saved'),503

    @app.post('/api/v1/market-insights/notifications/desktop/test')
    def desktop_test():return jsonify(service.desktop.test())

    @app.post('/api/v1/market-insights/events/add')
    def events_add():
        body=request.get_json(silent=True)
        if not isinstance(body,dict):return jsonify(error='Expected event details'),400
        try:return jsonify(service.event_center.add_event(body))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Could not save event'),503

    @app.post('/api/v1/market-insights/events/remove')
    def events_remove():
        body=request.get_json(silent=True) or {}
        if not isinstance(body,dict) or not isinstance(body.get('id'),str):return jsonify(error='Event ID required'),400
        try:service.event_center.remove_event(body['id'])
        except Exception:return jsonify(error='Could not remove event'),503
        return jsonify(status='OK')

    @app.get('/api/v1/market-insights/qglp')
    def qglp():return jsonify(service.qglp_research.snapshot())

    @app.get('/api/v1/market-insights/qglp/template')
    def qglp_template():
        from insights.qglp import COLUMNS
        buf=io.StringIO();csv.writer(buf).writerow(COLUMNS.keys())
        return app.response_class(buf.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=qglp_template.csv'})

    @app.post('/api/v1/market-insights/qglp/import')
    def qglp_import():
        upload=request.files.get('file')
        if upload is None:return jsonify(error='Choose a UTF-8 CSV file'),400
        try:
            result=service.qglp_research.import_csv(upload.stream.read(2_000_001),request.form.get('asof'),request.form.get('period_end'),request.form.get('source',''))
            return jsonify(result)
        except (ValueError,UnicodeError,csv.Error) as exc:return jsonify(error=str(exc)),400
        except OSError:return jsonify(error='Could not save QGLP import; previous data retained'),500

    @app.post('/api/v1/market-insights/index-options/refresh')
    def index_refresh():
        result=service.request_index_refresh()
        return jsonify(result),202 if result['status']=='STARTED' else 409

    @app.get('/api/v1/market-insights/index-orderflow')
    def index_orderflow():return jsonify(service.index_orderflow.snapshot())

    @app.get('/api/v1/market-insights/positional')
    def positional():return jsonify(with_evidence('positional',service.positional_scanner.snapshot()))

    @app.post('/api/v1/market-insights/positional/refresh')
    def positional_refresh():
        result=service.positional_scanner.request()
        return jsonify(result),202 if result['status']=='STARTED' else 409

    def scanner_query(export=False):
        raw=request.args.get('filters','{}')
        if len(raw)>5000:raise ValueError('Too many filters')
        return service.stock_scanner.snapshot(filters=json.loads(raw),
            sort=request.args.get('sort','symbol'),order=request.args.get('order','asc'),
            page=1 if export else int(request.args.get('page',1)),
            page_size=None if export else min(100,int(request.args.get('page_size',50))))

    @app.get('/api/v1/market-insights/scanner')
    def scanner():
        try:return jsonify(scanner_query())
        except (ValueError,TypeError) as exc:return jsonify(error=str(exc)),400

    @app.post('/api/v1/market-insights/scanner/refresh')
    def scanner_refresh():
        try:result=service.stock_scanner.start(request.get_json(silent=True))
        except (ValueError,TypeError) as exc:return jsonify(error=str(exc)),400
        status=result['status']
        return jsonify(result),202 if status=='STARTED' else 409 if status=='BUSY' else 429 if status=='RATE_LIMITED' else 503

    @app.post('/api/v1/market-insights/scanner/cancel')
    def scanner_cancel():return jsonify(service.stock_scanner.cancel())

    @app.post('/api/v1/market-insights/scanner/metadata')
    def scanner_metadata():
        upload=request.files.get('file')
        if upload is None:return jsonify(error='Choose a metadata CSV'),400
        try:return jsonify(service.stock_scanner.import_metadata(upload.stream.read(2_000_001)))
        except (ValueError,UnicodeError) as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/market-insights/scanner/metadata-template')
    def scanner_metadata_template():
        return app.response_class('Exchange,Security ID,As of,Source,Sector,Industry,Indices,Market cap cr,PE,ROE,Debt equity,Dividend yield\r\n',
            mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=scanner_metadata.csv'})

    @app.get('/api/v1/market-insights/scanner/export')
    def scanner_export():
        try:result=scanner_query(export=True)
        except (ValueError,TypeError) as exc:return jsonify(error=str(exc)),400
        columns=['symbol','company','exchange','security_id','fno','sector','industry','price','change_pct','volume',
                 'avg_volume','rvol','rsi','sma20','sma50','sma200','perf_week','perf_month','perf_quarter',
                 'market_cap_cr','pe','roe','debt_equity','dividend_yield','metadata_asof','metadata_source','asof','freshness','source']
        buf=io.StringIO();writer=csv.writer(buf);columns=list(columns)+['chart_timeframe','pattern_asof','pattern_names','rule_score','ai_probability_pct','turnover'];writer.writerow(columns)
        def safe(v):
            if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):return "'"+v
            return '' if v is None else v
        for row in result['rows']:writer.writerow([safe(row.get(k)) for k in columns])
        return app.response_class('\ufeff'+buf.getvalue(),mimetype='text/csv',
            headers={'Content-Disposition':'attachment; filename=indian_stock_scanner.csv'})

    @app.get('/api/v1/market-insights/fii-holdings')
    def fii_holdings():
        result=service.fii_holdings_manager.snapshot()
        # The deal symbols define a scan universe, not verified FII activity.
        symbols=sorted({r[2] for r in service.fii_deals_manager.store.recent(15)})
        result.update(deal_symbols=symbols[:200],deal_symbol_count=len(symbols))
        return jsonify(result)

    @app.get('/api/v1/market-insights/fii-holdings/template')
    def fii_holdings_template():
        return app.response_class('Symbol,Previous pct,Current pct,Previous quarter,Current quarter\r\n',
            mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=fii_holdings_template.csv'})

    @app.post('/api/v1/market-insights/fii-holdings/refresh')
    def refresh_fii_holdings():
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict):return jsonify(error='Expected JSON with symbols'),400
        try:result=service.fii_holdings_manager.start(payload.get('symbols'))
        except ValueError as exc:return jsonify(error=str(exc)),400
        status=result['status']
        return jsonify(result),202 if status=='STARTED' else 409 if status=='BUSY' else 429

    @app.post('/api/v1/market-insights/fii-holdings/import')
    def import_fii_holdings():
        upload=request.files.get('file')
        if upload is None:return jsonify(error='Choose a CSV file'),400
        try:result=service.fii_holdings_manager.import_csv(upload.stream.read(2_000_001))
        except (ValueError,UnicodeError) as exc:return jsonify(error=str(exc)),400
        return jsonify(result)
    # This is always loopback; Flask dev server is NOT for a public-facing deployment.
    @app.after_request
    def safe_headers(response):
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; base-uri 'self'; object-src 'none'"
        if response.is_sequence and not response.direct_passthrough:      # Files are already read in small blocks.
            body=response.get_data()
            if len(body)>PIECE:
                response.response=[body[i:i+PIECE] for i in range(0,len(body),PIECE)]
        return response

    @app.post('/api/v1/market-insights/patterns/scan')
    def patterns_scan():
        from urllib.parse import urlsplit
        from insights.pattern_engine import inspect
        from insights.service import _holiday_set
        if (request.remote_addr not in ('127.0.0.1','::1') or
            urlsplit(request.host_url).hostname not in ('localhost','127.0.0.1','::1') or
            request.headers.get('Origin',request.host_url.rstrip('/'))!=request.host_url.rstrip('/')):
            return jsonify(error='Local same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'symbol','timeframe'}:
            return jsonify(error='Provide symbol and timeframe'),400
        try:return jsonify(inspect(service,body['symbol'],body['timeframe'],datetime.now(IST),_holiday_set()))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Pattern source unavailable; no entry inferred'),503

    @app.get('/api/v1/health')
    def health():return jsonify(service.health())

    @app.get('/api/v1/market-insights/gap-finder')
    def gap_finder():
        return jsonify(service.gap_finder.view(datetime.now(IST)))

    @app.get('/api/v1/market-insights/triple-ema')
    def triple_ema():
        return jsonify(service.triple_ema.view(datetime.now(IST)))

    @app.get('/api/v1/market-insights/triple-ema/chart')
    def triple_ema_chart():
        segment,number,name=(request.args.get(k,'') for k in ('segment','id','frame'))
        if segment not in ('NSE_EQ','IDX_I') or not number.isascii() or not number.isdigit() or len(number)>10 or name not in ('1H','1D'):
            return jsonify(error='Choose a share or index from the Triple EMA tables'),400
        data=service.triple_ema.chart(segment,number,name)
        return jsonify(data) if data else (jsonify(error='No saved candles for this chart yet'),404)

    @app.get('/api/v1/market-insights/option-retest')
    def option_retest():
        tab=request.args.get('tab','index')
        if tab not in ('index','stocks'):return jsonify(error='Choose index or stocks'),400
        return jsonify(service.option_retest.view(tab,datetime.now(IST)))

    @app.get('/api/v1/market-insights/option-retest/chart')
    def option_retest_chart():
        segment,number=(request.args.get(k,'') for k in ('segment','id'))
        if segment not in ('NSE_EQ','IDX_I','MCX_COMM') or not number.isascii() or not number.isdigit() or len(number)>10:
            return jsonify(error='Choose a name from the breakout and retest tables'),400
        data=service.option_retest.chart(segment,number,datetime.now(IST))
        return jsonify(data) if data else (jsonify(error='No candles for this chart yet'),404)

    @app.get('/api/v1/market-insights/<module>')
    def module(module):
        if module not in ('dashboard','pre-market','intraday','btst','btst-closing','index-options','fo-stocks','swing-trades','multibagger'):
            return jsonify(error='Unknown Market Insights module'),404
        data=service.snapshot(module)
        if module=='pre-market' and callable(getattr(service,'premarket_rebuilding',None)):
            data=dict(data,rebuilding=service.premarket_rebuilding())
        if module in ('intraday','fo-stocks','index-options'):
            from insights.alpha.lab_registry import Registry
            from insights.config import ROOT
            import sqlite3
            root=getattr(service,'root',None)
            try:
                ranked=Registry(root if isinstance(root,(str,Path)) else ROOT).opportunities(datetime.now(IST))
            except (OSError,sqlite3.Error,KeyError,ValueError):
                ranked=dict(status='MODEL_EVIDENCE_UNAVAILABLE',model=None,items=[])
            items=[r for r in ranked['items'] if r.get('tab','intraday')==module]
            data=dict(data,model_opportunities=dict(ranked,items=items[:8] if module=='fo-stocks' else items))
        if module=='btst-closing' and hasattr(service,'gap_finder'):
            data=service.gap_finder.mark(data,datetime.now(IST))
        return jsonify(with_evidence(module,data))

    @app.get('/api/v1/market-insights/fii-stock-deals')
    def fii_stock_deals():
        try:return jsonify(with_evidence('fii-stock-deals',service.fii_stock_deals(datetime.now(IST))))
        except (OSError,ValueError,RuntimeError):
            return jsonify(status='FII DEAL HISTORY UNAVAILABLE',bought=[],sold=[],
                data_scope='NSE disclosed bulk/block deals only'),503

    @app.post('/api/v1/market-insights/fii-stock-deals/refresh')
    def refresh_fii_stock_deals():
        result=service.request_fii_deals_refresh(datetime.now(IST))
        status=result.get('status')
        return jsonify(result),202 if status=='STARTED' else 409 if status=='ALREADY RUNNING' else 429 if status=='ALREADY ATTEMPTED' else 503

    @app.get('/api/v1/market-insights/participant-positioning')
    def participant_positioning():
        try:return jsonify(service.participant_positioning(datetime.now(IST)))
        except (ValueError,RuntimeError,OSError):
            return jsonify(status='UNAVAILABLE — NSE POSITION DATABASE',
                           participants={},overall_direction='UNAVAILABLE'),503

    @app.get('/api/v1/market-insights/participant-trend')
    def participant_trend():
        try:return jsonify(service.participant_trend(datetime.now(IST)))
        except Exception:return jsonify(status='UNAVAILABLE',rows=[],expiries=[]),503

    @app.get('/api/v1/fundamentals')
    def fundamentals_saved():
        return jsonify(service.fundamentals.saved())

    @app.get('/api/v1/fundamentals/shortlist/<style>')
    def fundamentals_shortlist(style):
        try:return jsonify(service.shortlists.snapshot(style))
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/fundamentals/<symbol>/versions')
    def fundamentals_versions(symbol):
        try:return jsonify(service.fundamentals.versions(symbol))
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/fundamentals/<symbol>/versions/<vid>')
    def fundamentals_version(symbol,vid):
        try:return jsonify(service.fundamentals.version(symbol,vid))
        except ValueError as exc:return jsonify(error=str(exc)),404

    @app.get('/api/v1/fundamentals/<symbol>/compare')
    def fundamentals_compare(symbol):
        try:return jsonify(service.fundamentals.compare(symbol,request.args.get('a'),request.args.get('b')))
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/fundamentals/<symbol>')
    def fundamentals_report(symbol):
        try:
            if request.args.get('make')!='1':
                r=service.fundamentals.report(symbol)
                if r is not None:return jsonify(r)
            assumptions={}
            for key in ('growth','terminal','discount','cost_of_equity'):
                v=request.args.get(key)
                if v not in (None,''):
                    x=float(v)
                    if not -20<=x<=40:raise ValueError(f'{key} must be between -20 and 40')
                    assumptions[key]=x
            return jsonify(service.fundamentals.analyse(symbol,refresh=request.args.get('refresh')=='1',assumptions=assumptions or None))
        except PermissionError as exc:return jsonify(error=str(exc)),429
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception as exc:return jsonify(error=f'Report failed: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/sector-flow')
    def sector_flow():
        try:return jsonify(service.sector_flow.snapshot())
        except Exception:return jsonify(error='Sector lists could not be built just now'),503

    @app.get('/api/v1/technical')
    def technical_saved():
        return jsonify(service.technical.saved())

    @app.get('/api/v1/technical/paper')
    def technical_paper():
        try:return jsonify(service.technical.paper.view())
        except Exception:return jsonify(error='Paper trades could not be read just now'),503

    @app.post('/api/v1/technical/paper')
    def technical_paper_open():
        body=request.get_json(silent=True) or {}
        try:return jsonify(service.technical.paper_open(body.get('symbol'),body.get('style')))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be opened just now'),503

    @app.get('/api/v1/technical/paper/fno-stocks')
    def technical_paper_fno():
        try:return jsonify(service.technical.tickets.choices())
        except Exception:return jsonify(error='The F&O list could not be read just now'),503

    @app.get('/api/v1/technical/paper/stock')
    def technical_paper_preview():
        try:return jsonify(service.technical.tickets.preview(request.args.get('symbol'),request.args.get('side')))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not price this option just now; try again in a moment'),503

    @app.post('/api/v1/technical/paper/stock')
    def technical_paper_stock():
        body=request.get_json(silent=True) or {}
        try:return jsonify(service.technical.tickets.open(body.get('symbol'),body.get('side')))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be opened just now'),503

    @app.get('/api/v1/expiry/analyse')
    def expiry_analyse():
        try:
            if request.args.get('kept')=='1':                 # a page that just opened: the last background reading, and the page reads a new one after it
                got=service.expiry.kept(request.args.get('name') or 'NIFTY')
                if got:return jsonify(got)
            return jsonify(service.expiry.analyse(request.args.get('name') or 'NIFTY',request.args.get('expiry') or None,
                                                  refresh=request.args.get('refresh')=='1'))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not be read for this underlying just now; try again in a moment'),503

    @app.get('/api/v1/chart-link/levels/<symbol>')
    def chart_link_levels(symbol):
        # Read-only, for the AI Chart Reader on this PC: Dhan candles by symbol turned into period levels. No account data.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.chart_link.levels(symbol,request.args.get('opening') or 15))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not be read for this symbol just now; try again in a moment'),503

    @app.get('/api/v1/chart-link/candles/<symbol>')
    def chart_link_candles(symbol):
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.chart_link.candles(symbol,request.args.get('tf') or '5m',request.args.get('count') or 300))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not be read for this symbol just now; try again in a moment'),503

    @app.get('/api/v1/chart-link/drawings/<symbol>')
    def chart_link_drawings(symbol):
        # Read-only: zones, trendlines, channels, pitchfork, Fibonacci and a guide from Dhan candles, for the AI Chart Reader.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.chart_link.drawings(symbol,request.args.get('tf') or '5m',request.args.get('count') or 400))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not be read for this symbol just now; try again in a moment'),503

    @app.get('/api/v1/combined/<symbol>')
    def combined_view(symbol):
        # The combined technical and fundamental assessment: the technical analysis runs if needed (10-40 s); make=1 also makes
        # a missing fundamental report (one company page).
        try:return jsonify(service.combined.view(symbol,make=request.args.get('make')=='1',wait=True))
        except PermissionError as exc:return jsonify(error=str(exc)),429
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception as exc:return jsonify(error=f'The combined assessment failed: {type(exc).__name__}'),503

    @app.get('/api/v1/research/recent')
    def research_recent():
        return jsonify(service.research_desk.recent())

    @app.get('/api/v1/research/<symbol>/history')
    def research_history(symbol):
        # The INSTITUTIONAL RESEARCH dashboard's history: fundamental versions, combined and technical journals. Read-only.
        try:return jsonify(service.research_desk.history(symbol))
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/chart-link/verdict/<symbol>')
    def chart_link_verdict(symbol):
        # Read-only, for the AI Chart Reader on this PC: today's tested lists that include this share.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.chart_verdict(symbol))
        except Exception as exc:return jsonify(error=f'The tested lists could not be read just now ({type(exc).__name__})'),503

    @app.get('/api/v1/chart-link/options/<symbol>')
    def chart_link_options(symbol):
        # Read-only, for the AI Chart Reader on this PC: call/put buildup and OI walls of an index, Crude Oil or F&O share.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.expiry.recent(symbol))
        except Exception as exc:return jsonify(error=f'The option chain reading failed ({type(exc).__name__})'),503

    @app.get('/api/v1/chart-link/company/<symbol>')
    def chart_link_company(symbol):
        # Read-only, for the AI Chart Reader on this PC: the saved fundamental report and today's technical analysis combined.
        # Never reads a company page; a technical analysis not made today starts in the background and the answer says so.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.combined.view(symbol,make=False,wait=False))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The combined assessment could not be made just now; try again in a moment'),503

    @app.get('/api/v1/chart-link/mtf/<symbol>')
    def chart_link_mtf(symbol):
        # Read-only: the chart's timeframe and the higher ones, built together, for the AI Chart Reader on this PC.
        if request.remote_addr not in ('127.0.0.1','::1'):return jsonify(error='Local requests only'),403
        try:return jsonify(service.chart_link.mtf(symbol,request.args.get('tf') or '5m'))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not be read for this symbol just now; try again in a moment'),503

    @app.get('/api/v1/expiry/summary')
    def expiry_summary():
        return jsonify(service.expiry.summary())

    @app.get('/api/v1/market-insights/fno-movers')
    def fno_movers():
        # The F&O shares most likely to make a big move today, with CE or PE and option prices. Research only; nothing is ordered.
        try:return jsonify(service.movers.board())
        except Exception as exc:return jsonify(error=f'The big-movers list could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/expiry/live')
    def expiry_live():
        # Index Options: 30-second prices and the one steady call per index (insights/expiry/live.py). Research only; nothing is ordered.
        return jsonify(service.expiry.desk.board((request.args.get('name') or '').upper() or None))

    @app.post('/api/v1/technical/paper/call')
    def technical_paper_call():
        body=request.get_json(silent=True) or {}
        try:return jsonify(service.technical.call_paper(body.get('name')))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be opened just now'),503

    @app.get('/api/v1/expiry/entry-check')
    def expiry_entry_check():
        # The seven checks before an option entry, call and put side of every index. Research only; nothing is ordered.
        return jsonify(service.expiry.entry_board())

    @app.get('/api/v1/expiry/buildup')
    def expiry_buildup():
        # Call buildup against put buildup, the OI walls and the plan of every index. Watch-only; nothing is ordered.
        return jsonify(service.expiry.buildup())

    @app.get('/api/v1/expiry/stocks')
    def expiry_stocks():
        return jsonify(service.expiry.stocks)

    @app.get('/api/v1/expiry/candidates')
    def expiry_candidates():
        # The best three readings of the six engines (insights/expiry/intel.py): indices and Crude Oil, or F&O shares. NO TRADE is an answer; nothing is ordered.
        return jsonify(service.expiry.candidates(stocks=request.args.get('kind')=='stocks'))

    @app.get('/api/v1/expiry/history')
    def expiry_history():
        # The timeline of today and the replay of a kept day, from the app's own snapshots.
        name,day=request.args.get('name') or 'NIFTY',request.args.get('day') or None
        if len(name)>30 or day and not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):return jsonify(error='Choose an underlying and a day'),400
        return jsonify(service.expiry.history(name,day))

    @app.get('/api/v1/expiry/risk')
    def expiry_risk():
        return jsonify(service.expiry.risk.state())

    @app.post('/api/v1/expiry/risk')
    def expiry_risk_save():
        # The user's own limits, kept on this PC only. They can only stop a signal, never make one.
        try:service.expiry.risk.save(request.get_json(silent=True) or {})
        except ValueError as exc:return jsonify(error=str(exc)),400
        except OSError:return jsonify(error='The limits could not be saved'),503
        return jsonify(service.expiry.risk.state())

    @app.get('/api/v1/expiry/performance')
    def expiry_performance():
        return jsonify(service.expiry.performance())

    @app.post('/api/v1/technical/paper/expiry')
    def technical_paper_expiry():
        body=request.get_json(silent=True) or {}
        try:return jsonify(service.technical.expiry_paper(body.get('name'),body.get('expiry'),six=body.get('rule')=='six'))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be opened just now'),503

    @app.get('/api/v1/technical/strike-oi')
    def technical_strike_oi():
        try:
            if request.args.get('kept')=='1':
                got=service.technical.strike.kept(request.args.get('index'))
                if got:return jsonify(got)
            return jsonify(service.technical.strike.analyse(request.args.get('index'),request.args.get('strike') or None,request.args.get('expiry') or None))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='Dhan could not read this strike just now; try again in a moment'),503

    @app.post('/api/v1/technical/paper/strike')
    def technical_paper_strike():
        body=request.get_json(silent=True) or {}
        try:return jsonify(service.technical.strike_paper(body.get('index'),body.get('strike'),body.get('expiry')))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be opened just now'),503

    @app.post('/api/v1/technical/paper/<trade_id>/close')
    def technical_paper_close(trade_id):
        try:return jsonify(service.technical.paper_close(trade_id))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='The paper trade could not be closed just now'),503

    @app.get('/api/v1/technical/<symbol>')
    def technical_report(symbol):
        # Read-only: completed Dhan candles for one share on every timeframe. No orders are ever placed.
        try:
            if request.args.get('kept')=='1':
                got=service.technical.kept(symbol)
                if got:return jsonify(got)
            return jsonify(service.technical.analyse(symbol,refresh=request.args.get('refresh')=='1'))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception as exc:return jsonify(error=f'Technical analysis failed ({type(exc).__name__}); the Dhan candles may be unavailable right now.'),503

    @app.post('/api/v1/fundamentals/<symbol>/ai')
    def fundamentals_ai(symbol):
        try:return jsonify(service.fundamentals.start_ai(symbol)),202
        except ValueError as exc:return jsonify(error=str(exc)),400

    @app.get('/api/v1/market-insights/swing-setups')
    def swing_setups():
        try:return jsonify(service.swing_setups())
        except Exception:return jsonify(status='UNAVAILABLE',rows=[],note='The swing setups are unavailable.'),503

    @app.get('/api/v1/market-insights/growth-swing')
    def growth_swing():
        # Swing setups of companies with TTM sales growth above their 3-year rate and a TTM profit. Research only; nothing is ordered.
        try:return jsonify(service.growth_swing())
        except Exception as exc:return jsonify(error=f'The growth list could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/weekly-watch')
    def weekly_watch():
        # The weekly watchlist of Swing Trades, made on Saturday or Sunday. Research only; nothing is ordered.
        try:return jsonify(service.weekly_watch())
        except Exception as exc:return jsonify(error=f'The list could not be read: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/own-setups/<tab>')
    def own_setups(tab):
        # The user's own strategies for Swing Trades and Positional. Research only; nothing is ordered.
        if tab not in ('swing','positional'):return jsonify(error='Choose swing or positional'),400
        try:return jsonify(service.own_setups(tab))
        except Exception as exc:return jsonify(error=f'The list could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/preopen-imbalance')
    def preopen_imbalance():
        # NSE's 09:08 pre-open list ranked by the buy or sell side waiting near the opening price, plus Dhan's order book.
        try:return jsonify(service.preopen_imbalance())
        except Exception as exc:return jsonify(note=f'The pre-open list could not be read: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/stretch-0930')
    def stretch_0930():
        # Shares 25% or more above (SELL) or below (BUY) their 20-day average at 09:30. Research only; nothing is ordered.
        try:return jsonify(service.stretch_0930())
        except Exception as exc:return jsonify(note=f'The 09:30 stretch list could not be read: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/stretch-swing')
    def stretch_swing():
        # The same rule held for a week, for Swing Trades. Watch only: it lost on the later test year. Nothing is ordered.
        try:return jsonify(service.stretch_swing())
        except Exception as exc:return jsonify(note=f'The one-week stretch list could not be read: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/opening-top5')
    def opening_top5():
        try:return jsonify(service.opening_top5())
        except Exception:return jsonify(note='The 09:40 list is unavailable.'),503

    @app.get('/api/v1/market-insights/strong/<name>')
    def strong(name):
        # The short list that leads Intraday, Swing Trades, Positional and Multibagger. Research only; nothing is ordered.
        if name not in ('intraday','swing','positional','multibagger'):return jsonify(error='Unknown tab'),404
        try:return jsonify(service.strong.intraday() if name=='intraday' else service.strong.tab(name))
        except Exception as exc:return jsonify(error=f'The strong stocks list could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/next-day')
    def next_day():
        # The plan for the next session of NIFTY and SENSEX, as it was last made. Research only; nothing is ordered.
        try:return jsonify(service.next_day.snapshot())
        except Exception as exc:return jsonify(error=f'The analysis could not be read: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/my-rules/<name>')
    def my_rules(name):
        # The user's rules for swing trading and for investing, as the list that leads three tabs. Research only; nothing is ordered.
        if name not in ('swing','positional','multibagger'):return jsonify(error='Unknown tab'),404
        try:return jsonify(service.rules_tab(name))
        except Exception as exc:return jsonify(error=f'The list could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/fundamentals/<symbol>/hold-check')
    def hold_check(symbol):
        # Who holds the share and why: index funds, fund managers, the crowd. Needs a saved report.
        try:return jsonify(service.hold_check(symbol))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception as exc:return jsonify(error=f'The hold check could not be made: {type(exc).__name__}'),503

    @app.get('/api/v1/market-insights/smart-money/<name>')
    def smart_money(name):
        if name not in ('intraday','fno','swing','positional','multibagger'):return jsonify(error='Unknown tab'),404
        return jsonify(service.smart_money_tab(name))

    @app.post('/api/v1/market-insights/participant-positioning/refresh')
    def participant_refresh():
        result=service.request_participant_refresh(datetime.now(IST))
        code=(202 if result['status']=='STARTED' else
              409 if result['status']=='REFRESH ALREADY RUNNING' else
              429 if result['status']=='ALREADY CHECKED IN THIS WINDOW' else 503)
        return jsonify(result),code

    @app.get('/api/v1/market-insights/analyse/choices')
    def analyse_choices():
        try:return jsonify(service.analyse_choices(datetime.now(IST)))
        except (ValueError,RuntimeError):
            return jsonify(status='UNAVAILABLE',indices=[],gainers=[],losers=[],
                           note='Dhan quote ranking unavailable'),503

    @app.get('/api/v1/market-insights/analyse')
    def analyse():
        symbol=(request.args.get('symbol') or '').strip()
        expiry=request.args.get('expiry')
        if not symbol:return jsonify(status='SEARCH',note='Enter a Dhan mapped stock or index symbol',disclaimer=DISCLAIMER)
        if len(symbol)>64:return jsonify(error='Invalid symbol'),400
        # The page's silent one-minute refresh redraws the analysis without adding track-record entries.
        quiet=dict(record=False) if request.args.get('refresh')=='1' else {}
        try:return jsonify(with_evidence('analyse',service.analyse(symbol,datetime.now(IST),expiry,**quiet)))
        except ValueError as exc:return jsonify(status='UNAVAILABLE',error=str(exc),disclaimer=DISCLAIMER),400
        except Exception:return jsonify(status='UNAVAILABLE',error='Licensed Dhan data/entitlement unavailable; no trade inferred',disclaimer=DISCLAIMER),503

    @app.get('/api/v1/market-insights/analyse/chart')
    def analyse_chart():
        symbol=(request.args.get('symbol') or '').strip()
        tf=request.args.get('tf') or '5m'
        if not 0<len(symbol)<=64:return jsonify(error='Invalid symbol'),400
        from insights.analyse_workflow import FRAMES
        if tf not in FRAMES:return jsonify(error='Choose one of '+', '.join(FRAMES)),400
        # The chart asks again every few seconds, so missing candles are a state of the chart, not a server error.
        try:return jsonify(service.analyse_chart(symbol,tf,datetime.now(IST)))
        except ValueError as exc:return jsonify(status='UNAVAILABLE',symbol=symbol,timeframe=tf,error=str(exc)[:200])
        except Exception:return jsonify(status='UNAVAILABLE',symbol=symbol,timeframe=tf,error='Candles are not available from Dhan right now')

    @app.get('/api/v1/market-insights/analyse/renko')
    def analyse_renko():
        symbol=(request.args.get('symbol') or '').strip()
        if not 0<len(symbol)<=64:return jsonify(error='Invalid symbol'),400
        try:
            box=request.args.get('box') or None
            return jsonify(service.analyse_renko(symbol,datetime.now(IST),request.args.get('expiry') or None,box))
        except ValueError as exc:return jsonify(error=str(exc)),400
        except Exception:return jsonify(error='One-minute candles are not available from Dhan right now'),503

    @app.post('/api/v1/market-insights/dashboard/refresh')
    def refresh_dashboard():
        # Local-only asynchronous historical data refresh. Never submits orders.
        result=service.request_dashboard_refresh()
        return jsonify(result),202 if result['status']=='STARTED' else (429 if result['status']=='RATE_LIMITED' else 409 if result['status']=='BUSY' else 503)

    @app.get('/api/v1/market-insights/readiness')
    def scanner_readiness():
        from insights.diagnostics import report
        return jsonify(report(service))

    @app.get('/api/v1/market-insights/track-record')
    def track_record():
        from insights.alpha.lab_registry import Registry
        from insights.config import ROOT
        root=getattr(service,'root',None)
        observed=Registry(root if isinstance(root,(str,Path)) else ROOT).track_record()
        return jsonify(with_evidence('track-record',dict(forward_models=observed,signals=service.journal.signals(),stats=service.journal.stats(),
         backtests=service.journal.backtests(),note='Open/research trades are not counted as wins. Only observed outcomes count.',disclaimer=DISCLAIMER)))

    @app.get('/api/v1/market-insights/backtests')
    def backtests():return jsonify(backtests=service.journal.backtests(),
          status='UNVALIDATED UNTIL Dhan-funded historical backtests are run',disclaimer=DISCLAIMER)

    @app.get('/api/v1/market-insights/status')
    def status():return jsonify(service.health())

    @app.get('/')
    @app.get('/<path:resource>')
    def ui(resource=''):
        if not (path/'index.html').exists():
            return ('Frontend not built. Run INSTALL_INSIGHTS.bat to install and build React.',503)
        if resource and (path/resource).is_file():return send_from_directory(path,resource)
        return send_from_directory(path,'index.html')
    return app


