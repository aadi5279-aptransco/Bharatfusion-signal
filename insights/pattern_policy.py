"""Which chart patterns may create an entry plan, decided only by recorded tests.

The test summary ships with the application and holds no candles. A pattern that
has no passing record stays visible on charts with what was measured, but never
receives entry, stop or target levels.
"""
from functools import lru_cache
import json
from pathlib import Path

PATH=Path(__file__).resolve().parent/'pattern_policy.json'
VERSION='pattern-policy-1'


def read(path=None):
    path=Path(path or PATH)
    try:
        stamp=path.stat().st_mtime_ns
    except OSError:
        return {}
    return _read(str(path),stamp)


@lru_cache(maxsize=4)
def _read(path,_stamp):
    try:
        saved=json.loads(Path(path).read_text('utf-8'))
        if saved.get('version')!=VERSION:
            return {}
        return {(r['timeframe'],r['pattern'],r['direction']):r for r in saved['rows']}|{'rules_hash':saved['rules_hash']}
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return {}


@lru_cache(maxsize=1)
def current_rules():
    from insights.phase5_swing import rules_hash
    return rules_hash()


def record(pattern, direction, timeframe):
    """The measured history of one pattern and whether it may create levels."""
    saved=read()
    row=saved.get((timeframe,pattern,direction))
    if not row:
        return dict(enabled=False,label='Not tested on past data',trades=0,reasons=['No recorded test'])
    enabled=bool(row['enabled']) and saved['rules_hash']==current_rules()
    reasons=list(row['reasons']) or ([] if enabled else ['Pattern rules changed since the test'])
    label='Passed every test' if enabled else reasons[0]
    return dict(enabled=enabled,label=label,trades=row['trades'],win_rate=row.get('win_rate'),expectancy_r=row.get('expectancy_r'),
                holdout_trades=row.get('holdout_trades'),holdout_expectancy_r=row.get('holdout_expectancy_r'),reasons=reasons)


def summary(path=None):
    """The complete list for the Model Health page, weakest evidence included."""
    try:
        body=json.loads(Path(path or PATH).read_text('utf-8'))
        if body.get('version')!=VERSION:
            return None
        return dict({k:v for k,v in body.items() if k!='rows'},enabled=sum(r['enabled'] for r in body['rows']),rows=body['rows'])
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return None


def enabled(pattern):
    return record(pattern['pattern'],pattern['direction'],pattern['timeframe'])['enabled']


def write(rows, rules_hash, facts, path=None):
    """Replace the shipped summary. `rows` carry aggregates only."""
    keep=('timeframe','pattern','direction','trades','win_rate','expectancy_r','profit_factor','holdout_trades','holdout_expectancy_r','enabled','reasons')
    body=dict(version=VERSION,rules_hash=rules_hash,**facts,rows=[{k:r.get(k) for k in keep} for r in rows])
    path=Path(path or PATH)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(body,indent=1)+'\n','utf-8',newline='\n')
    temporary.replace(path)
    return body