"""Pinned sandbox then live read-only Dhan probes. Credentials never leave their origin."""
from collections import Counter
import csv
from datetime import datetime, timedelta
from hashlib import sha256
import io
import os
import re
from urllib.request import Request, build_opener

from insights.brokers.dhan import DhanReadOnly
from insights.config import IST
from insights.data_layer.history import validate
from insights.data_layer.transport import DataError, NoRedirect, ReadOnlyViolation, Transport
from insights.phase0_check import run as history_matrix

READS = frozenset({('GET','/profile'),('POST','/charts/historical'),('POST','/charts/intraday'),
                   ('POST','/optionchain'),('POST','/optionchain/expirylist')})
INDICES = (('Nifty 100','ind_nifty100list.csv',100),('Nifty Midcap 150','ind_niftymidcap150list.csv',150),
           ('Nifty Smallcap 250','ind_niftysmallcap250list.csv',250))


class ProbeTransport(Transport):
    def __init__(self,folder,credentials,environment):
        if environment not in ('sandbox','live'):
            raise ValueError('Unknown Dhan environment')
        self.environment=environment
        self.sent=Counter()
        super().__init__(folder,lambda:credentials,sender=self.send_probe)

    def request(self,method,path,payload=None):
        if (method,path) not in READS:
            raise ReadOnlyViolation('Phase 5 accepts only the five read operations')
        return super().request(method,path,payload)

    def send_probe(self,method,path,payload,headers):
        if (method,path) not in READS:
            raise ReadOnlyViolation('Phase 5 operation blocked')
        if sum(self.sent.values())>=400:
            raise DataError('Phase 5 request budget exhausted')
        self.sent[path]+=1
        return self.send_to(self.environment,method,path,payload,headers)


def representative(broker,title,file,count):
    url='https://www.niftyindices.com/IndexConstituent/'+file
    req=Request(url,headers={'User-Agent':'BharatSignal/1.0','Accept':'text/csv'})
    with build_opener(NoRedirect()).open(req,timeout=15) as response:
        data=response.read(512001)
    if len(data)>512000:
        raise ValueError('Constituent response exceeds limit')
    rows=list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
    members={r['ISIN Code'].strip():r['Symbol'].strip() for r in rows if r['Series'].strip()=='EQ'
             and re.fullmatch(r'IN[A-Z0-9]{10}',r['ISIN Code'].strip())}
    if not count<=len(rows)<=count+10 or len(members)<count-5:
        raise ValueError('Constituent list has unexpected coverage')
    matches={}
    for item in broker.longterm_instruments():
        isin=item.get('isin')
        if item['segment']=='NSE_EQ' and isin in members:
            matches.setdefault(isin,[]).append(item)
    unique=sorted((members[k],k,items[0]) for k,items in matches.items() if len(items)==1)
    if not unique:
        raise ValueError('No unambiguous NSE cash ISIN in official master')
    ticker,_,item=unique[0]
    return dict(item,ticker=ticker,membership=title,membership_url=url,
                membership_sha256=sha256(data).hexdigest(),membership_checked=datetime.now(IST).date().isoformat())


def cap_samples(broker):
    for title,file,count in INDICES:
        yield title,lambda t=title,f=file,n=count:representative(broker,t,f,n)


def read_sandbox(wire,now):
    raw=wire.request('GET','/profile')
    profile=raw.get('data',raw)
    if not isinstance(profile,dict) or str(profile.get('dataPlan','')).lower()!='active':
        raise DataError('Sandbox profile did not establish active data entitlement')
    chart=wire.request('POST','/charts/intraday',dict(securityId='13',exchangeSegment='IDX_I',
        instrument='INDEX',interval='5',oi=False,fromDate=(now-timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S'),
        toDate=now.strftime('%Y-%m-%d %H:%M:%S')))
    raw=chart.get('data',chart)
    data,quality=validate(raw,5,now)
    if not data['timestamp']:
        raise DataError('No completed sandbox history available')
    return dict(status='PASS',environment='sandbox',entitlement='ACTIVE',rows=len(data['timestamp']),
                sample='NIFTY index 5m',quality=quality)


def run_broker(root, checkpoint, *, environ=None, factory=ProbeTransport, sandbox=read_sandbox, live=history_matrix):
    env=os.environ if environ is None else environ
    stages={'sandbox':dict(status='BLOCKED',reason='Sandbox credentials required locally'),
            'live':dict(status='NOT_RUN',reason='Sandbox profile and history must pass first')}
    def save():
        checkpoint(dict(stages))
    save()
    creds=(env.get('DHAN_SANDBOX_CLIENT_ID'),env.get('DHAN_SANDBOX_ACCESS_TOKEN'))
    if not all(creds):
        return stages
    wire=factory(root/'phase5_sandbox',creds,'sandbox')
    try:
        stages['sandbox']=sandbox(wire,datetime.now(IST))
    except (DataError,ValueError,KeyError,TypeError,OSError) as exc:
        stages['sandbox']=dict(status='BLOCKED',reason='Sandbox profile, entitlement or chart unavailable',
                               code=exc.code if isinstance(exc,DataError) else 'INVALID_RESPONSE')
    stages['sandbox']['requests_by_path']=dict(wire.sent)
    save()
    if stages['sandbox']['status']!='PASS':
        return stages
    creds=(env.get('DHAN_CLIENT_ID'),env.get('DHAN_ACCESS_TOKEN'))
    if not all(creds):
        stages['live']=dict(status='BLOCKED',reason='Live read-only credentials required locally')
        save()
        return stages
    # Use the installation's live quota and resumable candle cache. Sandbox
    # candles and authentication are confined to a different directory.
    wire=factory(root,creds,'live')
    b=DhanReadOnly(*creds,transport=wire,allow_renewal=False)
    try:
        report=live(True,broker=b,cash_samples=cap_samples)
        fresh=sum(wire.sent[path] for path in ('/charts/historical','/charts/intraday'))
        stages['live']=dict(status='PASS' if report.get('smoke_checks_passed') and fresh else 'BLOCKED',
                            checked_at=report['checked_at'],profile=report.get('profile',{}).get('status'),
                            checks=report['checks'],history_network_attempts=fresh,source_status=report['status'],
                            requests_by_path=dict(wire.sent),quota=wire.status()['requests'],
                            scope='Read-only smoke matrix. May include completed locally cached partitions.')
    except (DataError,ValueError,KeyError,TypeError,OSError) as exc:
        stages['live']=dict(status='BLOCKED',reason='Live read-only matrix could not complete',
                            requests_by_path=dict(wire.sent),code=exc.code if isinstance(exc,DataError) else 'INVALID_RESPONSE')
    save()
    return stages
