"""Exact endpoint allow-list, conservative token buckets and durable quota accounting."""
import json,logging,math,random,sqlite3,threading,time,re
from email.utils import parsedate_to_datetime
from pathlib import Path
from datetime import datetime
from http.client import HTTPSConnection
from urllib.request import Request,build_opener,HTTPRedirectHandler,HTTPSHandler
from urllib.error import HTTPError,URLError
from insights.config import IST

ALLOWED={('GET','/profile'):'profile',('GET','/RenewToken'):'profile',
 ('POST','/charts/historical'):'data',('POST','/charts/intraday'):'data',('POST','/charts/rollingoption'):'data',
 ('POST','/optionchain'):'chain',('POST','/optionchain/expirylist'):'chain',
 ('POST','/marketfeed/quote'):'quote'}
LIMITS={'data':4.0,'quote':.9,'chain':1/3.1,'profile':2.0}
SANDBOX_IDENTITY_READ = ('GET', '/fundlimit')
log=logging.getLogger(__name__)


def provider_code(obj):
    if not isinstance(obj, dict):
        return None
    remarks = obj.get('remarks')
    value = obj.get('errorCode') or (remarks.get('error_code') if isinstance(remarks, dict) else None)
    return str(value) if re.fullmatch(r'(?:DH-)?[0-9]{3}', str(value)) else None


def http_provider_code(exc):
    # Read only bounded client-error JSON. Discard the body and all free text.
    if not (400 <= exc.code < 500) or exc.code in (401, 403, 429) or exc.fp is None:
        return None
    try:
        body = exc.read(4097)
        return provider_code(json.loads(body)) if len(body) <= 4096 else None
    except (ValueError, OSError, TypeError):
        return None


def missing_plan(exc):
    """Whether a refusal says the account has no market-data subscription. Nothing else is read or kept."""
    if exc.code not in (401,403) or exc.fp is None:return False
    try:
        body=exc.read(4097)
        return len(body)<=4096 and provider_code(json.loads(body))=='DH-902'
    except (ValueError,OSError,TypeError):return False


class DataError(RuntimeError):
    def __init__(self,message,code='DATA_ERROR',http_status=None):
        super().__init__(message)
        self.http_status=http_status
        self.code=str(code) if re.fullmatch(r'(?:DH-)?[0-9]{3}|HTTP_[0-9]{3}|DATA_ERROR|AUTH_REJECTED|CONNECTION_UNAVAILABLE|INVALID_JSON|EMPTY_RESPONSE',str(code)) else 'DATA_ERROR'
class ReadOnlyViolation(DataError):pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise DataError('Redirect blocked; credentials were not forwarded')

class _Connection(HTTPSConnection):
    """Waits at most four seconds for the connection, then as long as allowed for the answer. Now and then a connection to Dhan is not taken up (measured on
    1 January 2027, from another program too: 21 seconds until Windows gives up); a new try gets through at once."""
    CONNECT=4.
    def connect(self):
        allowed=self.timeout
        if isinstance(allowed,(int,float)):self.timeout=min(self.CONNECT,allowed)
        try:super().connect()
        finally:self.timeout=allowed
        self.sock.settimeout(allowed if isinstance(allowed,(int,float)) else None)
class SoonAgain(HTTPSHandler):
    def https_open(self,req):return self.do_open(_Connection,req)

_ROW=threading.local()
def first(on=True):
    """This thread's requests go before those of the background scans: what the user clicked, and the live index readings. Returns what it was."""
    was=getattr(_ROW,'first',False);_ROW.first=bool(on);return was
def is_first():return getattr(_ROW,'first',False)
def quick(seconds=8.):
    """This thread's requests are given up after so many seconds and tried twice, not four times. For live prices: a new request is better than a late answer."""
    _ROW.seconds=seconds
def patience():return getattr(_ROW,'seconds',None)

class Bucket:
    """So many requests a second. A thread marked with first() is served before all others: on 1 January 2027 a report the user asked for waited 137 seconds
    among the requests of a scan, which takes 7 seconds alone.

    When Dhan says "too many requests", everyone waits together and goes on at half the speed; while answers come it is faster again in about 15 seconds, up to
    just below the speed that was refused, and from there only very slowly (by time, not by answers: option lists get only one in three seconds). On 1 January 2027 the scans kept asking at full speed after a refusal, and the refusals
    went on for three minutes."""
    PAUSE=2.;LONGEST=30.;SLOWEST=.25;BELOW=.85;BACK=40.;CREEP=2000.;GAP=10.
    def __init__(self,rate,clock=time.monotonic,sleep=time.sleep):
        self.rate=rate;self.clock=clock;self.sleep=sleep;self.tokens=1.;self.last=clock();self.lock=threading.Lock();self.count=threading.Lock();self.front=0
        self.speed=self.top=rate;self.until=self.tuned=self.last
    def refused(self,wait=0.):
        """Dhan refused. True when this starts a new pause; the answers to requests that were already on their way change nothing."""
        with self.count:
            now=self.clock()
            if now<self.until:return False
            self.top=max(self.rate*self.SLOWEST,self.speed*self.BELOW);self.speed=max(self.rate*self.SLOWEST,self.speed/2);self.until=self.tuned=now+min(self.LONGEST,max(self.PAUSE,wait));return True
    def answered(self):
        if self.speed<self.rate:
            with self.count:
                now=self.clock();passed=min(self.GAP,max(0.,now-self.tuned));self.tuned=max(now,self.tuned)
                self.speed=min(self.top,self.speed+self.rate*passed/self.BACK) if self.speed<self.top else min(self.rate,self.speed+self.rate*passed/self.CREEP)
    def acquire(self):
        if not is_first():
            while True:
                with self.lock:
                    if not self.front:return self._take()
                time.sleep(.02)
        with self.count:self.front+=1
        try:
            with self.lock:self._take()
        finally:
            with self.count:self.front-=1
    def _take(self):
        while True:
            now=self.clock()
            if now<self.until:self.tokens=0.;self.last=self.until;self.sleep(self.until-now);continue
            self.tokens=min(1.,self.tokens+max(0.,now-self.last)*self.speed);self.last=now
            if self.tokens>=1-1e-9:self.tokens=max(0.,self.tokens-1);return
            self.sleep((1-self.tokens)/self.speed)

_BUCKETS={k:Bucket(v) for k,v in LIMITS.items()}
class Guard:
    """Stops one kind of request after repeated failures, then lets a single attempt check again."""
    def __init__(self):self.failures=0;self.until=0.;self.error=None;self.token=None
    def waiting(self,token):
        if self.token!=token:self.failures=0;self.error=None;self.token=token    # A renewed token starts afresh.
        return self.error if self.error and time.monotonic()<self.until else None
    def failed(self,limit,seconds,*error):
        self.failures+=1
        if limit and self.failures>=limit:self.until=time.monotonic()+seconds;self.error=error
    def worked(self):self.failures=0;self.error=None


class Transport:
    allowed = ALLOWED
    pause_after = 3          # Consecutive failed requests of one kind. Every stock would otherwise repeat all retries.
    pause_seconds = {'AUTH_REJECTED':60.}

    def __init__(self,root,credentials,sender=None,buckets=None,sleep=time.sleep):
        self.path=Path(root)/'dhan_data.sqlite';self.path.parent.mkdir(parents=True,exist_ok=True)
        self.credentials=credentials;self.sender=sender or self._send;self.buckets=buckets or _BUCKETS;self.sleep=sleep
        self.last_error='';self.last_success=None;self._guards={}
        with self.db() as db:db.execute('CREATE TABLE IF NOT EXISTS quota(day TEXT, category TEXT, requests INTEGER, PRIMARY KEY(day,category))')
    def db(self):
        from contextlib import closing
        # Callers explicitly commit; closing also releases Windows handles.
        return closing(sqlite3.connect(self.path,timeout=20))
    def reserve(self,category):
        day=datetime.now(IST).date().isoformat()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT requests FROM quota WHERE day=? AND category=?',(day,category)).fetchone();n=row[0] if row else 0
            used=db.execute("SELECT COALESCE(SUM(requests),0) FROM quota WHERE day=? AND category IN ('data','chain')",(day,)).fetchone()[0]
            if category in ('data','chain') and used>=100000:raise DataError('Daily data quota reached; retry next IST day')
            db.execute('INSERT INTO quota VALUES(?,?,?) ON CONFLICT(day,category) DO UPDATE SET requests=excluded.requests',(day,category,n+1));db.commit()
    def status(self):
        day=datetime.now(IST).date().isoformat()
        with self.db() as db:counts=dict(db.execute('SELECT category,requests FROM quota WHERE day=?',(day,)))
        return dict(day=day,requests=counts,data_limit=100000,data_requests=counts.get('data',0)+counts.get('chain',0),quota_warning=counts.get('data',0)+counts.get('chain',0)>=80000,
                    quota_scope='This installation only; other applications using this account are not counted',last_error=self.last_error,last_success=self.last_success)
    @staticmethod
    def _send(method,path,payload,headers):
        return Transport.send_to('live', method, path, payload, headers)

    @staticmethod
    def send_to(environment,method,path,payload,headers):
        origins = {'sandbox': 'https://sandbox.dhan.co/v2', 'live': 'https://api.dhan.co/v2'}
        sandbox_identity = environment == 'sandbox' and (method, path) == SANDBOX_IDENTITY_READ
        if environment not in origins or ((method,path) not in ALLOWED and not sandbox_identity):
            raise ReadOnlyViolation('Blocked Dhan destination or operation')
        req=Request(origins[environment]+path,data=json.dumps(payload).encode() if payload is not None else None,headers=headers,method=method)
        with build_opener(NoRedirect(),SoonAgain()).open(req,timeout=patience() or 10) as response:
            raw=response.read(20_000_001)
        if len(raw)>20_000_000:raise DataError('Oversized Dhan response')
        if not raw.strip():raise DataError('Empty Dhan response', code='EMPTY_RESPONSE')
        try:return json.loads(raw)
        except (ValueError,UnicodeError):raise DataError('Dhan response is not valid JSON', code='INVALID_JSON') from None
    def request(self,method,path,payload=None):
        # Before credentials, quota, sleep, network or payload interpretation.
        if (method,path) not in self.allowed:raise ReadOnlyViolation('Blocked non-allow-listed Dhan operation')
        category=self.allowed[(method,path)]
        client,token=self.credentials()
        if not client or not token:raise DataError('Dhan credentials missing; configure locally')
        headers={'Content-Type':'application/json','Accept':'application/json','access-token':token,'client-id':str(client)}
        guard=self._guards.setdefault(category,Guard())
        if self.pause_after:
            paused=guard.waiting(token)
            if paused:
                message,code,http_status=paused
                self.last_error=message;raise DataError(message,code=code,http_status=http_status)
        attempts=1 if self.pause_after and guard.failures>=self.pause_after else 2 if patience() else 4
        gate=self.buckets[category]
        for attempt in range(attempts):
            gate.acquire();self.reserve(category);began=time.monotonic()
            try:
                try:obj=self.sender(method,path,payload,headers)
                finally:
                    if time.monotonic()-began>=8:log.info('Dhan took %.0f s for %s',time.monotonic()-began,path)
                if not isinstance(obj,dict) or not obj:raise DataError('Empty or invalid Dhan response',code='EMPTY_RESPONSE')
                if str(obj.get('status','')).lower() in ('failure','error') or obj.get('errorCode') or obj.get('errorMessage') or obj.get('errorType'):
                    code=provider_code(obj) or 'DATA_ERROR'
                    if code in ('805','DH-805','429'):raise HTTPError('',429,'rate limit',{},None)
                    raise DataError('Dhan rejected request; check token, subscription and instrument mapping',code=code)
                guard.worked();gate.answered();self.last_error='';self.last_success=datetime.now(IST).isoformat();return obj
            except HTTPError as exc:
                try:
                    upstream_code = http_provider_code(exc)
                    no_plan = missing_plan(exc)
                finally:
                    exc.close()
                if exc.code in (401,403):
                    self.last_error=('Dhan reports no active Data API plan for this account; subscribe under Data APIs in Dhan Web' if no_plan
                                     else 'Authentication/entitlement rejected; check token and Data API plan')
                    guard.failed(self.pause_after,self.pause_seconds['AUTH_REJECTED'],self.last_error,'AUTH_REJECTED',exc.code)
                    raise DataError(self.last_error,code='AUTH_REJECTED',http_status=exc.code) from None
                retry=exc.code==429 or 500<=exc.code<600
                message=f'Dhan HTTP {exc.code}; no response body or credentials logged'
                error_code=upstream_code or f'HTTP_{exc.code}'
                http_status=exc.code
                header=exc.headers.get('Retry-After','') if exc.headers else ''
                try:
                    delay=max(0,float(header))
                except (TypeError,ValueError):
                    try:delay=max(0,parsedate_to_datetime(header).timestamp()-time.time())
                    except (ValueError,TypeError,OverflowError):delay=0
                # A very long server cooldown terminates the operation so a worker
                # never blocks indefinitely or retries earlier than requested.
                if not math.isfinite(delay) or delay>120:retry=False
                if exc.code==429 and gate.refused(delay if math.isfinite(delay) else 0.) is True:log.info('Dhan: too many requests (%s); all of them wait, then go on at %.1f a second',path,gate.speed)
            except (URLError,TimeoutError,OSError):retry=True;message='Dhan connection timeout/unavailable';delay=0;error_code='CONNECTION_UNAVAILABLE';http_status=None
            except DataError as exc:self.last_error=str(exc);raise
            if not retry or attempt==attempts-1:
                if retry:guard.failed(self.pause_after,20.,message,error_code,http_status)
                self.last_error=message;raise DataError(message,code=error_code,http_status=http_status) from None
            self.sleep(max(delay,min(8,2**attempt)+random.uniform(0,.25)))
