"""Content-addressed validation reports combining locally verified equity research periods."""
from dataclasses import replace
from datetime import time, timedelta, datetime

from insights.alpha.calendar import published_holiday

from insights.alpha.datasets import DatasetStore, capture, same_equity
from insights.alpha.multi_validation import LEGACY_VERSION, Member, VERSION, analyse
from insights.alpha.readiness import timestamp
from insights.alpha.replay_stress import VERSION as STRESS_VERSION
from insights.alpha.report_benchmarks import benchmark_store, collect, inputs_changed, load_window
from insights.alpha.report_stress import current_comparison, matches_account, stress_store
from insights.alpha.benchmark_strategies import account
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.session_replay import replay_store
from insights.alpha.workbench import WorkbenchStore, digest
from insights.config import ROOT


def validation_store():
    return EvidenceStore(ROOT/'research'/'multi_stock_validation.sqlite')


def is_id(value):
    return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)


def selection(items):
    if not isinstance(items,list) or not items:
        raise ValueError('Select at least one saved stress report.')
    chosen = {}
    for item in items:
        if not isinstance(item,dict) or set(item)!={'report_id','stress_id'} or not all(is_id(v) for v in item.values()):
            raise ValueError('Each selection needs a saved report ID and its current stress receipt.')
        if item['report_id'] in chosen:
            raise ValueError('Each report can be selected once.')
        chosen[item['report_id']] = item['stress_id']
    return dict(sorted(chosen.items()))


def catalog(*,reports=None,stresses=None,output=None):
    choices = (reports or WorkbenchStore()).equity_index()
    lookup = {r['report_id']:r for r in (stresses or stress_store()).current_index()}
    for row in choices:
        head = lookup.get(row['report_id'],{})
        row.update(stress_id=head.get('receipt_id'),last_research_date=head.get('session_date'))
    return dict(reports=choices, saved=(output or validation_store()).current_index(include_history=True))


def previous_window(manifest):
    """Use a fixed 14-calendar-day window ending before the template starts."""
    start = timestamp(manifest['as_of'])-timedelta(days=manifest['requested_days'])
    end = datetime.combine(start.date(),time(15,40),tzinfo=start.tzinfo)
    while end >= start or end.weekday()>=5 or published_holiday(manifest['instrument'],end.date()):
        end -= timedelta(days=1)
    return end, end.replace(hour=0,minute=0).isoformat()


def capture_like(service, report_id, symbol, now, *,reports=None,datasets=None,previous=False):
    reports = reports or WorkbenchStore()
    datasets = datasets or DatasetStore()
    report = reports.read(report_id)
    manifest = datasets.read(report['dataset_id'])['manifest']
    if (manifest['timeframe']!='5m' or report['instrument']!=manifest['instrument']
            or (manifest['instrument'].get('segment'),manifest['instrument'].get('instrument'))!=('NSE_EQ','EQUITY')):
        raise ValueError('Choose an existing five-minute NSE cash equity report as the date template.')
    cutoff = timestamp(manifest['as_of'])
    if cutoff > now:
        raise ValueError('The historical window ends in the future.')
    instrument = manifest['instrument']
    days,holdout = manifest['requested_days'],report['holdout_start']
    existing = reports.equity_index()
    if previous:
        if not instrument.get('id'):
            raise ValueError('The date template needs a saved NSE cash security ID.')
        cutoff,holdout = previous_window(manifest)
        days = 14
        symbol = instrument.get('ticker') or instrument['symbol']
        # Retrying the same template can reuse its completed earlier report offline.
        ends = datasets.capture_ends(instrument)
        for item in existing:
            key = item['dataset_id']
            if item['holdout_start']==holdout and ends.get(key)==cutoff.isoformat():
                stored = datasets.read(key)['manifest']
                if (stored['requested_days']==days and stored['timeframe']=='5m'
                        and same_equity(instrument,stored['instrument'])):
                    return dict(dataset_id=key,symbol=item['symbol'],holdout_start=holdout,
                                existing_report_id=item['report_id'],valid_rows=stored['valid_rows'])
    snapshot = capture(service,symbol,days,cutoff,datasets,equity_only=True,expected=instrument if previous else None)
    if snapshot.get('status')=='BUSY':
        return snapshot
    existing_id = next((r['report_id'] for r in existing if r['dataset_id']==snapshot['dataset_id']
                        and r['holdout_start']==holdout),None)
    return dict(dataset_id=snapshot['dataset_id'],symbol=snapshot['instrument']['symbol'],holdout_start=holdout,
                existing_report_id=existing_id,valid_rows=snapshot['valid_rows'])


def reserved_dates(proposed, reports, datasets, *, registry=None):
    # All saved NSE cash reservations apply to every security in a shared calendar fold.
    reserved = {(r['dataset_id'],r['holdout_start']) for r in reports.equity_index()}
    reserved.update(reports.holdout_reservations().items())
    ends = datasets.equity_capture_ends()
    protected = {}
    for dataset, cutoff in sorted(reserved):
        if dataset not in ends:
            raise ValueError('A reserved equity snapshot is missing. Restore its saved data to verify holdout dates.')
        start = timestamp(cutoff).date().isoformat()
        end = timestamp(ends[dataset]).date().isoformat()
        for day in proposed:
            if start <= day <= end:
                protected.setdefault(day,[]).append(dict(dataset_id=dataset,first=start,last=end))
    from insights.alpha.lab_registry import Registry
    for entry in (registry or Registry()).records(('FROZEN',)):
        f=entry['body']
        for day in proposed:
            if f['holdout_start']<=day<f['paper_end']:
                protected.setdefault(day,[]).append(dict(model=f['receipt'],first=f['holdout_start'],until=f['paper_end']))
    return dict(sorted(protected.items()))


class ValidationReports:
    def __init__(self, *,reports=None,datasets=None,sessions=None,replays=None,comparisons=None,stresses=None,output=None):
        self.reports = reports or WorkbenchStore()
        self.datasets = datasets or DatasetStore()
        self.sessions = sessions or EvidenceStore()
        self.replays = replays or replay_store()
        self.comparisons = comparisons or benchmark_store()
        self.stresses = stresses or stress_store()
        self.output = output or validation_store()

    def _sources(self, chosen):
        result = []
        for report_id, stress_id in chosen.items():
            stress = current_comparison(report_id,self.stresses)
            benchmark = current_comparison(report_id,self.comparisons)
            if not stress or stress['receipt_id']!=stress_id or not benchmark or stress['benchmark_id']!=benchmark['receipt_id']:
                raise ValueError('Saved inputs changed for '+report_id[:8]+'. Refresh its benchmark and stress test.')
            report = self.reports.read(report_id)
            if (stress['version']!=STRESS_VERSION or stress['status']!='STRESS_TEST_SAVED'
                    or any(stress.get(flag) is not False or benchmark.get(flag) is not False for flag in
                           ('training_allowed','promotion_allowed','holdout_evaluated'))
                    or stress['dataset_id']!=report['dataset_id'] or stress['holdout_start']!=report['holdout_start']
                    or stress['days']!=benchmark['days'] or stress['input_receipts']!=benchmark['input_receipts'].get(report_id)
                    or inputs_changed(benchmark,report['instrument'],self.reports,self.datasets,self.sessions,self.replays)):
                raise ValueError(stress['ticker']+' needs a fresh benchmark and stress test.')
            result.append(stress)
        return result

    def members(self, chosen, progress):
        sources = self._sources(chosen)
        proposed = sorted({d for s in sources for d in s['days']})
        protected = reserved_dates(proposed,self.reports,self.datasets)
        members, lineage = [], []
        for record in sources:
            report_id = record['report_id']
            progress('Reading verified replays for '+record['ticker'])
            window = load_window(report_id,self.reports,self.datasets)
            if record['days'] != window.days:
                raise ValueError('The benchmark and its research dates disagree.')
            allowed = [d for d in window.days if d not in protected]
            lineage.append(dict(report_id=report_id,stress_id=record['receipt_id'],benchmark_id=record['benchmark_id'],
                                dataset_id=record['dataset_id'],isin=record['isin'],ticker=record['ticker'],
                                holdout_start=record['holdout_start'],requested_days=window.days,used_days=allowed))
            if not allowed:
                continue
            needed,issues = [],[]
            periods,receipts,identity = collect(replace(window,days=allowed),self.sessions,self.replays,needed,issues)
            if (needed or issues or identity!=(record['ticker'],record['isin']) or
                    receipts!={d:record['input_receipts'][d] for d in allowed}):
                raise ValueError(record['ticker']+' has missing or changed session evidence.')
            recorded = {s['date']:s for s in record['sessions']}
            if any(not matches_account(account(s.replay['outcomes']),recorded[s.day]) for s in periods):
                raise ValueError(record['ticker']+' has a session result that differs from its stress test.')
            members.append(Member(record,periods))
        return members,lineage,proposed,protected

    def run(self, items, progress=lambda stage:None):
        chosen=selection(items)
        members,lineage,proposed,protected=self.members(chosen,progress)
        figures = analyse(members,progress)
        # Another app process can refresh a source or reserve dates while the worker runs.
        self._sources(chosen)
        if protected != reserved_dates(proposed,self.reports,self.datasets):
            raise ValueError('Holdout dates changed during validation. Run it again with the current inputs.')
        return self.output.save(dict(version=VERSION,report_id=digest(list(chosen)),session_date=proposed[-1],
                                     members=lineage,protected_dates=protected,training_allowed=False,
                                     holdout_evaluated=False,promotion_allowed=False,**figures))

    def saved(self, study_id, receipt):
        result = self.output.read_receipt(study_id,receipt)
        changed = result['version'] not in (LEGACY_VERSION,VERSION)
        reason = ''
        try:
            chosen = {m['report_id']:m['stress_id'] for m in result['members']}
            self._sources(chosen)
            proposed = {d for m in result['members'] for d in m['requested_days']}
            if result['protected_dates'] != reserved_dates(proposed,self.reports,self.datasets):
                raise ValueError('Holdout reservations changed.')
        except ValueError as exc:
            changed,reason = True,str(exc)
        return dict(export_type='MULTI_STOCK_VALIDATION',validation=result,inputs_changed=changed,reason=reason)
