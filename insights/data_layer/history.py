"""Resumable SQLite history chunks with quarantined invalid responses.

SQLite is already shipped by Python; transactions make chunk completion atomic on
Windows. Cached market data contains no credentials. Prices remain AS_REPORTED:
corporate-action adjustments and exchange calendars require independent evidence.
"""
import hashlib,json,math,time,threading
from datetime import datetime,timedelta
import pandas as pd
from insights.config import IST
from insights.alpha.sessions import daily_close_minute
from insights.exchange_calendar import session_kind
from .transport import DataError

COLS=('open','high','low','close','volume')
def closed_start_limit(period, now, segment=None):
    # Upper bound on a completed candle's opening timestamp, inclusive.
    if now.tzinfo is None or now.utcoffset() is None:
        raise DataError('History validation requires a timezone-aware clock')
    local = pd.Timestamp(now).tz_convert(IST)
    if period == 1440:
        completed = local.hour*60 + local.minute >= daily_close_minute(segment,local.date())
        end = local.normalize() + pd.Timedelta(days=int(completed))
        return end.timestamp() - .000001
    return (local - pd.Timedelta(minutes=period)).timestamp()


def validate(raw,period,now,segment=None):
    limit = closed_start_limit(period, now, segment)
    if not isinstance(raw,dict):raise DataError('History data object missing')
    keys=list(COLS)+['timestamp']
    if not all(isinstance(raw.get(k),list) for k in keys):raise DataError('History arrays missing')
    n=len(raw['timestamp'])
    if not n or any(len(raw[k])!=n for k in keys):raise DataError('Empty or unequal history arrays')
    if 'open_interest' in raw and (not isinstance(raw['open_interest'],list) or len(raw['open_interest'])!=n):raise DataError('Missing or unequal OI array')
    rows={};duplicate=0;forming=0;zero=0;gaps=0
    for i in range(n):
        try:
            t=float(raw['timestamp'][i]);v=[float(raw[k][i]) for k in COLS]
            if not all(math.isfinite(x) for x in [t]+v) or t<=0:raise ValueError()
            stamp=pd.Timestamp(t,unit='s',tz='UTC').tz_convert(IST)
            o,h,l,c,vol=v
            if min(o,h,l,c)<=0 or vol<0 or h<max(o,l,c) or l>min(o,h,c):raise ValueError()
            oi=float(raw['open_interest'][i]) if 'open_interest' in raw else None
            if oi is not None and (not math.isfinite(oi) or oi<0):raise ValueError()
        except (ValueError,TypeError,OverflowError):raise DataError('Invalid timestamp/OHLCV/OI; response quarantined') from None
        if t > limit:forming+=1;continue
        row=v+([oi] if oi is not None else [])
        if t in rows:
            if rows[t]!=row:raise DataError('Conflicting duplicate candles; response quarantined')
            duplicate+=1
            continue
        rows[t]=row;zero+=int(vol==0)
    times=sorted(rows)
    for a,b in zip(times,times[1:]):
        aa=pd.Timestamp(a,unit='s',tz='UTC').tz_convert(IST);bb=pd.Timestamp(b,unit='s',tz='UTC').tz_convert(IST)
        if period<1440 and aa.date()==bb.date() and b-a>period*60:gaps+=1
    result={k:[] for k in COLS};result['timestamp']=times
    if 'open_interest' in raw:result['open_interest']=[]
    for t in times:
        for k,v in zip(list(COLS)+(['open_interest'] if 'open_interest' in raw else []),rows[t]):result[k].append(v)
    return result,dict(valid=len(times),identical_duplicates=duplicate,forming_removed=forming,zero_volume=zero,within_day_gaps=gaps,
                       adjustment_status='UNVERIFIED — AS REPORTED BY DHAN',calendar_status='Regular-session checks only; special sessions unverified')

def chunk_key(path, payload, month, late_daily_close=False):
    """Identity of one stored calendar-month partition. Offline readers share this exact rule."""
    identity={k:v for k,v in payload.items() if k not in ('fromDate','toDate')}
    identity.update(path=path,month=month)
    if late_daily_close:
        identity['daily_close_rule'] = 'NSE_1545'
    return hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()


def has_newest(cache, fetched, period, cutoff, clock):
    """Is the newest finished candle in the saved ones already? Then nothing new can be had before the next one closes. Until 1 January 2027 every request with
    a later clock downloaded the running month again, hourly and daily candles too. `cutoff`: when the newest finished candle closed (daily: its day)."""
    times=cache['data']['timestamp']
    if not times:return False
    if period==1440:return cache.get('closed_cutoff')==cutoff and 0<=clock-fetched<1800      # the same finished days: every half hour is enough for a correction
    # Dhan can still correct a candle in the first seconds after its close: only candles read later than that are final.
    return times[-1]>=cutoff-60*period and fetched>=cutoff+20 and clock-fetched<60*period+60


class _Rebased(Exception):
    """The provider now reports this instrument's past prices on a different basis."""


def price_ratio(old, new, since):
    """Median close ratio on candles both responses contain, or None without an overlap."""
    fresh=dict(zip(new['timestamp'],new['close']))
    ratios=sorted(fresh[t]/c for t,c in zip(old['timestamp'],old['close']) if t>=since and t in fresh)
    return ratios[len(ratios)//2] if ratios else None


def checked_since(stop, now):
    """Earliest check that is still good enough for a past month ending at stop.

    Past months are compared with the provider once a day to notice corrections. A
    plain 24-hour limit made hundreds of months expire together in the middle of the
    next morning's scans. While the market is open, a check made since the previous
    session opened is enough. The latest past month must always be checked the same
    day: if its prices have moved to a new basis, every month is downloaded again.
    """
    day=now.normalize()
    if stop>=day.replace(day=1):return day.timestamp()
    if not 555<=now.hour*60+now.minute<930:return now.timestamp()-86400
    before=day-pd.Timedelta(days=1)
    for _ in range(15):
        if session_kind(before.date())=='REGULAR':break
        before-=pd.Timedelta(days=1)
    return min(now.timestamp()-86400,(before+pd.Timedelta(hours=9,minutes=15)).timestamp())


def session_expected(start, stop, period, limit):
    """Whether a regular session between start and stop already has a completed candle."""
    day=start.normalize()
    while day<stop:
        opened=day if period==1440 else day+pd.Timedelta(hours=9,minutes=15)
        if opened<stop and opened.timestamp()<=limit and session_kind(day.date())=='REGULAR':return True
        day+=pd.Timedelta(days=1)
    return False


class HistoryStore:
    def __init__(self,transport):
        self.transport=transport;self.lock=threading.Lock();self.last_quality={};self._rechecked={};self._busy={}
        with transport.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS history_chunks(key TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS quarantine(id INTEGER PRIMARY KEY, at TEXT, reason TEXT, request_key TEXT, payload TEXT);
            CREATE TABLE IF NOT EXISTS data_quality(key TEXT PRIMARY KEY, at TEXT, report TEXT);''');db.commit()
    def _one(self,path,payload):
        """The lock of one series (instrument and interval): the same candles are downloaded once, and another chart does not wait for them. Until
        1 January 2027 one lock served all: a chart that was clicked waited up to 55 seconds behind the scans, and one slow answer held everything."""
        name=chunk_key(path,payload,'')
        with self.lock:
            if len(self._busy)>5000:self._busy={k:v for k,v in self._busy.items() if v.locked()}
            return self._busy.setdefault(name,threading.Lock())
    def fetch(self,path,payload,now=None):
        """Validated history on one price basis.

        Dhan re-bases past candles after a split or bonus. Months cached before that
        day would otherwise sit next to adjusted ones and look like a market crash.
        """
        now=now or datetime.now(IST)
        try:return self._fetch(path,payload,now)
        except _Rebased:pass
        self._rechecked[chunk_key(path,payload,'')]=pd.Timestamp(now).tz_convert(IST).date()
        return self._fetch(path,payload,now,refresh=True)

    def _download(self,path,request,period,now,segment,has_oi,key):
        """One validated month. A month without a single candle comes back empty and marked no_data."""
        try:
            response=self.transport.request('POST',path,request)
            raw=response.get('data',response)
        except DataError as exc:
            if exc.code!='DH-907':raise          # Dhan's answer for "no data present".
            raw=None
        if raw is None or isinstance(raw,dict) and all(raw.get(k)==[] for k in (*COLS,'timestamp')):
            names=(*COLS,'timestamp',*(('open_interest',) if has_oi else ()))
            return {k:[] for k in names},dict(valid=0,identical_duplicates=0,forming_removed=0,zero_volume=0,within_day_gaps=0,no_data=True,
                adjustment_status='UNVERIFIED — AS REPORTED BY DHAN',calendar_status='No candle reported for this month')
        try:
            raw,quality=validate(raw,period,now,segment)
            if has_oi and 'open_interest' not in raw:raise DataError('Requested OI unavailable')
        except DataError as exc:
            with self.transport.db() as db:
                db.execute('INSERT INTO quarantine(at,reason,request_key,payload) VALUES(?,?,?,?)',(now.isoformat(),str(exc),key,json.dumps({'response_sha256':hashlib.sha256(json.dumps(raw,default=str).encode()).hexdigest(),'array_lengths':{k:len(v) for k,v in raw.items() if isinstance(v,list)}}) if isinstance(raw,dict) else '{}' ));db.commit()
            self.last_quality=dict(status='QUARANTINED',reason=str(exc));raise
        return raw,quality

    def _save(self,key,saved,now):
        with self.transport.db() as db:
            db.execute('INSERT OR REPLACE INTO history_chunks VALUES(?,?,?)',(key,json.dumps(saved),time.time()))
            db.execute('INSERT OR REPLACE INTO data_quality VALUES(?,?,?)',(key,now.isoformat(),json.dumps(saved['quality'])));db.commit()

    def _joined_wrongly(self,path,payload,now,rows,fetched):
        # Options can legitimately gap this far overnight; cash and futures rarely do.
        if payload.get('instrument') in ('OPTIDX','OPTSTK'):return False
        if self._rechecked.get(chunk_key(path,payload,''))==now.date():return False
        times=sorted(rows)
        return any(abs(fetched[b]-fetched[a])>600 and abs(rows[b][0]/rows[a][3]-1)>.2 for a,b in zip(times,times[1:]))

    def _fetch(self,path,payload,now,refresh=False):
        period=int(payload.get('interval',1440))
        if period not in (1,5,15,25,60,1440):raise DataError('Unsupported Dhan interval')
        segment = payload.get('exchangeSegment')
        limit = closed_start_limit(period, now, segment)
        now = pd.Timestamp(now).tz_convert(IST)
        start=pd.Timestamp(payload['fromDate']);end=pd.Timestamp(payload['toDate'])
        start=start.tz_localize(IST) if start.tzinfo is None else start.tz_convert(IST)
        end=end.tz_localize(IST) if end.tzinfo is None else end.tz_convert(IST)
        if start>=end or end-start>pd.Timedelta(days=365*30):raise DataError('Invalid history date range')
        # Stable calendar-month partitions: <=31 days, safely below the documented
        # intraday 90-day ceiling. A restart reuses already committed partitions.
        cursor=start.normalize().replace(day=1);all_rows={};fetched={};has_oi=bool(payload.get('oi'));reports=[];blank=[];unsaved=[]
        anchor=pd.Timestamp(now).normalize()+pd.Timedelta(hours=9,minutes=15)
        cutoff=(anchor+pd.Timedelta(minutes=((pd.Timestamp(now)-anchor).total_seconds()//(period*60))*period)).timestamp() if period<1440 else pd.Timestamp(limit,unit='s',tz='UTC').tz_convert(IST).normalize().timestamp()
        start_epoch, end_epoch = start.timestamp(), end.timestamp()
        with self._one(path,payload):
            while cursor<end:
                stop=cursor+pd.offsets.MonthBegin(1)
                stop=min(stop,end)
                request=dict(payload,fromDate=cursor.strftime('%Y-%m-%d' if period==1440 else '%Y-%m-%d %H:%M:%S'),toDate=stop.strftime('%Y-%m-%d' if period==1440 else '%Y-%m-%d %H:%M:%S'))
                key=chunk_key(path,payload,cursor.strftime('%Y-%m'),period == 1440 and
                              daily_close_minute(segment,(stop-pd.Timedelta(microseconds=1)).date()) != 940)
                with self.transport.db() as db:cached=None if refresh else db.execute('SELECT payload,fetched FROM history_chunks WHERE key=?',(key,)).fetchone()
                received=cached[1] if cached else 0
                cache=json.loads(cached[0]) if cached else None
                # Historical months refresh every day to detect provider corrections.
                covered=cache is not None and pd.Timestamp(cache['until'])>=stop and (stop<now-timedelta(days=2) or cache.get('closed_cutoff',0)>=cutoff)
                clock=pd.Timestamp(time.time(),unit='s',tz='UTC').tz_convert(IST)
                if cache is not None and stop>=now-timedelta(days=2) and has_newest(cache,cached[1],period,cutoff,time.time()):raw=cache['data'];quality=cache['quality']
                elif covered and (cached[1]>=checked_since(stop,clock) if stop<now-timedelta(days=2) else time.time()-cached[1]<45):raw=cache['data'];quality=cache['quality']
                else:
                    if cache and cache['data']['timestamp'] and stop>=now-timedelta(days=2):
                        overlap=pd.Timestamp(cache['data']['timestamp'][-1],unit='s',tz='UTC').tz_convert(IST).normalize()-pd.Timedelta(days=1)
                        request['fromDate']=max(cursor,overlap).strftime('%Y-%m-%d' if period==1440 else '%Y-%m-%d %H:%M:%S')
                    raw,quality=self._download(path,request,period,now,segment,has_oi,key)
                    if quality.get('no_data') and cache and cache['data']['timestamp']:
                        raise DataError('Dhan returned no candles for a month that had them',code='DH-907')
                    if cache and request['fromDate']!=cursor.strftime('%Y-%m-%d' if period==1440 else '%Y-%m-%d %H:%M:%S'):
                        ratio=price_ratio(cache['data'],raw,pd.Timestamp(request['fromDate'],tz=IST).timestamp())
                        if ratio and abs(ratio-1)>.01 and payload.get('instrument') not in ('OPTIDX','OPTSTK'):raise _Rebased()
                        old=cache['data'];merged={t:[old[k][i] for k in list(COLS)+(['open_interest'] if has_oi else [])] for i,t in enumerate(old['timestamp']) if t<pd.Timestamp(request['fromDate'],tz=IST).timestamp()}
                        merged.update({t:[raw[k][i] for k in list(COLS)+(['open_interest'] if has_oi else [])] for i,t in enumerate(raw['timestamp'])})
                        raw={k:[merged[t][j] for t in sorted(merged)] for j,k in enumerate(list(COLS)+(['open_interest'] if has_oi else []))};raw['timestamp']=sorted(merged)
                    elif cache and payload.get('instrument') not in ('OPTIDX','OPTSTK'):
                        ratio=price_ratio(cache['data'],raw,0)
                        if ratio and abs(ratio-1)>.01:raise _Rebased()
                    received=pd.Timestamp(now).timestamp()
                    saved=dict(data=raw,until=stop.isoformat(),quality=quality,closed_cutoff=cutoff)
                    # An empty month is remembered only after the same request has returned real candles.
                    if quality.get('no_data'):unsaved.append((key,saved))
                    else:self._save(key,saved,now)
                if quality.get('no_data'):blank.append((cursor,stop))
                for i,t in enumerate(raw['timestamp']):
                    if start_epoch<=t<end_epoch and t<=limit:fetched[t]=received;all_rows[t]=[raw[k][i] for k in list(COLS)+(['open_interest'] if has_oi else [])]
                reports.append(quality);cursor=cursor+pd.offsets.MonthBegin(1)
        if blank:
            # Fine before a listing, or where no session has finished yet. Anything else is missing data.
            first=min(all_rows) if all_rows else None
            if first is None:raise DataError('Dhan has no candles for this period',code='DH-907')
            # Dhan publishes a day's candle late in the evening: on the first session of a month that month is still empty after the close, which is no hole.
            known=min(limit,now.normalize().timestamp()-1) if period==1440 else limit
            if any(a.timestamp()>first and session_expected(a,b,period,known) for a,b in blank):
                raise DataError('Dhan returned no candles for a month with completed sessions',code='DH-907')
            for key,saved in unsaved:self._save(key,saved,now)
            self.transport.last_error=''
        if not refresh and self._joined_wrongly(path,payload,now,all_rows,fetched):raise _Rebased()
        self.last_quality=dict(status='VALIDATED',chunks=len(reports),reports=reports[-3:],no_data_months=[a.strftime('%Y-%m') for a,_ in blank],adjustment_status='UNVERIFIED',last_bar=pd.Timestamp(max(all_rows),unit='s',tz='UTC').tz_convert(IST).isoformat() if all_rows else None)
        result={k:[all_rows[t][j] for t in sorted(all_rows)] for j,k in enumerate(list(COLS)+(['open_interest'] if has_oi else []))};result['timestamp']=sorted(all_rows)
        return dict(status='success',data=result)
