"""Read prospective evaluation receipts only after the frozen paper period has ended."""
from collections import defaultdict
from math import isfinite
from statistics import mean

from insights.alpha.forward_lab import decision
from insights.alpha.lab_registry import Registry, experiment_store
from insights.alpha.model_lab import POLICY, code_hash
from patterns import CANDLE_NAMES, CHART_NAMES


def outcome_metrics(values):
    if not values:
        return dict(trades=0,expectancy_r=None)
    gain=sum(x for x in values if x>0)
    loss=-sum(x for x in values if x<0)
    equity=peak=drawdown=0.
    for v in values:
        equity+=v
        peak=max(peak,equity)
        drawdown=max(drawdown,peak-equity)
    return dict(trades=len(values),expectancy_r=mean(values),win_rate=sum(x>0 for x in values)/len(values),
                profit_factor=gain/loss if loss else None,max_drawdown_r=drawdown)


def prospective(root,now):
    registry=Registry(root)
    frozen=registry.records(('FROZEN',),limit=1)
    if not frozen:
        return dict(status='BLOCKED',reason='No frozen model and prospective observations in this installation')
    if not registry.audit():
        return dict(status='FAIL',reason='Model registry failed its hash chain check')
    model=frozen[0]['body']
    if model['code_hash']!=code_hash():
        return dict(status='BLOCKED',reason='Frozen model belongs to a different engine revision',receipt=model['receipt'])
    if now.date().isoformat()<model['paper_end']:
        return dict(status='BLOCKED',reason='Frozen prospective observation period is still open',
                    receipt=model['receipt'],holdout_start=model['holdout_start'],paper_start=model['paper_start'],
                    paper_end=model['paper_end'],holdout_sealed=True)
    history=experiment_store(root).read_receipt(model['study'],model['receipt'])
    if history.get('data_hash')!=model['data_hash'] or history.get('code_hash')!=model['code_hash']:
        return dict(status='FAIL',reason='Frozen source and experiment receipt disagree')
    verdict=decision(registry,model['receipt'],now)
    closes=registry.records(('CLOSE',),model=model['receipt'])
    # No implicit selection of only profitable or observed families. Until the
    # engine has a narrower frozen allow-list, every catalogued family is in scope.
    catalog=set(CANDLE_NAMES)|set(CHART_NAMES)
    expected={row['group'][8:]:row['mean_net_r'] for row in history['failures'] if row['group'].startswith('pattern:')}
    breakdown={}
    for phase in ('HOLDOUT','PAPER'):
        events=[r for e in closes if e['body']['phase']==phase for r in e['body']['outcomes']
                if r['model']['status']=='RESOLVED']
        values=defaultdict(list)
        for row in sorted(events,key=lambda r:(r['model']['end'],r['isin'])):
            net=row['model']['net_r']
            if not isfinite(net):
                raise ValueError('Nonfinite prospective result')
            for pattern in set(row.get('patterns',())):
                values[pattern].append(net)
        breakdown[phase]={}
        for name in sorted(catalog|values.keys()):
            group=outcome_metrics(values[name])
            avg=group.get('expectancy_r')
            base=expected.get(name)
            group.update(development_expectancy_r=base,gap_r=avg-base if avg is not None and base is not None else None,
                         supported=(len(values[name])>=max(POLICY.min_pattern_trades,model['policy']['min_pattern_trades'])
                                    and avg is not None and avg>0 and base is not None))
            breakdown[phase][name]=group
    supported=all(row['supported'] for phase in breakdown.values() for row in phase.values())
    return dict(status='PASS' if supported and verdict['eligible'] and not verdict['breach'] else 'BLOCKED',
                reason='Frozen prospective evidence reviewed',receipt=model['receipt'],
                holdout=verdict['holdout'],paper=verdict['paper'],paired_gate=verdict['eligible'],
                breach=verdict['breach'],per_pattern=breakdown,changed_production=False)
