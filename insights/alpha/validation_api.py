"""Local-only multi-stock validation endpoints and a single background calculation."""
from collections import OrderedDict
import logging
import sqlite3
from threading import Lock, Thread
from uuid import uuid4

from insights.alpha import validation_reports as reports


class ValidationBusy(Exception):
    pass


class ValidationJobs:
    def __init__(self, run, *, select=reports.selection):
        self.run = run
        self.select = select
        self.lock = Lock()
        self.jobs = OrderedDict()
        self.active = None

    def submit(self, items):
        chosen = self.select(items)
        with self.lock:
            if self.active:
                if self.jobs[self.active]['selection'] == chosen:
                    return dict(self.jobs[self.active])
                raise ValidationBusy('A validation is already running. Reopen it or wait for it to finish.')
            key = uuid4().hex
            state = dict(job_id=key,status='RUNNING',stage='Checking saved inputs',selection=chosen)
            self.jobs[key] = state
            self.active = key
            if len(self.jobs)>12:
                self.jobs.popitem(last=False)
            try:
                Thread(target=self._work,args=(key,items),name='MultiStockValidation',daemon=True).start()
            except RuntimeError:
                self.active = None
                del self.jobs[key]
                raise
            return dict(state)

    def get(self, key):
        with self.lock:
            return dict(self.jobs[key]) if key in self.jobs else None

    def current(self):
        with self.lock:
            return dict(self.jobs[self.active]) if self.active else None

    def _work(self,key,items):
        def progress(stage):
            with self.lock:
                self.jobs[key]['stage'] = stage
        try:
            result = self.run(items,progress)
            end = dict(status='READY',stage='Validation saved',study_id=result['report_id'],receipt_id=result['receipt_id'])
        except ValueError as exc:
            end = dict(status='FAILED',stage='Input review needed',error=str(exc))
        except Exception:
            logging.getLogger(__name__).exception('Multi-stock validation failed.')
            end = dict(status='FAILED',stage='Validation failed',error='Could not calculate or save the validation report. Check local storage and retry.')
        with self.lock:
            self.jobs[key].update(end)
            self.active = None


def register(app, service, local):
    from flask import Blueprint, jsonify, request
    from datetime import datetime
    from insights.config import IST

    api = Blueprint('multi_stock_validation',__name__,url_prefix='/api/v1/market-insights/research/validation')
    jobs = ValidationJobs(lambda items,progress:reports.ValidationReports().run(items,progress))

    @api.before_request
    def local_access():
        if not local():
            return jsonify(error='Local same-origin requests only.'),403

    @api.after_request
    def no_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        return response

    @api.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)),400

    @api.errorhandler(sqlite3.Error)
    @api.errorhandler(OSError)
    def storage_error(exc):
        return jsonify(error='The local research database could not be opened.'),503

    @api.route('',methods=['GET','POST'])
    def validation():
        if request.method != 'POST':
            return jsonify(**reports.catalog(),active_job=jobs.current())
        body = request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'reports'}:
            raise ValueError('Select saved stress reports to validate.')
        try:
            return jsonify(jobs.submit(body['reports'])),202
        except ValidationBusy as exc:
            return jsonify(error=str(exc)),409

    @api.get('/jobs/<key>')
    def job(key):
        state = jobs.get(key)
        if state is None:
            return jsonify(error='This job is no longer active. Reopen the saved validation or run it again.'),404
        return jsonify(state)

    @api.get('/<study_id>/<receipt_id>')
    def saved(study_id,receipt_id):
        if not reports.is_id(study_id) or not reports.is_id(receipt_id):
            raise ValueError('Invalid validation receipt.')
        return jsonify(reports.ValidationReports().saved(study_id,receipt_id))

    @api.post('/capture')
    def capture():
        body = request.get_json(silent=True)
        if not isinstance(body,dict) or not reports.is_id(body.get('report_id')):
            raise ValueError('Provide a date-template report and one mapped NSE stock.')
        previous = set(body)=={'report_id','period'} and body['period']=='previous'
        if not previous and set(body)!={'report_id','symbol'}:
            raise ValueError('Select a stock or request the preceding period for the date template.')
        try:
            return jsonify(reports.capture_like(service,body['report_id'],body.get('symbol'),datetime.now(IST),previous=previous))
        except (ValueError,OSError,sqlite3.Error):
            raise
        except Exception:
            return jsonify(error='Dhan history could not be retrieved. Check local Dhan status and retry.'),503

    app.register_blueprint(api)
