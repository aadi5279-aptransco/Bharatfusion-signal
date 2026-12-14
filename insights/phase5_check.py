"""Phase 5 evidence, isolated regressions and sequential read-only broker tests."""
import argparse
from datetime import datetime
import json
import os
import sqlite3
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from insights.config import IST
from insights.phase5_broker import run_broker
from insights.phase5_replay import load_replay
from insights.phase5_suite import PROJECT, run_offline
from insights.phase5_receipts import benchmark,stress
from insights.phase5_secrets import scan_files
from insights.phase5_registry import prospective


# These are acceptance obligations, not inferences from a positive smoke test.
REQUIRED_EVIDENCE={
    '5.1 broker faults and quotas':'Token rejection/expiry, fault recovery and account-wide rate usage on the required environments',
    '5.1 market data quality':'Missing, duplicate and zero-volume candles, holiday gaps, special sessions, time zone, forming candles, split and bonus reconciliation',
    '5.2 pattern accuracy':'Independent exhaustive gold labels, per-pattern positives/negatives/edge fixtures, precision, recall, F1 and confusion matrix',
    '5.2 calendar and integration':'Calendar/expiry shifts, real and degraded tab responses, IST and amount rendering on each tab',
    '5.2 performance and soak':'Scan and inference time, concurrent users, quota and memory over a simulated trading day including EOD jobs',
    '5.3 research pipeline':'Eligible multi-security history, trained-model causality, walk-forward, CPCV, calibration and sealed holdout',
    '5.3 model selection':'Every enabled pattern and challenger versus four baselines net of costs, selection statistics, stress and trial accounting',
    '5.3 historical self-correction':'At least 24 months rolling simulation, frozen comparison, demotion, rejection, audited rollback and circuit-breakers',
    '5.3 paper-forward':'Dated real observations, fills, outcomes and a backtest-gap report per enabled pattern',
    '5.4 release acceptance':'Independent complete evidence across all gates including secret review and live server/console monitoring',
}


def worst(*states):
    return 'FAIL' if 'FAIL' in states else 'PASS' if states and all(s=='PASS' for s in states) else 'BLOCKED'


def obligations(history, checks):
    """Turn measured stages into acceptance results. Anything not measured in this run stays BLOCKED."""
    state=lambda name: history.get(name,{}).get('status','BLOCKED')
    local=lambda name: checks[name]['status'] if checks[name]['status']!='NOT_RUN' else 'BLOCKED'
    live=checks['live']['status']
    out={'5.1 broker faults and quotas':dict(status=worst(state('simulated_day'),local('local_regression'),'PASS' if live=='PASS' else 'BLOCKED'),
             measured='Every fault type, recovery, quota and rate limits in the simulated day',missing=None if live=='PASS' else 'Live and sandbox checks with fresh tokens'),
         '5.1 market data quality':dict(history.get('data_quality',dict(status='BLOCKED'))),
         '5.2 pattern accuracy':dict(status=worst(state('reference'),state('golden'),state('indicators'),local('local_regression'),'BLOCKED'),
             reference=history.get('reference'),golden=history.get('golden'),indicators=history.get('indicators'),
             missing='Independent human labels. Agreement with TA-Lib and second implementations is not a replacement.'),
         '5.2 calendar and integration':dict(status=worst(state('simulated_day'),local('local_regression'),local('local_browser'))),
         '5.2 performance and soak':dict(status=worst(state('simulated_day'),state('speed')),simulated_day=history.get('simulated_day'),speed=history.get('speed')),
         '5.3 research pipeline':dict(history.get('research',dict(status='BLOCKED'))),
         '5.3 model selection':dict(history.get('selection',dict(status='BLOCKED'))),
         '5.3 historical self-correction':dict(history.get('self_correction',dict(status='BLOCKED')))}
    for k,v in out.items():
        v['required']=REQUIRED_EVIDENCE[k]
    return out


def aggregate(report):
    statuses=[r['status'] for r in report['components'].values()]
    if 'FAIL' in statuses:
        return 'FAIL'
    return 'PASS' if statuses and all(s=='PASS' for s in statuses) else 'BLOCKED'


def save_report(path, report):
    path.parent.mkdir(parents=True,exist_ok=True)
    # Replace a single per-run report atomically, including intermediate sandbox results.
    with NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as handle:
        temp=Path(handle.name)
        try:
            json.dump(report,handle,indent=2,allow_nan=False,ensure_ascii=True)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def run(root, *, research=None, gold=None, benchmarks=None, stresses=None, suite=False, ui=False, history=False, soak=False, broker=False, compare_live=False, live_token_source=None):
    broker = broker or compare_live
    now=datetime.now(IST)
    path=root/'phase5_reports'/('phase5-'+now.strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8]+'.json')
    checks={k:dict(status='BLOCKED',required=v) for k,v in REQUIRED_EVIDENCE.items()}
    checks.update({k:dict(status='NOT_RUN') for k in ('local_regression','local_browser','saved_history','historical_benchmarks','historical_stress','secret_scan','sandbox','live')})
    report=dict(version='phase5-validation-v1',checked_at=now.isoformat(),components=checks,overall='BLOCKED',
                optimisation_trials_this_run=0,holdout_evaluated_by_runner=False,paper_sessions_collected_by_runner=0,
                production_promotion=False)
    if broker and live_token_source in ('PROCESS_ENVIRONMENT','INSTALLED_ENV_FILE','UNSET'):
        report['live_token_source'] = live_token_source
    def checkpoint(changes=None):
        if changes:
            checks.update(changes)
        report['overall']=aggregate(report)
        save_report(path,report)
    checkpoint()
    for name,enabled,fn in [('5.3 paper-forward',True,lambda:prospective(root,now)),('local_regression',suite,lambda:run_offline()),('local_browser',ui,lambda:run_offline(ui=True)),
                            ('saved_history',bool(research or gold),lambda:load_replay(research,gold)),
                            ('historical_benchmarks',bool(benchmarks),lambda:benchmark(benchmarks,checks['saved_history'].get('report_id'))),
                            ('historical_stress',bool(stresses),lambda:stress(stresses,checks['saved_history'].get('report_id'),checks['historical_benchmarks'].get('receipt_id')))]:
        if enabled:
            print('Running '+name,flush=True)
            try:checks[name]=fn()
            except (ValueError,OSError,KeyError,TypeError,IndexError,sqlite3.Error) as exc:
                checks[name]=dict(status='FAIL',reason='Invalid input or validation could not run',error_type=type(exc).__name__)
            checkpoint()
    measured={}
    if history or soak:
        from insights import phase5_history
        print('Measuring saved Dhan history. The first run can take an hour.',flush=True)
        say=lambda text: print(' ',text,flush=True)
        try:
            measured=phase5_history.run(root,progress=say,with_soak=soak,with_history=history)
        except Exception as exc:  # The report must say which stage stopped, whatever the cause.
            measured={'history':dict(status='FAIL',reason='A historical stage stopped',error_type=type(exc).__name__,error=str(exc)[:300])}
        if 'research' in measured:
            count=measured['research']['experiments']
            report.update(experiments=count,holdout_evaluated_by_runner=True)
    def settle():
        if measured:
            stopped=measured.get('history',{}).get('status')=='FAIL'
            checkpoint({**obligations(measured,checks),**({'saved_history_run':measured['history']} if stopped else {})})
            rest=[v['status'] for k,v in checks.items() if k in REQUIRED_EVIDENCE and k!='5.4 release acceptance']
            checkpoint({'5.4 release acceptance':dict(status=worst(*rest,checks['secret_scan']['status']),required=REQUIRED_EVIDENCE['5.4 release acceptance'],
                        open_items=[k for k,v in checks.items() if k in REQUIRED_EVIDENCE and k!='5.4 release acceptance' and v['status']!='PASS'])})
    checkpoint({'secret_scan':scan_files(PROJECT,[path])})
    settle()
    if broker and report['overall']!='FAIL':
        print('Checking sandbox before live read-only. Report in progress:',path,flush=True)
        run_broker(root,checkpoint,compare_live=compare_live)
    elif broker:
        checkpoint({'sandbox':dict(status='NOT_RUN',reason='An offline check failed'),
                    'live':dict(status='NOT_RUN',reason='An offline check failed')})
    checkpoint({'secret_scan':scan_files(PROJECT,[path])})
    settle()
    return path,report


def load_check_settings(path):
    """Identify the effective configuration source while preserving dotenv precedence."""
    from dotenv import load_dotenv
    inherited = 'DHAN_ACCESS_TOKEN' in os.environ
    load_dotenv(path,override=False)
    if inherited:
        return 'PROCESS_ENVIRONMENT'
    return 'INSTALLED_ENV_FILE' if 'DHAN_ACCESS_TOKEN' in os.environ else 'UNSET'


def main():
    live_token_source = load_check_settings(Path(__file__).resolve().parents[1]/'.env')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--research',type=Path,help='An exported Phase 3 research-preparation JSON')
    cli.add_argument('--gold',type=Path,help='Independent exhaustive labels at selected closes in the research export')
    cli.add_argument('--benchmarks',type=Path,help='Optional matched benchmark export')
    cli.add_argument('--stresses',type=Path,help='Optional matched stress export, requires benchmark export')
    cli.add_argument('--suite',action='store_true',help='Run three local regression suites in isolated child processes')
    cli.add_argument('--ui',action='store_true',help='Run four installed Playwright browser scenarios against local fixtures')
    cli.add_argument('--history',action='store_true',help='Data quality, pattern references, walk-forward, CPCV, sealed year, stress and self-correction on the Dhan history saved on this PC')
    cli.add_argument('--soak',action='store_true',help='Replay one saved trading day through the whole application, then a morning of provider failures')
    cli.add_argument('--broker',action='store_true',help='Probe sandbox first. Test live read-only after a working sandbox chart or verified sandbox identity with an explicit chart capability restriction.')
    cli.add_argument('--compare-live',action='store_true',
                     help='Check the same seven-day chart on sandbox and live read-only. A verified sandbox identity with older completed bars qualifies for this diagnostic.')
    args=cli.parse_args()
    root=Path(os.environ.get('BHARATSIGNAL_INSIGHTS_HOME',Path.home()/'.bharatsignal-insights'))
    if args.broker or args.compare_live:
        print('Live token source:', live_token_source, flush=True)
    path,report=run(root,live_token_source=live_token_source,**vars(args))
    for key,item in report['components'].items():
        print(item['status'].ljust(8),key)
        if (args.broker or args.compare_live) and key in ('sandbox','live'):
            sample = item.get('history' if key == 'sandbox' else 'history_comparison', {})
            window = sample.get('window', {})
            if window:
                print('  5-minute NIFTY history:', sample['status'], '| requested (IST)', window['from_ist'], 'to', window['to_ist'])
                if window.get('completed_rows'):
                    print('  completed (IST):', window['first_completed_ist'], 'to', window['last_completed_ist'],
                          '| in requested week:', window['in_window_rows'], 'of', window['completed_rows'])
            for field in ('stage','reason','profile_request_attempts','token_expiry_ist','code','http_status','next_action'):
                if field in item:
                    print('  '+field+':', item[field])
            if 'requests_by_path' in item:
                print('  requests:', json.dumps(item['requests_by_path'],sort_keys=True))
    if 'experiments' in report:
        n=report['experiments']
        print('Experiments so far:',n['total'],'| model trials',n['model_trials'],'| pattern tests',n['pattern_tests'],'| sealed-year openings',n['holdout_openings'])
    print('Overall',report['overall'])
    print('Report',path)
    return {'PASS':0,'FAIL':1,'BLOCKED':2}[report['overall']]


if __name__=='__main__':
    raise SystemExit(main())
