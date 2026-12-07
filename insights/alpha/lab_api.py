"""The Model Health research workspace. All mutations are local, explicit and read-only at the broker."""
from datetime import datetime
from pathlib import Path
import sqlite3

from insights.alpha import validation_reports
from insights.alpha.context_feed import ContextStore
from insights.alpha.forward_lab import public_decision
from insights.alpha.lab_registry import Registry, experiment_store
from insights.alpha.model_lab import code_hash, research
from insights.alpha.validation_api import ValidationBusy, ValidationJobs
from insights.alpha.workbench import digest
from insights.config import IST, ROOT


class Lab:
    def __init__(self,root=None,validation=None):
        self.context=ContextStore(root)
        self.registry=Registry(root)
        self.store=experiment_store(root)
        self.validation=validation or validation_reports.ValidationReports()

    def run(self,items,progress):
        chosen=validation_reports.selection(items)
        members,lineage,proposed,protected=self.validation.members(chosen,progress)
        if not members:
            raise ValueError('Every selected session is reserved. Choose earlier development history.')
        views={key:self.validation.reports.view(key) for key in chosen}
        from insights.alpha.readiness import timestamp
        end=timestamp(max(s.day for m in members for s in m.periods)+'T23:59:59+05:30')
        ids={m.stress['isin'] for m in members}
        tape=self.context.load(ids,end)
        def inputs():
            return digest(dict(members=lineage,protected=protected,context=tape.receipt,reviews={k:v['reviews'] for k,v in views.items()}))
        data_hash=inputs()
        metrics=research(members,views,progress,tape=tape)
        self.validation._sources(chosen)
        if protected!=validation_reports.reserved_dates(proposed,self.validation.reports,self.validation.datasets):
            raise ValueError('A holdout reservation changed. Rerun the study.')
        if self.context.load(ids,end).receipt!=tape.receipt:
            raise ValueError('Context evidence changed during evaluation. Rerun the study.')
        if any(self.validation.reports.view(k)['reviews']!=views[k]['reviews'] for k in chosen):
            raise ValueError('A pattern review changed during fitting. Rerun the study.')
        return self.store.save(dict(report_id=digest(list(chosen)),session_date=max(proposed),lineage=lineage,
                                    protected_dates=protected,data_hash=data_hash,context_hash=tape.receipt,**metrics))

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
        from insights.alpha.readiness import timestamp
        context=self.context.load(r['securities'],timestamp(max(r['research_dates'])+'T23:59:59+05:30'))
        if r['data_hash']!=digest(dict(members=r['lineage'],protected=r['protected_dates'],context=context.receipt,reviews=reviews)):
            raise ValueError('The pattern-review evidence changed.')
        return r


def register(app,service,local):
    from flask import Blueprint, jsonify, request
    root=getattr(service,'root',None)
    if not isinstance(root,(str,Path)):
        root=ROOT
    # Stores are lazy. Opening Model Health never starts fitting or calls Dhan.
    from insights.alpha.corpus import Corpus
    corpus=Corpus(service,root)
    from insights.alpha.research_program import Program
    program=Program(service,root)
    lab=Lab(root)
    jobs=ValidationJobs(lab.run)
    from insights.alpha.book_sources import PortfolioLab, choose, mapping_status, register_calendar, register_mapping
    portfolio=PortfolioLab(lab,corpus,root)
    portfolio_jobs=ValidationJobs(portfolio.run,select=choose)
    from insights.alpha.contract_replay import study as contract_study
    contract_jobs=ValidationJobs(lambda key,progress:contract_study(root,key,progress),select=lambda key:key)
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
                    state['forward']=public_decision(lab.registry,f,datetime.now(IST))
                except ValueError as exc:
                    state['fallback_reason']=str(exc)
            from insights.service import _holiday_set
            year=datetime.now(IST).year
            enabled=program.enabled()
            return jsonify(saved=lab.store.current_index(include_history=True),history=corpus.status(),
                program=enabled,mappings=mapping_status(lab.registry,enabled,f,datetime.now(IST)),
                calendar_available=year in lab.registry.calendars(year,_holiday_set()),
                recent_research=lab.registry.records(('INGEST','RETRAIN','DELAYED'),limit=5),active_job=jobs.current(),
                portfolio_job=portfolio_jobs.current(),**state)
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

    @api.post('/portfolio')
    def portfolio_experiment():
        try:
            return jsonify(portfolio_jobs.submit(request.get_json(silent=True))),202
        except ValidationBusy as exc:
            return jsonify(error=str(exc)),409

    @api.get('/portfolio/jobs/<key>')
    def portfolio_progress(key):
        state=portfolio_jobs.get(key)
        return jsonify(state) if state else (jsonify(error='Reopen your saved portfolio experiment.'),404)

    @api.post('/portfolio/<key>/mapping')
    def portfolio_mapping(key):
        try:
            return jsonify(register_mapping(lab.registry,key,request.get_json(silent=True),datetime.now(IST),clock=lambda:datetime.now(IST)))
        except (KeyError,TypeError,AttributeError) as exc:
            raise ValueError('Check the contract, dated rules and source fields in the mapping file.') from exc

    @api.post('/portfolio/calendar')
    def portfolio_calendar():
        try:
            return jsonify(register_calendar(lab.registry,request.get_json(silent=True),datetime.now(IST)))
        except (KeyError,TypeError,AttributeError) as exc:
            raise ValueError('Check the dated calendar fields and source.') from exc

    @api.get('/<study>/<key>')
    def read(study,key):
        return jsonify(export_type='ALPHA_EXPERIMENT',experiment=lab.store.read_receipt(study,key))

    @api.post('/<study>/<key>/<action>')
    def act(study,key,action):
        if not all(validation_reports.is_id(k) for k in (study,key)):
            raise ValueError('Choose a saved model receipt.')
        if request.get_json(silent=True)!={}:
            raise ValueError('This action accepts only the saved receipt.')
        def current():
            record=lab.store.read_receipt(study,key)
            return portfolio.current(record) if record.get('book_version') else lab.current(study,key)
        if action in ('enrol','pause'):
            r=current() if action=='enrol' else lab.store.read_receipt(study,key)
            return jsonify(program.switch(r,datetime.now(IST),action=='enrol'))
        if action=='freeze':
            return jsonify(lab.registry.freeze(current(),datetime.now(IST)))
        if action=='promote':
            current()
            return jsonify(champion=lab.registry.change(key,datetime.now(IST)))
        if action=='rollback':
            return jsonify(champion=lab.registry.change(key,datetime.now(IST),rollback=True))
        return jsonify(error='Unknown registry action.'),404

    @api.route('/history',methods=['POST'])
    def collect_history():
        try:
            return jsonify(corpus.submit(request.get_json(silent=True),datetime.now(IST))),202
        except (TypeError,AttributeError,KeyError) as exc:
            raise ValueError('Invalid history plan.') from exc

    @api.get('/history/<key>/manifest')
    def history_manifest(key):
        return jsonify(corpus.manifest(key))

    @api.get('/history/<key>/<receipt>/candles')
    def history_candles(key,receipt):
        return jsonify(corpus.read(key,receipt))

    @api.get('/history/<key>/aggregate/<security_id>/<period>')
    def history_aggregate(key,security_id,period):
        return jsonify(bars=corpus.aggregate(key,security_id,period))

    @api.route('/history/<key>/contracts',methods=['GET','POST'])
    def contract_replay(key):
        from insights.alpha import contract_replay
        if request.method=='GET':
            return jsonify(saved=contract_replay.store(root,key).current_index())
        try:
            return jsonify(contract_replay.save(corpus,key,request.get_json(silent=True),root,datetime.now(IST)))
        except (KeyError,TypeError) as exc:
            raise ValueError('Invalid fixed-contract replay input.') from exc

    @api.get('/history/<key>/contracts/<contract>/<receipt>')
    def issued_contract(key,contract,receipt):
        from insights.alpha.contract_replay import store
        return jsonify(store(root,key).read_receipt(contract,receipt))

    @api.route('/history/<key>/contract-study',methods=['GET','POST'])
    def fixed_contract_experiment(key):
        if not validation_reports.is_id(key):
            raise ValueError('Choose a saved historical plan.')
        from insights.alpha.session_evidence import EvidenceStore
        if request.method=='GET':
            prior=EvidenceStore(Path(root)/'research'/'contract_experiments.sqlite').latest(key)
            running=contract_jobs.current()
            return jsonify(experiment=prior[-1] if prior else None,job=running if running and running['selection']==key else None)
        if request.get_json(silent=True)!={}:
            raise ValueError('Choose a saved plan to compare its current contract replays.')
        try:
            return jsonify(contract_jobs.submit(key)),202
        except ValidationBusy as exc:
            return jsonify(error=str(exc)),409

    @api.get('/contract-jobs/<job>')
    def contract_progress(job):
        state=contract_jobs.get(job)
        return jsonify(state) if state else (jsonify(error='Reopen the saved contract experiment.'),404)

    @api.get('/history/<key>/contract-study/<receipt>')
    def fixed_contract_result(key,receipt):
        from insights.alpha.session_evidence import EvidenceStore
        return jsonify(experiment=EvidenceStore(Path(root)/'research'/'contract_experiments.sqlite').read_receipt(key,receipt))

    @api.post('/context')
    def context_upload():
        try:
            return jsonify(receipt_id=lab.context.save(request.get_json(silent=True)))
        except (KeyError,TypeError,AttributeError) as exc:
            raise ValueError('Invalid dated market context.') from exc

    @api.post('/tariff')
    def tariff():
        from insights.alpha.tariff_book import register as save_schedule
        try:
            key=save_schedule(request.get_json(silent=True))
        except (KeyError,TypeError) as exc:
            raise ValueError('Invalid dated fee schedule.') from exc
        return jsonify(receipt_id=key)

    app.register_blueprint(api)
