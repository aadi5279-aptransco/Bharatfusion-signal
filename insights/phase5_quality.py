"""Data-quality validation of real Dhan history already saved on this PC.

Compares candles with independent facts: sessions agreed by the whole panel,
the exchange's own bonus and split records, and a second Dhan series of the same
stock. It never edits, fills or adjusts a candle.
"""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from fractions import Fraction
import json
import math
from pathlib import Path
import time

import pandas as pd

from insights.alpha.nse_evidence import SourceError, actions_url, download, share_factor
from insights.alpha.sessions import regular_session_bounds
from insights.config import IST, ROOT
from insights.exchange_calendar import KNOWN_FROM, KNOWN_TO, session_kind, special_sessions
from insights.pattern_engine import last_price_break
from insights.phase5_corpus import gaps, group_runs, observed_calendar, open_cache

ACTIONS_FILE='nse_corporate_actions.json'
# Prices a bonus or split this large would visibly halve or worse; smaller ones are listed, not judged.
MATERIAL=Fraction(5,4)


def actions_path(root=None):
    return Path(root or ROOT)/'research'/ACTIONS_FILE


def collect_actions(stocks, end, root=None, fetch=download, pause=.6):
    """Save the exchange's corporate-action rows. A failed symbol is recorded, never assumed clean."""
    path=actions_path(root)
    saved=json.loads(path.read_text('utf-8')) if path.is_file() else {}
    for s in stocks:
        start=s.frame.index[0].date()
        known=saved.get(s.isin)
        if known and known['status']=='OK' and known['from']<=start.isoformat() and known['to']>=end.isoformat():
            continue
        try:
            rows=json.loads(fetch(actions_url(start,s.symbol,end=end)))
            if not isinstance(rows,list):
                raise ValueError('Unexpected response')
            events=[dict(ex_date=pd.Timestamp(r['exDate']).date().isoformat(),purpose=str(r['subject']).strip())
                    for r in rows if r.get('series')=='EQ']
            saved[s.isin]=dict(status='OK',symbol=s.symbol,to=end.isoformat(),events=events,**{'from':start.isoformat()})
        except (SourceError,ValueError,KeyError,TypeError) as exc:
            saved[s.isin]=dict(status='UNAVAILABLE',symbol=s.symbol,reason=str(exc)[:120],events=[],to='',**{'from':''})
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(saved),'utf-8')
        temporary.replace(path)
        time.sleep(pause)
    return saved


def check_calendar(series):
    sessions,disputed=observed_calendar(series)
    special=special_sessions()
    inside=[d for d in sessions if KNOWN_FROM<=d<=KNOWN_TO]
    undocumented=[d.isoformat() for d in inside if session_kind(d,special=special)=='CLOSED']
    absent=[]
    day,last=(min(inside),max(inside)) if inside else (date.max,date.min)
    while day<=last:
        if session_kind(day,special=special)!='CLOSED' and day not in sessions:
            absent.append(day.isoformat())
        day+=timedelta(days=1)
    state='BLOCKED' if not inside else 'FAIL' if undocumented or absent or disputed else 'PASS'
    return sessions,dict(status=state,sessions=len(sessions),first=min(inside).isoformat() if inside else None,
        last=max(inside).isoformat() if inside else None,traded_but_listed_closed=undocumented,
        listed_open_but_not_traded=absent,disputed=[d.isoformat() for d in disputed],
        weekend_or_special=[d.isoformat() for d in inside if special.get(d.isoformat())])


def check_candles(series):
    """Structure of every stored candle: prices, ordering, time zone, grid and completeness."""
    c=Counter()
    examples=defaultdict(list)
    note=lambda kind,s,t:examples[kind].append(f'{s.symbol} {s.period}m {t}') if len(examples[kind])<5 else None
    for s in series:
        f=s.frame
        c['candles']+=len(f)
        c['duplicate_timestamps']+=int(f.index.duplicated().sum())
        c['unordered']+=int(not f.index.is_monotonic_increasing)
        prices=f[['open','high','low','close']]
        wrong=~((prices>0).all(axis=1)&(f.volume>=0)&(f.high>=prices.max(axis=1))&(f.low<=prices.min(axis=1)))
        c['impossible_prices']+=int(wrong.sum())
        for t in f.index[wrong][:2]:note('impossible_prices',s,t)
        if s.instrument=='EQUITY':
            c['zero_volume']+=int((f.volume==0).sum())
        minute=f.index.hour*60+f.index.minute
        fetched={}
        for chunk in s.chunks:
            fetched[chunk['month']]=max(fetched.get(chunk['month'],0),chunk['fetched'])
        received=pd.Series([fetched.get(m,0) for m in f.index.strftime('%Y-%m')],index=f.index)
        if s.period==1440:
            off=minute!=0
            c['daily_not_midnight_ist']+=int(off.sum())
            closed=f.index+pd.Timedelta(hours=15,minutes=30)
        else:
            closed=f.index+pd.Timedelta(minutes=s.period)
            kinds=[session_kind(d) for d in f.index.date]
            first=pd.Series(f.index.date,index=f.index).ne(pd.Series(f.index.date,index=f.index).shift()).to_numpy()
            for t,m,kind,head in zip(f.index,minute,kinds,first):
                grid=(m-555)%s.period==0
                if kind in ('SHORT','CLOSED'):
                    c['special_session_candles' if kind=='SHORT' else 'candles_on_a_holiday']+=1
                    if kind=='CLOSED':note('candles_on_a_holiday',s,t)
                elif m<555:
                    c['before_open']+=1;note('before_open',s,t)
                elif m+s.period>930 and grid:
                    c['closing_stub_or_fno_extension']+=1
                elif not grid:
                    c['first_trade_stamp' if head else 'unexplained_off_grid']+=1
                    if not head:note('unexplained_off_grid',s,t)
        forming=(closed.map(lambda t:t.timestamp()).to_numpy()>received.to_numpy())
        c['forming_candles']+=int(forming.sum())
        for t in f.index[forming][:2]:note('forming_candles',s,t)
    fatal=('duplicate_timestamps','unordered','impossible_prices','daily_not_midnight_ist','candles_on_a_holiday','before_open','unexplained_off_grid','forming_candles')
    return dict(status='BLOCKED' if not c['candles'] else 'FAIL' if any(c[k] for k in fatal) else 'PASS',
                counts={k:int(c[k]) for k in ('candles',*fatal,'zero_volume','first_trade_stamp','closing_stub_or_fno_extension','special_session_candles')},
                examples=dict(examples))


def check_coverage(series, sessions):
    """Daily sessions absent inside a stock's own history, and holes inside intraday days."""
    daily=[]
    for s in series:
        if s.period==1440 and s.instrument=='EQUITY':
            missing=gaps([t.date() for t in s.frame.index],sessions)
            if missing:
                daily.append(dict(symbol=s.symbol,missing=len(missing),sessions=len(s.frame),runs=group_runs(missing,sessions)))
    intraday=Counter()
    worst=[]
    for s in series:
        if s.period not in (5,15,60) or s.instrument!='EQUITY':
            continue
        days=pd.Series(1,index=s.frame.index).groupby(s.frame.index.date).sum()
        for day,n in list(days.items())[1:-1]:  # First and last requested days can be partial by request.
            if session_kind(day)!='REGULAR':
                continue
            low,high,_,_=regular_session_bounds(s.item,day)
            least=math.floor((low-555)/s.period)
            intraday['days']+=1
            if n<least:
                intraday['days_with_holes']+=1
                intraday['missing_candles']+=least-int(n)
                worst.append((least-int(n),s.symbol,s.period,day.isoformat()))
    worst.sort(reverse=True)
    return dict(status='PASS' if sessions else 'BLOCKED',daily_series=sum(s.period==1440 and s.instrument=='EQUITY' for s in series),
                daily_series_with_missing_sessions=len(daily),missing_daily_sessions=sum(d['missing'] for d in daily),
                daily=sorted(daily,key=lambda d:-d['missing']),intraday=dict(intraday),
                worst_intraday=[dict(missing=a,symbol=b,interval=p,date=d) for a,b,p,d in worst[:10]],
                treatment='Missing candles are never filled. Incomplete weeks and months are not aggregated, and research labels crossing a hole are dropped.')


def check_adjustment(series, actions):
    """Exchange bonus and split ex-dates against the move Dhan actually stores."""
    rows=[]
    unknown=[]
    for s in series:
        if s.period!=1440 or s.instrument!='EQUITY' or s.segment!='NSE_EQ':
            continue
        record=actions.get(s.isin)
        if not record or record['status']!='OK':
            unknown.append(s.symbol)
            continue
        days=[t.date().isoformat() for t in s.frame.index]
        factors={}
        for e in record['events']:
            factor=share_factor(e['purpose'])
            if factor:
                factors[e['ex_date']]=factors.get(e['ex_date'],Fraction(1))*factor
        for ex_date,factor in factors.items():
            later=[i for i,d in enumerate(days) if d>=ex_date]
            if not later or later[0]==0 or factor<MATERIAL:
                continue
            i=later[0]
            move=float(s.frame.open.iloc[i]/s.frame.close.iloc[i-1])
            adjusted=abs(math.log(move))<abs(math.log(move*float(factor)))
            rows.append(dict(symbol=s.symbol,ex_date=ex_date,share_factor=str(factor),open_to_prior_close=round(move,4),adjusted=adjusted))
    bad=[r for r in rows if not r['adjusted']]
    return dict(status='BLOCKED' if not rows else 'FAIL' if bad else 'PASS',events_checked=len(rows),
                adjusted_by_dhan=sum(r['adjusted'] for r in rows),conflicts=bad,
                events=sorted(rows,key=lambda r:r['ex_date']),symbols_without_exchange_record=unknown,
                source='NSE corporate-actions records',note='Cash dividends and rights are not adjusted. Demergers need separate review.')


def check_two_series(series, tolerance=.002):
    """Daily candles against the same stock's intraday candles from a separate Dhan endpoint."""
    daily={(s.isin,s.segment):[] for s in series if s.period==1440 and s.instrument=='EQUITY'}
    for s in series:
        if s.period==1440 and (s.isin,s.segment) in daily and s.instrument=='EQUITY':
            daily[(s.isin,s.segment)].append(s.frame)
    c=Counter()
    conflicts=[]
    for s in series:
        if s.period not in (5,15) or s.instrument!='EQUITY' or (s.isin,s.segment) not in daily:
            continue
        frames=daily[(s.isin,s.segment)]
        whole={t.date():r for f in frames for t,r in zip(f.index,f.itertuples())}
        days=list(s.frame.groupby(s.frame.index.date))
        for day,g in days[1:-1]:
            if day not in whole or session_kind(day)!='REGULAR':
                continue
            d=whole[day]
            c['compared']+=1
            open_ok=abs(g.open.iloc[0]/d.open-1)<=tolerance
            inside=g.high.max()<=d.high*(1+tolerance) and g.low.min()>=d.low*(1-tolerance)
            full=abs(g.high.max()/d.high-1)<=tolerance and abs(g.low.min()/d.low-1)<=tolerance
            close_gap=abs(g.close.iloc[-1]/d.close-1)
            c['open_matches']+=open_ok;c['range_contained']+=inside;c['range_matches']+=full
            c['close_within_half_percent']+=close_gap<=.005
            if not inside:
                conflicts.append(dict(symbol=s.symbol,interval=s.period,date=day.isoformat(),
                    intraday=[float(g.low.min()),float(g.high.max())],daily=[float(d.low),float(d.high)]))
    n=c['compared']
    return dict(status='BLOCKED' if not n else 'FAIL' if len(conflicts)>n*.01 else 'PASS',days=n,
                rates={k:round(c[k]/n,5) for k in ('open_matches','range_contained','range_matches','close_within_half_percent')} if n else {},
                conflicts=len(conflicts),examples=conflicts[:10],tolerance=tolerance,
                limit='At most 1% of stock-days may show an intraday price outside the daily range.')


def quarantine_summary(root=None):
    db=open_cache(root)
    if db is None:
        return {}
    with closing(db):
        try:
            rows=db.execute('SELECT reason,count(*) FROM quarantine GROUP BY reason').fetchall()
        except Exception:
            return {}
    return dict(rows)


def run(series, receipt, *, root=None, actions=None):
    sessions,calendar=check_calendar(series)
    checks=dict(calendar=calendar,candles=check_candles(series),coverage=check_coverage(series,sessions),
                bonus_and_split=check_adjustment(series,actions or {}),daily_vs_intraday=check_two_series(series))
    states=[c['status'] for c in checks.values()]
    return dict(status='FAIL' if 'FAIL' in states else 'BLOCKED' if 'BLOCKED' in states else 'PASS',
        corpus={k:v for k,v in receipt.items() if k!='separated_runs'},
        price_basis_or_coverage_splits=receipt.get('separated_runs',[]),checks=checks,
        rejected_before_storage=quarantine_summary(root),network_requests=0,
        limits=['Stocks come from lists that exist today, so delisted companies are absent.',
                'Candles are compared with a second Dhan series and NSE action records, not with tick data.'])