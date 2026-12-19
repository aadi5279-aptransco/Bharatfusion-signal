"""Local read-only evidence collection. Default never contacts Dhan."""
import argparse,json,os,re
from pathlib import Path
from datetime import datetime,timedelta
import pandas as pd
from insights.config import IST,ROOT
from insights.brokers.dhan import DhanReadOnly
from insights.data_layer.evidence import candle_evidence,result_status
from insights.data_layer.history import validate
from insights.data_layer.transport import DataError

class CashSampleUnavailable(ValueError):
    def __init__(self, reason, attempts):
        super().__init__(reason)
        self.reason, self.attempts = reason, attempts

def option_daily_retry(broker, item, now, sessions):
    """Probe a native daily candle for a day on which this exact option returned intraday history."""
    dates = [row['date'] for row in sessions if row['date'] < now.date().isoformat()]
    if not dates:
        return dict(status='NOT_RUN', reason='NO_PRIOR_OBSERVED_SESSION')
    day = datetime.fromisoformat(max(dates)).date()
    payload = dict(securityId=str(item['id']), exchangeSegment=item['segment'], instrument=item['instrument'],
                   oi=True, fromDate=day.isoformat(), toDate=(day+timedelta(days=1)).isoformat())
    detail = dict(endpoint='/charts/historical', security_id=payload['securityId'], session=day.isoformat(),
                  from_date=payload['fromDate'], to_date_exclusive=payload['toDate'])
    try:
        raw = broker.transport.request('POST', detail['endpoint'], payload)
        raw = raw.get('data', raw) if isinstance(raw, dict) else raw
        data, quality = validate(raw, 1440, now, item['segment'])
        stamps = pd.to_datetime(data['timestamp'], unit='s', utc=True).tz_convert(IST).normalize()
        if (len(stamps) != 1 or stamps[0].date() != day or 'open_interest' not in data
                or quality['forming_removed']):
            return dict(detail, status='UNAVAILABLE', reason='EXACT_SESSION_AND_OI_UNVERIFIED')
        frame = pd.DataFrame({k:data[k] for k in ('open','high','low','close','volume')}, index=stamps)
        frame['oi'] = data['open_interest']
        return dict(detail, status='PASS', result=candle_evidence(frame, 1440, now, item, quality))
    except DataError as exc:
        return dict(detail, status='UNAVAILABLE', reason='NATIVE_DAILY_REQUEST_OR_VALIDATION_FAILED', error_code=exc.code)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return dict(detail, status='UNAVAILABLE', reason='INVALID_DAILY_RESPONSE')

def run(live=False, *, broker=None, cash_samples=None):
    report=dict(phase=0,checked_at=datetime.now(IST).isoformat(),mode='LIVE READ-ONLY' if live else 'OFFLINE PREFLIGHT',
                real_dhan_verified=False,checks=[],unverified=['Sandbox market-data capability and endpoint not confirmed',
                'Split/bonus/dividend adjustment status; do not train models until independently verified',
                'Special sessions, suspended/delisted coverage and expired derivative behaviour',
                'Empirical maximum request window; implementation uses <=31-day partitions',
                'Full live-market forming-candle observation and zero-volume interpretation'])
    b=broker if broker is not None else DhanReadOnly();report['credentials_present']=b.configured()
    if not live:
        report['status']='NOT RUN — pass --live on your locally configured PC';return report
    if not b.configured():report['status']='BLOCKED — configure local Dhan environment; never paste tokens in chat';return report
    profile=b.check_profile();report['profile']=profile
    if profile.get('status')!='VERIFIED RESPONSE' or str(profile.get('data_plan','')).lower()!='active':
        report['status']='BLOCKED — profile/active data entitlement not verified';return report
    now=datetime.now(IST)
    def check(label,fn):
        try:
            result=fn()
            entry=dict(check=label,status=result_status(result),result=result)
            if result is None:entry['reason']='NO_RESULT_OR_MAPPING'
            report['checks'].append(entry)
            return result
        except CashSampleUnavailable as exc:
            report['checks'].append(dict(check=label,status='UNAVAILABLE',reason=exc.reason,source_attempts=exc.attempts))
            return None
        except Exception as exc:
            # Fixed categories only: arbitrary exception messages can contain secrets.
            category='DATA_REQUEST_FAILED' if isinstance(exc,RuntimeError) else 'SCHEMA_OR_EMPTY_RESULT' if isinstance(exc,(ValueError,KeyError,TypeError,IndexError,StopIteration)) else 'UNEXPECTED_CHECK_ERROR'
            report['checks'].append(dict(check=label,status='UNAVAILABLE',reason=category,error_code=getattr(exc,'code','DATA_ERROR') if re.fullmatch(r'(?:DH-)?[0-9]{3}|HTTP_[0-9]{3}|DATA_ERROR|AUTH_REJECTED|CONNECTION_UNAVAILABLE',str(getattr(exc,'code',''))) else 'DATA_ERROR'))
            return None
    mapped=[]
    try:mapped=b.instruments()
    except Exception:report['status']='BLOCKED — official master unavailable';return report
    report['master']=dict(b.master.status)
    indices=[x for x in mapped if x.get('kind')=='index'][:1]
    stocks=[x for x in mapped if x.get('kind')=='stock'][:2]
    samples=indices+stocks
    if not indices or len(stocks)<2:report['checks'].append(dict(check='Representative sample coverage',status='UNAVAILABLE',reason='MISSING_INDEX_OR_STOCK_SAMPLES'))
    for x in samples.copy():
        future=check(x['symbol']+' futures mapping',lambda i=x:i.get('future') if i.get('kind')=='stock' else b.index_future(i,now))
        if future:samples.append(dict(future,kind='future'))
    if cash_samples is not None:
        for name, fn in cash_samples(b):
            item=check(name+' representative cash mapping',fn)
            if item:
                samples.append(dict(item,symbol=name+' / '+item['symbol']))
    if indices:
        x=indices[0]
        try:
            expiry=next(e for e in sorted(b.expiry_list(x)) if e>=now.date().isoformat())
            chain=b.option_chain(x,expiry);spot=float(chain['last_price'])
            strike,legs=min(((float(k),v) for k,v in chain['oc'].items()),key=lambda z:abs(z[0]-spot))
            for side in ('ce','pe'):
                sid=legs.get(side,{}).get('security_id')
                if not sid:raise ValueError('Missing ATM leg')
                if sid:samples.append(dict(id=str(sid),symbol=f"{x['symbol']} ATM {side.upper()}",segment='BSE_FNO' if x['symbol'].upper()=='SENSEX' else 'NSE_FNO',instrument='OPTIDX',kind='option',expiry=expiry,strike=strike,side=side.upper()))
            report['checks'].append(dict(check='Live expiry list and option chain',status='PASS',expiry=expiry,strike_count=len(chain['oc'])))
        except Exception:report['checks'].append(dict(check='Live expiry list and option chain',status='UNAVAILABLE'))
    def candles(item,period):
        f=b.daily(item,now,days=60,oi=item.get('kind') in ('future','option')) if period==1440 else b.history(item,now,minutes=period,lookback_days=7,oi=item.get('kind') in ('future','option'))
        if f.empty:raise ValueError()
        return candle_evidence(f,period,now,item,b.data_status()['quality'],requested_start=now-timedelta(days=7) if period<1440 else None)
    for item in samples:
        daily_check = None
        for period in (1440,1,5,15,25,60):
            result = check(item['symbol']+' '+str(period)+'m',lambda i=item,p=period:candles(i,p))
            if period == 1440 and item.get('kind') == 'option':
                daily_check = report['checks'][-1]
            if period == 5 and daily_check and daily_check.get('error_code') == 'DH-907':
                sessions = result['returned_quality']['sessions'] if result else []
                retry = option_daily_retry(b, item, now, sessions)
                daily_check['requested_history_days'] = 60
                daily_check['full_window_verified'] = False
                daily_check['native_daily_retry'] = retry
                if retry['status'] == 'PASS':
                    daily_check.update(status='REVIEW', reason='ONLY_ONE_NATIVE_DAILY_SESSION_VERIFIED')
    report['data_layer']=b.data_status();report['real_dhan_calls_run']=True;report['smoke_checks_passed']=bool(report['checks']) and all(x['status']=='PASS' for x in report['checks'])
    report['status']='SMOKE CHECKS PASSED — PHASE 0 EMPIRICAL ITEMS STILL OPEN' if report['smoke_checks_passed'] else 'PARTIAL — REVIEW WARNINGS AND UNAVAILABLE CHECKS'
    return report

def main():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1]/'.env',override=False)
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');args=p.parse_args()
    result=run(args.live);folder=ROOT/'phase0_reports';folder.mkdir(parents=True,exist_ok=True)
    path=folder/('phase0-'+datetime.now(IST).strftime('%Y%m%d-%H%M%S')+'.json')
    path.write_text(json.dumps(result,indent=2,default=str),encoding='utf-8')
    print(json.dumps(result,indent=2,default=str));print('Report:',path)
if __name__=='__main__':main()
