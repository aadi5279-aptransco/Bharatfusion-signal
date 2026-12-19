"""Multi-label geometry scoring at independently annotated completed-candle times."""
from hashlib import sha256
import json
from pathlib import Path

from insights.alpha.readiness import timestamp
from patterns import CANDLE_NAMES, CHART_NAMES

CATALOG=frozenset(CANDLE_NAMES)|frozenset(CHART_NAMES)


def compare_gold(labels, observed, report_id, now):
    if (labels.get('version')!='phase5-gold-v1' or labels.get('report_id')!=report_id
            or labels.get('blind_review') is not True or not str(labels.get('reviewer') or '').strip()
            or labels.get('scope')!='all_pattern_names_at_labeled_closes'):
        raise ValueError('Independent complete annotations for this research report are required')
    at=timestamp(labels['annotated_at'])
    if at>now:
        raise ValueError('Gold annotation time is in the future')
    marks={}
    for row in labels['labels']:
        t=timestamp(row['closed_at'])
        names=row['patterns']
        if (t in marks or t not in observed or t>at or not isinstance(names,list)
                or len(names)!=len(set(names)) or not set(names)<=CATALOG):
            raise ValueError('Invalid or duplicate gold clock or pattern')
        marks[t]=set(names)
    if not marks:
        raise ValueError('No independently annotated closes supplied')
    results={}
    for name in sorted(CATALOG):
        tp=fp=fn=tn=0
        for t,actual in marks.items():
            pred=name in observed[t]
            truth=name in actual
            if pred and truth:tp+=1
            elif pred:fp+=1
            elif truth:fn+=1
            else:tn+=1
        f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None
        flags=[]
        if not tp+fn:flags.append('NO_POSITIVE_GOLD_EXAMPLES')
        if not tn+fp:flags.append('NO_NEGATIVE_GOLD_EXAMPLES')
        if fp:flags.append('FALSE_POSITIVES')
        if fn:flags.append('MISSED_PATTERNS')
        results[name]=dict(tp=tp,fp=fp,fn=fn,tn=tn,precision=tp/(tp+fp) if tp+fp else None,
                           recall=tp/(tp+fn) if tp+fn else None,f1=f1,flags=flags)
    return dict(status='PASS',scope='Metrics computed for the independently annotated closes only',
                annotated_closes=len(marks),available_closes=len(observed),per_pattern=results,
                annotation_time=at.isoformat(),production_changed=False)


def read_gold(path,observed,report_id,now):
    raw=Path(path).read_bytes()
    data=compare_gold(json.loads(raw.decode('utf-8-sig')),observed,report_id,now)
    data['annotation_sha256']=sha256(raw).hexdigest()
    return data
