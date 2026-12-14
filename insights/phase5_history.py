"""Phase 5 evidence from the real Dhan history saved on this PC. No network, no orders.

Each stage returns PASS, FAIL or BLOCKED with the numbers behind it. A stage that
shows the strategies do not pay is a completed stage with an unmet gate, never a
reason to change a threshold.
"""
from collections import Counter
from datetime import datetime
import gc
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

from insights import pattern_policy, phase5_corpus, phase5_daily_lab as lab, phase5_quality, phase5_reference, phase5_swing as ps
from insights.config import IST, ROOT

GOLDEN=Path(__file__).resolve().parent/'tests'/'golden_patterns.json'
SOAK_DAY='2026-11-26'        # 121 stocks and 16 indices have complete five-minute candles.
DAY_BEFORE='2026-11-25'
LIMITS=dict(api_p95_seconds=2.,memory_growth_mb=80.,daily_requests=100_000,cycle_seconds=300.,scan_milliseconds=25.,inference_milliseconds=50.)


def save(root, name, body):
    path=Path(root or ROOT)/'phase5_reports'/(name+'.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(body,indent=1,default=str),'utf-8')
    temporary.replace(path)
    return str(path)


def indicators(panel):
    """Every indicator against TA-Lib on every stock, including warm-up values."""
    from insights.phase5_replay import reference_parity
    worst,bad={},[]
    for s in panel.values():
        frame=pd.DataFrame(dict(open=s.open,high=s.high,low=s.low,close=s.close,volume=s.volume),index=pd.DatetimeIndex([b.time for b in s.bars]))
        r=reference_parity(frame)
        if r['status']=='BLOCKED':
            return r
        for k,v in r['indicators'].items():
            worst[k]=max(worst.get(k,0.),v['max_absolute_error'])
            if not v['equal']:
                bad.append([s.symbol,k])
    return dict(status='FAIL' if bad or not panel else 'PASS',stocks=len(panel),largest_absolute_error=worst,differences=bad[:20])


def golden(panel, found):
    """Detections on named dates must not move when code changes."""
    saved=json.loads(GOLDEN.read_text('utf-8')) if GOLDEN.is_file() else None
    current=phase5_reference.golden(panel,found)
    if saved is None:
        return dict(status='BLOCKED',reason='No saved golden detections',detections=len(current['detections']))
    old,new=({tuple(d) for d in x['detections']} for x in (saved,current))
    return dict(status='PASS' if old==new and old else 'FAIL',detections=len(new),appeared=sorted(new-old)[:10],disappeared=sorted(old-new)[:10])


def speed(panel, data):
    """Local computing time only; download time is measured in the simulated day."""
    from insights.alpha import challengers
    from insights.pattern_engine import evidence
    stocks=list(panel.values())
    times=[]
    start=perf_counter()
    for s in stocks:
        bars=s.bars[-ps.LOOKBACK:]
        frame=pd.DataFrame([(b.open,b.high,b.low,b.close,b.volume) for b in bars],columns=['open','high','low','close','volume'],
                           index=pd.DatetimeIndex([b.time for b in bars]))
        for timeframe in ('daily','weekly','monthly'):
            t=perf_counter()
            evidence(frame,timeframe,bars[-1].closed_at,set(),tick_size=s.tick)
            times.append(perf_counter()-t)
    total=perf_counter()-start
    rows,_=lab.usable(data['rows'])
    rows=[r for r in rows if r.outcome['end'][:10]<'2024-01-01']
    models=lab.fit(rows,data['examples'],[d for d in data['days'] if d<'2023-12-01'],['2024-01-01'])
    latency=[]
    for _ in range(20):
        t=perf_counter()
        for model in models.values():
            challengers.score(model,rows[:1])
        latency.append(1000*(perf_counter()-t)/len(models))
    scan=1000*float(np.median(times))
    infer=float(np.percentile(latency,95))
    return dict(status='PASS' if scan<=LIMITS['scan_milliseconds'] and infer<=LIMITS['inference_milliseconds'] else 'FAIL',
                stocks=len(stocks),charts=len(times),full_scan_seconds=round(total,2),median_scan_milliseconds=round(scan,2),
                inference_p95_milliseconds_per_model=round(infer,2),models=len(models),limits={k:LIMITS[k] for k in ('scan_milliseconds','inference_milliseconds')})


def research(series, *, progress=print, root=None):
    """Development, stress, gates, then the single sealed evaluation, then the pattern decision."""
    report,data=lab.develop(series,progress=progress,root=root)
    progress('Stress tests')
    report['stress']=lab.stress(data,['rules','logistic_filter',*lab.STRATEGIES])
    report['pattern_stress']=lab.pattern_stress(data)
    report['gates']=lab.gates(report)
    lab.record_development(report,root)
    earlier=lab.saved_holdout(root)
    if earlier:
        was=earlier['identity']
        changed=[text for text,same in (('research code',was['code_hash']==report['code_hash']),('saved price data',was['data_hash']==report['data_hash']),
                                        ('dates',(was['start'],was['end'])==(lab.HOLDOUT_START,lab.HOLDOUT_END))) if not same]
        if changed:
            raise ValueError('The sealed year was already used once and the '+' and '.join(changed)+' changed since. Nothing was opened. '
                             'Restore the earlier state, or seal a new period that no study has seen.')
    progress('Reading the recorded sealed-year result' if earlier else 'Opening the sealed year')
    held=lab.holdout(series,report,data,progress=progress,root=root)
    rows=[dict(r,timeframe='daily') for r in lab.approve_patterns(report['patterns'],report['pattern_stress'],held)]
    rows+=measured_only(report['weekly_patterns'],held['weekly_patterns'],'weekly')
    for timeframe,table in held['intraday_patterns'].items():
        rows+=measured_only([],table.get('patterns',[]),timeframe)
    report['pattern_decisions']=rows
    report['experiments']=lab.experiment_count(root)
    return report,held,data


def measured_only(development, held, timeframe):
    """Timeframes without enough history to approve anything. They are listed, never enabled."""
    later={(r['pattern'],r['direction']):r for r in held}
    earlier={(r['pattern'],r['direction']):r for r in development}
    rows=[]
    for key in sorted(set(later)|set(earlier)):
        a,b=earlier.get(key,{}),later.get(key,{})
        shown=a if a.get('trades') else b
        if not shown.get('trades'):
            continue
        reasons=['Loses money after costs'] if shown['expectancy_r']<=0 else []
        reasons.append('Too little history to approve')
        rows.append(dict(pattern=key[0],direction=key[1],timeframe=timeframe,trades=shown['trades'],win_rate=shown['win_rate'],
                         expectancy_r=shown['expectancy_r'],profit_factor=shown['profit_factor'],holdout_trades=b.get('trades',0),
                         holdout_expectancy_r=b.get('expectancy_r'),historical_pass=False,enabled=False,reasons=reasons))
    return rows


def publish(report, held):
    """Update the decision file the application reads."""
    facts=dict(tested_from=report['first'],tested_to=report['last'],holdout_from=held['first'],holdout_to=held['last'],stocks=report['stocks'],
               costs='Delivery charges at 2026 rates plus slippage; entry at the next open, stop 1 ATR, target 1.5 ATR, ten candles at most')
    return pattern_policy.write(report['pattern_decisions'],ps.rules_hash(),facts)


def soak(*, progress=print):
    """A normal trading day, then a first day after installation in which every kind of provider failure happens."""
    from insights.phase5_soak import simulate
    clean=simulate(SOAK_DAY,previous=DAY_BEFORE,progress=progress,at_times={t:browse for t in ('10:35','15:22','15:50')})
    gc.collect()
    hurt=simulate(SOAK_DAY,begin='08:00',end='12:40',visitors=4,progress=progress,faults=(
        ('10:20','10:26','timeout'),('10:40','10:46','rate_limited'),('11:00','11:06','server_error'),
        ('11:20','11:26','expired_token'),('11:40','11:46','empty'),('12:00','12:06','partial')))
    return judge(clean,hurt)


def visit_problem(status, path):
    """What a failed response means during the simulated day: None, 'source' or 'app'.

    The AI Dash board reads NSE and Yahoo pages directly. The simulated day has no
    internet, so its 503 is the correct answer there; anywhere else it is a defect.
    """
    if status<400:
        return None
    return 'source' if status==503 and path.startswith('/api/v1/market-insights/ai-dashboard/') else 'app'


def browse(base):
    """Open every tab in a real browser while the simulated market is running."""
    import sys
    tests=str(Path(__file__).resolve().parents[1]/'tests')
    sys.path.insert(0,tests)
    try:
        from browser_phase5_states import visit_every_tab
        from browser_runtime import executable
        from playwright.sync_api import sync_playwright
    except ImportError:
        return dict(status='BLOCKED',reason='Playwright is not installed')
    finally:
        sys.path.remove(tests)
    errors,offline=[],set()
    def answered(response):
        path=response.url.replace(base,'').split('?')[0]
        kind=visit_problem(response.status,path)
        if kind=='app':
            errors.append(f'HTTP {response.status} {path}')
        elif kind=='source':
            offline.add(path)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=executable(),args=['--no-sandbox'])
        page=browser.new_page()
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('console',lambda m:errors.append(m.text) if m.type=='error' and 'Failed to load resource' not in m.text else None)
        page.on('response',answered)
        page.goto(base)
        text=visit_every_tab(page)
        browser.close()
    return dict(status='FAIL' if errors or text else 'PASS',errors=errors[:20],text=text,internet_sources_unavailable=sorted(offline))


def judge(clean, hurt):
    settled=[m['mb'] for m in clean['memory'] if '11:00'<=m['at']<='15:30']
    growth=round(max(settled)-settled[0],1) if len(settled)>1 else None
    after=[p for p in hurt['problems'] if p['at']>='12:16']
    checks={'no errors on a normal day':not clean['problems'],
            'no job ran twice in one slot':not clean['repeated_jobs'] and not hurt['repeated_jobs'],
            'every scheduled job ran':all(clean['jobs'][k] for k in ('scan_premarket','dashboard','refresh_liquidity','scan_intraday','scan_fo','scan_index_options','scan_btst','scan_btst_closing','scan_longterm')),
            'after-close archive saved':clean['after_close_archives']==1,
            'memory stays level':growth is not None and growth<=LIMITS['memory_growth_mb'],
            'pages answer within two seconds':not clean['api']['failures'] and clean['api']['p95_seconds']<=LIMITS['api_p95_seconds'],
            'every market-hours cycle ends before the next five-minute candle':clean['longest_cycle_seconds']<=LIMITS['cycle_seconds'],
            'requests far below the daily limit':clean['quota'].get('data',0)+clean['quota'].get('chain',0)<=LIMITS['daily_requests']/4,
            'rate limits never exceeded':all(v['largest']<=v['allowed'] for r in (clean,hurt) for v in r['granted_per_window'].values()),
            'forming candles removed':clean['forming_candles_removed']>0,
            'pages stay up during provider failures':not hurt['api']['failures'] and len(hurt['injected_faults'])==6,
            'every tab opens cleanly in a browser on real candles':len(clean['visits'])==3 and all(v['status']=='PASS' for v in clean['visits'].values()),
            'recovers after provider failures':not after and not any(p['source']=='scheduler' for p in hurt['problems'])}
    return dict(status='PASS' if all(checks.values()) else 'FAIL',checks=checks,memory_growth_mb=growth,limits=LIMITS,
                first_day_after_installation=dict(longest_cycle_seconds=hurt['longest_cycle_seconds'],late_cycles=hurt['late_cycles'],
                    premarket_scan_seconds=hurt['job_seconds'].get('scan_premarket',{}).get('longest')),normal_day=clean,failure_morning=hurt,
                note='Candles are real and saved. Response time of 0.12 s, option premiums and quotes between candles are simulated. Live latency is not proven.')


def run(root=None, *, progress=print, with_soak=False, with_history=True):
    """All historical stages. Returns component results for the Phase 5 report."""
    out={}
    began=datetime.now(IST)
    if with_soak:
        progress('Simulated trading day')
        day=soak(progress=progress)
        out['simulated_day']=dict({k:day[k] for k in ('status','checks','memory_growth_mb','first_day_after_installation','note')},
                                  detail=save(root,'simulated-day',day))
        gc.collect()
        if not with_history:
            return out
    progress('Reading saved Dhan history')
    series,receipt=phase5_corpus.load(root,periods=(1440,5,15,60),instruments=('EQUITY','INDEX','FUTIDX','FUTSTK','OPTIDX'))
    if not series:
        out['history']=dict(status='BLOCKED',reason='No saved Dhan history on this PC')
        return out
    saved=phase5_quality.actions_path(root or ROOT)
    actions=json.loads(saved.read_text('utf-8')) if saved.is_file() else {}
    quality=phase5_quality.run(series,receipt,root=root or ROOT,actions=actions)
    out['data_quality']=dict(status=quality['status'],detail=save(root,'data-quality',quality))
    series=[s for s in series if s.instrument in ('EQUITY','INDEX')]
    report,held,data=research(series,progress=progress,root=root)
    out['research']=dict(status='PASS' if held['lookahead']['status']=='PASS' else 'FAIL',lookahead=held['lookahead'],stocks=report['stocks'],
                         folds=len(report['folds']),cpcv_splits=len(report['cpcv']['splits']),experiments=report['experiments'],
                         holdout_evaluation=held['evaluation'],detail=[save(root,'research-development',report),save(root,'research-holdout',held)])
    passed=[r for r in report['pattern_decisions'] if r['enabled']]
    out['selection']=dict(status='PASS' if report['gates']['passed'] and passed else 'BLOCKED',model_gates=report['gates'],
                          patterns_enabled=[[r['pattern'],r['direction'],r['timeframe']] for r in passed],
                          patterns_withheld=len(report['pattern_decisions'])-len(passed),
                          reasons=dict(Counter(x for r in report['pattern_decisions'] for x in r['reasons'])),
                          decision='No learned model or chart pattern is approved. Rules stay for research display and entry levels are withheld.' if not passed else 'See the enabled list.')
    publish(report,held)
    panel=data['panel']
    progress('Indicators, independent references and golden dates')
    out['indicators']=indicators(panel)
    out['reference']=phase5_reference.measure(panel)
    out['golden']=golden(panel,data['found'])
    out['speed']=speed(panel,data)
    progress('36-month self-correction replay')
    from insights import phase5_selfcorrect
    replay=phase5_selfcorrect.run(data,progress=progress)
    out['self_correction']=dict(status=replay['status'],checks=replay['checks'],loop=replay['scenarios']['real']['loop'],frozen=replay['scenarios']['real']['frozen'],
                                note=replay['note'],detail=save(root,'self-correction',replay))
    out['history']=dict(status='PASS',corpus_sha256=receipt['corpus_sha256'],started=began.isoformat(),minutes=round((datetime.now(IST)-began).total_seconds()/60,1))
    return out