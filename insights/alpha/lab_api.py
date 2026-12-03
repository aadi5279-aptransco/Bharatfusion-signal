"""The Model Health research workspace. All mutations are local, explicit and read-only at the broker."""
from datetime import datetime
from pathlib import Path
import sqlite3

from insights.alpha import validation_reports
from insights.alpha.forward_lab import decision
from insights.alpha.lab_registry import Registry, experiment_store
from insights.alpha.model_lab import code_hash, research
from insights.alpha.validation_api import ValidationBusy, ValidationJobs
from insights.alpha.workbench import digest
from insights.config import IST, ROOT


class Lab:
    def __init__(self,root=None,validation=None):
        self.registry=Registry(root)
        self.store=experiment_store(root)
        self.validation=validation or validation_reports.ValidationReports()

    def run(self,items,progress):
        chosen=validation_reports.selection(items)
        members,lineage,proposed,protected=self.validation.members(chosen,progress)
        if not members:
            raise ValueError('Every selected session is reserved. Choose earlier development history.')
        views={key:self.validation.reports.view(key) for key in chosen}
        def inputs():
            return digest(dict(members=lineage,protected=protected,reviews={k:v['reviews'] for k,v in views.items()}))
        data_hash=inputs()
        metrics=research(members,views,progress)
        self.validation._sources(chosen)
        if protected!=validation_reports.reserved_dates(proposed,self.validation.reports,self.validation.datasets):
            raise ValueError('A holdout reservation changed. Rerun the study.')
        if any(self.validation.reports.view(k)['reviews']!=views[k]['reviews'] for k in chosen):
            raise ValueError('A pattern review changed during fitting. Rerun the study.')
        return self.store.save(dict(report_id=digest(list(chosen)),session_date=max(proposed),lineage=lineage,
                                    protected_dates=protected,data_hash=data_hash,**metrics))

    def current(self,study,key):
        r=self.store.read_receipt(study,key)
        if r['code_hash']!=code_hash():
            raise ValueError('This model was made with earlier source code. Run the study again.')
        chosen={m['report_id']:m['stress_id'] for m in r['lineage']}
        self.validation._sources(chosen)
        proposed={d for m in r['lineage'] for d in m['requested_days']}
        if r['protected_dates']!=validation_reports.reserved_dates(proposed,self.validation.reports,self.validation.datasets):
            raise ValueError('Holdout dates changed since fitting.')
        reviews={k:self.validation.reports.view(k)['reviews'] for k in chosen}
        if r['data_hash']!=digest(dict(members=r['lineage'],protected=r['protected_dates'],reviews=reviews)):
            raise ValueError('The pattern-review evidence changed.')
        return r


def register(app,service,local):
    from flask import Blueprint, jsonify, request
    root=getattr(service,'root',None)
    if not isinstance(root,(str,Path)):
        root=ROOT
    # Stores are lazy. Opening Model Health never starts fitting or calls Dhan.
    lab=Lab(root)
    jobs=ValidationJobs(lab.run)
    api=Blueprint('model_lab',__name__,url_prefix='/api/v1/market-insights/research/lab')

    @api.before_request
    def guarded():
        if not local():
            return jsonify(error='Local same-origin requests only.'),403

    @api.after_request
    def no_cache(response):
        response.headers['Cache-Control']='no-store'
        return response

    @api.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)),400

    @api.errorhandler(sqlite3.Error)
    @api.errorhandler(OSError)
    def storage_error(exc):
        return jsonify(error='The local model research store is unavailable.'),503

    @api.route('',methods=['GET','POST'])
    def home():
        if request.method=='GET':
            state=lab.registry.status()
            f=state['latest_freeze']
            if f:
                try:
                    state['forward']=decision(lab.registry,f['receipt'],datetime.now(IST))
                except ValueError as exc:
                    state['fallback_reason']=str(exc)
            return jsonify(saved=lab.store.current_index(include_history=True),active_job=jobs.current(),**state)
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or set(data)!={'reports'}:
            raise ValueError('Select verified report receipts.')
        try:
            return jsonify(jobs.submit(data['reports'])),202
        except ValidationBusy as exc:
            return jsonify(error=str(exc)),409

    @api.get('/jobs/<key>')
    def progress(key):
        state=jobs.get(key)
        return jsonify(state) if state else (jsonify(error='Reopen the saved experiment or start the job again.'),404)

    @api.get('/<study>/<key>')
    def read(study,key):
        return jsonify(export_type='ALPHA_EXPERIMENT',experiment=lab.store.read_receipt(study,key))

    @api.post('/<study>/<key>/<action>')
    def act(study,key,action):
        if not all(validation_reports.is_id(k) for k in (study,key)):
            raise ValueError('Choose a saved model receipt.')
        if request.get_json(silent=True)!={}:
            raise ValueError('This action accepts only the saved receipt.')
        if action=='freeze':
            return jsonify(lab.registry.freeze(lab.current(study,key),datetime.now(IST)))
        if action=='promote':
            lab.current(study,key)
            return jsonify(champion=lab.registry.change(key,datetime.now(IST)))
        if action=='rollback':
            return jsonify(champion=lab.registry.change(key,datetime.now(IST),rollback=True))
        return jsonify(error='Unknown registry action.'),404

    @api.post('/tariff')
    def tariff():
        from insights.alpha.tariff_book import register as save_schedule
        try:
            key=save_schedule(request.get_json(silent=True))
        except (KeyError,TypeError) as exc:
            raise ValueError('Invalid dated fee schedule.') from exc
        return jsonify(receipt_id=key)

    app.register_blueprint(api)
