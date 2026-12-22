"""Pinned sandbox then live read-only Dhan probes. Credentials never leave their origin."""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
from http.client import HTTPException
import os
from urllib.request import Request, build_opener

from insights.brokers.dhan import DhanReadOnly
from insights.config import IST
from insights.data_layer.history import validate
from insights.data_layer.transport import ALLOWED, SANDBOX_IDENTITY_READ, DataError, NoRedirect, ReadOnlyViolation, Transport
from insights.nifty500 import constituents
from insights.phase0_check import CashSampleUnavailable, run as history_matrix

READS = frozenset({('GET','/profile'),('POST','/charts/historical'),('POST','/charts/intraday'),
                   ('POST','/optionchain'),('POST','/optionchain/expirylist')})
INDICES = (('Nifty 100','ind_nifty100list.csv',100),('Nifty Midcap 150','ind_niftymidcap150list.csv',150),
           ('Nifty Smallcap 250','ind_niftysmallcap250list.csv',250))


class ProbeTransport(Transport):
    pause_after = None       # Every acceptance check must reach Dhan itself.

    def __init__(self,folder,credentials,environment):
        if environment not in ('sandbox','live'):
            raise ValueError('Unknown Dhan environment')
        self.environment=environment
        self.allowed = {operation: ALLOWED[operation] for operation in READS}
        if environment == 'sandbox':
            self.allowed[SANDBOX_IDENTITY_READ] = 'profile'
        self.sent=Counter()
        self.profile_error = None
        self.profile_identity_mismatch = False
        super().__init__(folder,lambda:credentials,sender=self.send_probe)

    def request(self, method, path, payload=None):
        if self.environment == 'live' and (method, path) == ('GET','/profile'):
            self.profile_error = None
            self.profile_identity_mismatch = False
        try:
            raw = super().request(method, path, payload)
            if self.environment == 'live' and (method, path) == ('GET', '/profile'):
                client, _ = self.credentials()
                self.profile_identity_mismatch = profile_identity(response_data(raw), client) == 'MISMATCH'
                if self.profile_identity_mismatch:
                    raise DataError('Live profile does not match configured client ID')
            return raw
        except DataError as exc:
            if (method, path) == ('GET', '/profile'):
                self.profile_error = (exc.code, exc.http_status)
            raise

    def send_to(self, environment, method, path, payload, headers):
        if environment != self.environment or (method, path) not in self.allowed:
            raise ReadOnlyViolation('Phase 5 destination or operation blocked')
        return super().send_to(environment, method, path, payload, headers)

    def send_probe(self,method,path,payload,headers):
        if (method,path) not in self.allowed:
            raise ReadOnlyViolation('Phase 5 operation blocked')
        if sum(self.sent.values())>=400:
            raise DataError('Phase 5 request budget exhausted')
        self.sent[path]+=1
        return self.send_to(self.environment,method,path,payload,headers)


def read_constituent_csv(url):
    req=Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'text/csv,*/*'})
    with build_opener(NoRedirect()).open(req,timeout=15) as response:
        data=response.read(512001)
    if len(data)>512000:
        raise ValueError('Constituent response exceeds limit')
    return data

def representative(broker,title,file,count):
    attempts=[]
    for base in ('https://nsearchives.nseindia.com/content/indices/', 'https://www.niftyindices.com/IndexConstituent/'):
        url=base+file
        try:
            data=read_constituent_csv(url)
            rows=constituents(data.decode('utf-8-sig'), count, title)
            members={r['isin']:r['ticker'] for r in rows if r['series']=='EQ' and not r['dummy']}
            if len(members)<max(1,count-5):
                raise ValueError('Incomplete EQ membership')
        except (OSError, HTTPException, DataError) as exc:
            code=getattr(exc,'code',None)
            attempts.append(dict(url=url,status=f'HTTP_{code}' if isinstance(code,int) else 'SOURCE_UNAVAILABLE'))
        except ValueError:
            attempts.append(dict(url=url,status='INVALID_CONSTITUENT_FILE'))
        else:
            attempts.append(dict(url=url,status='VALIDATED',members=len(members)))
            break
    else:
        raise CashSampleUnavailable('CONSTITUENT_SOURCES_UNAVAILABLE',attempts)
    matches={}
    for item in broker.longterm_instruments():
        isin=item.get('isin')
        if item.get('kind')=='stock' and item.get('segment')=='NSE_EQ' and str(item.get('id','')).isdigit() and isin in members:
            matches.setdefault(isin,[]).append(item)
    unique=sorted((members[k],k,items[0]) for k,items in matches.items() if len(items)==1)
    if not unique:
        raise CashSampleUnavailable('NO_UNIQUE_NSE_EQ_ISIN_MATCH',attempts)
    ticker,_,item=unique[0]
    return dict(item,ticker=ticker,membership=title,membership_url=url,source_attempts=attempts,
                membership_sha256=sha256(data).hexdigest(),membership_checked=datetime.now(IST).date().isoformat())


def cap_samples(broker):
    for title,file,count in INDICES:
        yield title,lambda t=title,f=file,n=count:representative(broker,t,f,n)


NEXT_ACTION = {
    'CREDENTIALS_MISSING': 'Set both sandbox variables in the installed application .env and rerun --broker.',
    'AUTH_OR_ACCESS_REJECTED': 'Check the sandbox client ID and token in Dhan DevPortal, then rerun --broker.',
    'CLIENT_ID_MISMATCH': 'Use a client ID and token issued for the same sandbox account.',
    'IDENTITY_UNVERIFIED': 'Ask Dhan DevPortal support which authenticated read returns your sandbox client ID.',
    'CAPABILITY_UNAVAILABLE': 'Check sandbox historical-data access with Dhan using the endpoint and safe code in this report.',
    'RATE_LIMITED': 'Wait for the broker cooldown before running --broker again.',
    'SERVICE_UNAVAILABLE': 'Retry --broker after connectivity or Dhan service recovers.',
    'INVALID_RESPONSE': 'Check the endpoint and code in the report with Dhan. A valid response is required.',
    'REQUEST_REJECTED': 'Check the indicated endpoint and safe broker code with Dhan.',
    'INVALID_HISTORY': 'Dhan returned incomplete or inconsistent chart fields. Review the history stage before retrying.',
    'EMPTY_HISTORY': 'Dhan returned empty arrays for the seven-day sample. Check chart availability for this environment.',
    'NO_COMPLETED_HISTORY': 'The sample contained only forming candles. Retry after a five-minute candle closes.',
    'OUTSIDE_REQUESTED_WINDOW': 'Every completed candle predates the requested week. Review the requested and returned dates.',
    'FUTURE_HISTORY': 'The response included a candle opening after the request clock. Check the returned timestamps with Dhan.',
}


def problem(reason, code=None, http_status=None):
    detail = dict(status='BLOCKED', reason=reason, next_action=NEXT_ACTION[reason])
    if code:
        detail['code'] = code
    if isinstance(http_status, int) and 100 <= http_status <= 599:
        detail['http_status'] = http_status
    return detail


def request_reason(code):
    if code in ('AUTH_REJECTED', 'HTTP_401', 'HTTP_403', 'DH-901', '807', '808', '809', '810'):
        reason = 'AUTH_OR_ACCESS_REJECTED'
    elif code in ('HTTP_404', 'HTTP_405', 'HTTP_501', 'DH-902', '806'):
        reason = 'CAPABILITY_UNAVAILABLE'
    elif code in ('HTTP_429', 'DH-904', '805'):
        reason = 'RATE_LIMITED'
    elif code == 'CONNECTION_UNAVAILABLE' or code.startswith('HTTP_5'):
        reason = 'SERVICE_UNAVAILABLE'
    elif code in ('EMPTY_RESPONSE', 'INVALID_JSON'):
        reason = 'INVALID_RESPONSE'
    else:
        reason = 'REQUEST_REJECTED'
    return reason


def request_problem(exc):
    return problem(request_reason(exc.code), exc.code, exc.http_status)


def response_data(raw):
    return raw.get('data', raw) if isinstance(raw, dict) else None


def profile_identity(data, client):
    value = data.get('dhanClientId') if isinstance(data, dict) else None
    if value is None or value == '':
        return 'UNVERIFIED'
    return 'VERIFIED' if str(value) == str(client) else 'MISMATCH'


def history_probe(wire, asof):
    """Uncached NIFTY 5m read. Both environments use exactly the same IST clock."""
    if asof.tzinfo is None or asof.utcoffset() is None:
        raise ValueError('History comparison requires a timezone-aware clock')
    end = asof.astimezone(IST).replace(microsecond=0)
    start = end - timedelta(days=7)
    window = dict(from_ist=start.isoformat(), to_ist=end.isoformat())
    payload = dict(securityId='13', exchangeSegment='IDX_I', instrument='INDEX', interval='5', oi=False,
                   fromDate=start.strftime('%Y-%m-%d %H:%M:%S'), toDate=end.strftime('%Y-%m-%d %H:%M:%S'))
    try:
        raw = response_data(wire.request('POST', '/charts/intraday', payload))
    except DataError as exc:
        return dict(request_problem(exc), window=window)
    if isinstance(raw, dict) and all(raw.get(k) == [] for k in ('timestamp','open','high','low','close','volume')):
        return dict(problem('EMPTY_HISTORY'), window=window)
    try:
        data, quality = validate(raw, 5, end)
    except (DataError, ValueError, OverflowError, TypeError):
        return dict(problem('INVALID_HISTORY'), window=window)
    # The history validator removes forming candles. An opening time after the
    # request clock is a different anomaly and cannot authorize a live comparison.
    if any(float(ts) > asof.timestamp() for ts in raw['timestamp']):
        return dict(problem('FUTURE_HISTORY'), window=window)
    times = data['timestamp']
    first_epoch = start.timestamp()
    in_window = sum(t >= first_epoch for t in times)
    window.update(completed_rows=len(times), in_window_rows=in_window,
                  first_completed_ist=datetime.fromtimestamp(times[0], IST).isoformat() if times else None,
                  last_completed_ist=datetime.fromtimestamp(times[-1], IST).isoformat() if times else None)
    if not times:
        return dict(problem('NO_COMPLETED_HISTORY'), window=window, quality=quality)
    if not in_window:
        return dict(problem('OUTSIDE_REQUESTED_WINDOW'), window=window, quality=quality)
    return dict(status='PASS', rows=in_window, sample='NIFTY index 5m', quality=quality, window=window)


def read_sandbox(wire, now):
    client, _ = wire.credentials()
    result = dict(status='BLOCKED', environment='sandbox', entitlement='NOT_REPORTED',
                  identity=dict(status='UNVERIFIED'), history=dict(status='NOT_RUN'), live_permitted=False)

    def blocked(stage, details):
        result[stage] = dict(result.get(stage, {}), **details)
        result.update(stage=stage, **details)
        return result

    try:
        profile = response_data(wire.request('GET', '/profile'))
    except DataError as exc:
        failure = request_problem(exc)
        if failure['reason'] != 'CAPABILITY_UNAVAILABLE':
            return blocked('profile', failure)
        result['profile'] = failure
    else:
        if not isinstance(profile, dict):
            return blocked('profile', problem('INVALID_RESPONSE'))
        plan = str(profile.get('dataPlan', '')).strip().lower()
        if plan:
            result['entitlement'] = {'active':'ACTIVE','inactive':'INACTIVE','deactive':'INACTIVE'}.get(plan,'UNRECOGNIZED')
        identity = profile_identity(profile, client)
        result['identity'] = dict(status=identity, endpoint='/profile')
        if identity == 'MISMATCH':
            return blocked('profile', problem('CLIENT_ID_MISMATCH'))
        result['profile'] = dict(status='RECEIVED', entitlement=result['entitlement'])

    history = history_probe(wire, now)
    result['history'] = history
    if history['status'] == 'PASS':
        result.update(history, live_permitted=True)
        return result
    if history['reason'] == 'OUTSIDE_REQUESTED_WINDOW' and result['identity']['status'] == 'VERIFIED':
        result['live_comparison_available'] = True
        history['next_action'] = 'Run PHASE5_CHECK.bat --compare-live to test the same week on the live read-only connection.'
    if history['reason'] != 'CAPABILITY_UNAVAILABLE':
        return blocked('history', history)

    # A sandbox may omit chart access. Verify the configured sandbox identity
    # before testing live with an independently configured token. Never record balances.
    if result['identity']['status'] != 'VERIFIED':
        try:
            identity = profile_identity(response_data(wire.request(*SANDBOX_IDENTITY_READ)), client)
        except DataError as exc:
            result['identity'] = dict(endpoint='/fundlimit')
            failure = request_problem(exc)
            if failure['reason'] == 'CAPABILITY_UNAVAILABLE':
                failure['next_action'] = NEXT_ACTION['IDENTITY_UNVERIFIED']
            return blocked('identity', failure)
        result['identity'] = dict(status=identity, endpoint='/fundlimit')
        if identity != 'VERIFIED':
            return blocked('identity', problem('CLIENT_ID_MISMATCH' if identity == 'MISMATCH' else 'IDENTITY_UNVERIFIED'))
    result['live_permitted'] = True
    return blocked('history', history)


def live_profile_issue(wire, profile, previous_attempts=0):
    attempts = wire.sent.get('/profile', 0) - previous_attempts
    details = dict(status='BLOCKED', stage='profile', profile_request_attempts=attempts)
    if not attempts:
        if profile.get('local_reason') == 'LOCAL_TOKEN_EXPIRED':
            reason = 'LIVE_TOKEN_EXPIRED_LOCALLY'
            action = 'Check the PC clock. If correct, generate a fresh live token in Dhan Web, update DHAN_ACCESS_TOKEN in the reported source, and rerun.'
            if profile.get('token_expiry_ist'):
                details['token_expiry_ist'] = profile['token_expiry_ist']
        else:
            reason = 'LIVE_PROFILE_NOT_SENT'
            action = 'Check the installed live settings and local data-health status, then rerun. No live profile request was sent.'
    elif wire.profile_identity_mismatch:
        reason, action = 'LIVE_CLIENT_ID_MISMATCH', 'Use a client ID and token issued for the same live Dhan account.'
    elif wire.profile_error is not None:
        code, http_status = wire.profile_error
        details['code'] = code
        if http_status is not None:
            details['http_status'] = http_status
        reason, action = {
            'AUTH_OR_ACCESS_REJECTED': ('LIVE_AUTH_OR_ACCESS_REJECTED','Check the live client ID, token validity and API access in Dhan Web.'),
            'RATE_LIMITED': ('LIVE_PROFILE_RATE_LIMITED','Allow the broker cooldown to finish before rerunning the check.'),
            'SERVICE_UNAVAILABLE': ('LIVE_PROFILE_SERVICE_UNAVAILABLE','Retry after connectivity or the live Dhan service recovers.'),
        }.get(request_reason(code), ('LIVE_PROFILE_REQUEST_FAILED','Use the reported live profile code to check the failed request with Dhan.'))
    elif profile.get('status') == 'DATA PLAN INACTIVE' and str(profile.get('data_plan','')).strip().lower() in ('inactive','deactive'):
        reason, action = 'LIVE_DATA_PLAN_INACTIVE', 'The live profile reported inactive data access. Check the Data API subscription status in Dhan Web.'
    else:
        reason, action = 'LIVE_PROFILE_RESPONSE_UNVERIFIED', 'The live profile response did not establish an active data plan. Check the account status in Dhan Web.'
    return dict(details, reason=reason, next_action=action)


def history_attempts(wire):
    return sum(wire.sent.get(path, 0) for path in ('/charts/historical', '/charts/intraday'))


def run_broker(root, checkpoint, *, environ=None, factory=ProbeTransport, sandbox=read_sandbox,
               live=history_matrix, compare_live=False):
    env=os.environ if environ is None else environ
    stages={'sandbox':dict(stage='credentials', **problem('CREDENTIALS_MISSING')),
            'live':dict(status='NOT_RUN',reason='Sandbox prerequisite incomplete')}
    def save():
        checkpoint(dict(stages))
    save()
    sandbox_client = (env.get('DHAN_SANDBOX_CLIENT_ID') or '').strip()
    sandbox_token = (env.get('DHAN_SANDBOX_ACCESS_TOKEN') or '').strip()
    creds = (sandbox_client, sandbox_token)
    if not all(creds):
        return stages
    wire=factory(root/'phase5_sandbox',creds,'sandbox')
    asof = datetime.now(IST)
    try:
        stages['sandbox']=sandbox(wire,asof)
    except (DataError,ValueError,KeyError,TypeError,OSError) as exc:
        detail=request_problem(exc) if isinstance(exc,DataError) else problem('INVALID_RESPONSE')
        stages['sandbox']=dict(stage='sandbox', **detail)
    sandbox_result = stages['sandbox']
    if compare_live and sandbox_result.get('live_comparison_available'):
        sandbox_result['live_permitted'] = True
        sandbox_result['continuation'] = 'INDEPENDENT_LIVE_COMPARISON'
        sandbox_result['next_action'] = 'Read components.live for the independent result for the same requested dates.'
        sandbox_result['history']['next_action'] = sandbox_result['next_action']
    sandbox_result['requests_by_path']=dict(wire.sent)
    save()
    if not stages['sandbox'].get('live_permitted', False):
        return stages
    creds = ((env.get('DHAN_CLIENT_ID') or '').strip(), (env.get('DHAN_ACCESS_TOKEN') or '').strip())
    if not all(creds):
        stages['live']=dict(status='BLOCKED',stage='credentials',reason='LIVE_CREDENTIALS_MISSING',
                            next_action='Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN locally in the installed .env.')
        save()
        return stages
    if creds[1] == sandbox_token:
        stages['live']=dict(status='BLOCKED',stage='credentials',reason='TOKEN_REUSED_ACROSS_ENVIRONMENTS',
                            next_action='Use the token from Dhan Web for live and the token from DevPortal for sandbox.')
        save()
        return stages
    # Use the installation's live quota and resumable candle cache. Sandbox
    # candles and authentication are confined to a different directory.
    print('Sandbox check recorded. Starting the separately authenticated live read-only check.', flush=True)
    wire=factory(root,creds,'live')
    b=DhanReadOnly(*creds,transport=wire,allow_renewal=False)
    entry = {}
    stages['live'] = entry

    def record(**values):
        entry.update(values, requests_by_path=dict(wire.sent), history_network_attempts=history_attempts(wire))
        save()

    try:
        if compare_live:
            profile = b.check_profile()
            entry['profile'] = profile.get('status')
            if entry['profile'] != 'VERIFIED RESPONSE' or str(profile.get('data_plan','')).strip().lower() != 'active':
                record(**live_profile_issue(wire, profile))
                return stages
            comparison = history_probe(wire, asof)
            entry['history_comparison'] = comparison
            if comparison['status'] != 'PASS':
                if comparison['reason'] in ('AUTH_OR_ACCESS_REJECTED','CAPABILITY_UNAVAILABLE'):
                    comparison['next_action'] = 'Check the live token and live historical data access in Dhan Web.'
                public = {k:comparison[k] for k in ('status','reason','code','http_status','next_action') if k in comparison}
                record(stage='history_comparison', **public)
                return stages
            record(status='RUNNING', stage='matrix')
            print('Live comparison passed. Checking the wider read-only history matrix.', flush=True)
        before_matrix = history_attempts(wire)
        previous_profiles = wire.sent.get('/profile', 0)
        report = live(True, broker=b, cash_samples=cap_samples)
        attempts = history_attempts(wire) - before_matrix
        checks = report['checks']
        counts = Counter(c['status'] for c in checks)
        entry.update(status='PASS' if report.get('smoke_checks_passed') and attempts else 'BLOCKED',
                     stage='matrix', checked_at=report['checked_at'], profile=report.get('profile',{}).get('status',entry.get('profile')),
                     checks=checks, matrix_counts={key:counts[key] for key in ('PASS','REVIEW','UNAVAILABLE')},
                     matrix_history_network_attempts=attempts, source_status=report['status'],
                     quota=wire.status()['requests'], scope='Read-only smoke matrix. May include completed locally cached partitions.')
        if entry['status'] == 'BLOCKED':
            if entry['profile'] != 'VERIFIED RESPONSE':
                entry.update(live_profile_issue(wire, report.get('profile',{}), previous_profiles))
            else:
                entry.update(reason='LIVE_MATRIX_INCOMPLETE',
                             next_action='Review source_status, matrix_history_network_attempts and individual checks in components.live.')
    except (DataError,ValueError,KeyError,TypeError,OSError) as exc:
        entry.update(status='BLOCKED', stage='matrix', reason='LIVE_MATRIX_ERROR',
                     next_action='Review the live code and request counts before rerunning the same check.',
                     code=exc.code if isinstance(exc,DataError) else 'INVALID_RESPONSE')
    record()
    return stages
