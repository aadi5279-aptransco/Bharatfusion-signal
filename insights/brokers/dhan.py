"""Read-only DhanHQ v2 SDK adapter. No order APIs or website scraping.

Dhan tokens can only be renewed automatically while active and eligible
(Web-generated tokens). A failed renewal explicitly requires reauthentication.
"""
from __future__ import annotations
import base64,json,os,threading,time,math
from datetime import datetime,timedelta
from datetime import timezone
import pandas as pd
from insights.config import IST,ROOT
from insights.data_layer.transport import Transport,DataError
from insights.data_layer.client import Client
from insights.data_layer.master import Master
from insights.alpha.sessions import daily_close_minute

BrokerUnavailable=DataError

class LocalTokenExpired(BrokerUnavailable):
    """The configured token's expiry has passed according to the local clock."""
    def __init__(self, expiry):
        super().__init__('Dhan token expiry has passed on this PC; check the clock and active token in Dhan Web')
        self.expiry = expiry


def _expires_at(token):
    """JWT exp is a renewal scheduling hint, NOT an authentication check."""
    try:
        segment=token.split('.')[1]
        payload=json.loads(base64.urlsafe_b64decode(segment+'='*(-len(segment)%4)))
        return int(payload['exp'])
    except (IndexError,ValueError,KeyError,TypeError,OverflowError):return None


def _regular_cash_session_bars(frame, item, minutes):
    """Keep completed regular-session cash/index candles on the 09:15 grid.

    NSE/BSE CASH and INDEX spot have a normal 09:15–15:30 IST session.
    This intentionally does NOT filter futures/options, which may have
    different market hours. Unusual special trading sessions require an
    explicitly reviewed calendar, not accidental off-session inclusion.
    Record discarded bars for the read-only diagnostics.
    """
    kind=str(item.get('kind',''))
    segment=str(item.get('segment',''))
    if not (kind in ('index','sector','stock') or segment in
            ('IDX_I','NSE_EQ','BSE_EQ')):
        return frame
    if segment not in ('IDX_I','NSE_EQ','BSE_EQ'):
        return frame
    if minutes<=0 or frame.empty:
        return frame
    # ZoneInfo('Asia/Kolkata') and a fixed +05:30 offset can be mixed
    # by pandas into a generic Index of timezone-aware Timestamps.  Only
    # normalize when *every* timestamp has an explicit timezone; never
    # silently treat naive timestamps as IST or UTC.
    if not isinstance(frame.index,pd.DatetimeIndex):
        if not all(isinstance(value,pd.Timestamp) and value.tzinfo is not None
                   for value in frame.index):
            raise BrokerUnavailable('Cash/index bars require timezone-aware timestamps')
        try:
            converted=pd.to_datetime(frame.index,utc=True).tz_convert(IST)
        except (ValueError,TypeError) as exc:
            raise BrokerUnavailable('Invalid timezone-aware cash/index timestamps') from exc
        frame=frame.copy()
        frame.index=converted
    elif frame.index.tz is None:
        raise BrokerUnavailable('Cash/index bars require timezone-aware timestamps')
    local=frame.index.tz_convert(IST)
    minute_of_day=local.hour*60+local.minute
    open_minute=9*60+15
    close_minute=15*60+30
    valid=((minute_of_day>=open_minute) &
           (minute_of_day+minutes<=close_minute) &
           ((minute_of_day-open_minute)%minutes==0))
    removed=int((~valid).sum())
    clean=frame.loc[valid].copy()
    clean.attrs['out_of_session_discarded']=removed
    clean.attrs['session_check']='CASH/INDEX SPOT 09:15–15:30 IST'
    return clean


class DhanReadOnly:
    name='DHAN'
    def __init__(self,client_id=None,token=None,*,transport=None,allow_renewal=True):
        self.client_id=client_id or os.getenv('DHAN_CLIENT_ID','')
        self._token=token or os.getenv('DHAN_ACCESS_TOKEN','')
        self._client=None
        self._lock=threading.RLock()
        self._option_cache={};self._chain_gates={}
        self._expiry_cache={}
        self._history_cache={}
        self._renewal_error=''
        self._last_ok=None
        self.allow_renewal=allow_renewal
        self.transport=transport or Transport(ROOT,lambda:(self.client_id,self._token))
        self._profile_lock=threading.Lock()
        self._profile={'status':'NOT CHECKED'}
        self._profile_checked=None
        self.master=Master(self.transport)

    def configured(self):return bool(self.client_id and self._token)

    def token_state(self, now=None):
        """When the access token stops working, read from its own expiry field. The token itself is never returned."""
        exp=_expires_at(self._token) if self._token else None
        if exp is None:return {}
        left=exp-(time.time() if now is None else now)
        return dict(expires_at=datetime.fromtimestamp(exp,IST).isoformat(timespec='minutes'),expired=left<=0,expires_soon=0<left<=7200)

    def _sdk(self):
        if not self.configured():raise BrokerUnavailable('Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN locally')
        with self._lock:
            expiry=_expires_at(self._token)
            if self.allow_renewal and expiry is not None and expiry<time.time()+1800 and os.getenv('DHAN_WEB_GENERATED_TOKEN','false').lower()=='true':
                self._renew_token()
            elif expiry is not None and expiry<=time.time():raise LocalTokenExpired(expiry)
            if self._client is None:
                self._client=Client(self.transport)
            return self._client

    def _renew_token(self):
        try:
            response=self.transport.request('GET','/RenewToken')
            data=response.get('data',response) if isinstance(response,dict) else {}
            token=data.get('accessToken') or data.get('access_token')
            if not token:raise ValueError('No replacement token')
            self._token=token;self._client=None;self._renewal_error=''
        except Exception:
            self._renewal_error='Automatic token renewal failed. Reauthenticate in Dhan Web.'
            raise BrokerUnavailable(self._renewal_error) from None

    def check_profile(self):
        """Only public status fields are returned; client ID/token never reach the UI."""
        with self._profile_lock:
            if self._profile_checked is None or time.monotonic()-self._profile_checked>=60:
                self._profile=self._read_profile()
                self._profile_checked=time.monotonic()
            return dict(self._profile)

    def _read_profile(self):
        try:
            self._sdk()
            raw=self.transport.request('GET','/profile')
            raw=raw.get('data',raw) if isinstance(raw,dict) else None
            if not isinstance(raw,dict) or 'dataPlan' not in raw:raise BrokerUnavailable('Profile schema unavailable')
            plan = str(raw['dataPlan']).strip().lower()
            status = {'active':'VERIFIED RESPONSE', 'inactive':'DATA PLAN INACTIVE',
                      'deactive':'DATA PLAN INACTIVE'}.get(plan, 'DATA PLAN UNVERIFIED')
            return dict(status=status,data_plan=raw.get('dataPlan'),data_validity=raw.get('dataValidity'),
                        token_validity=raw.get('tokenValidity'),checked_at=datetime.now(IST).isoformat())
        except BrokerUnavailable as exc:
            profile=dict(status='UNAVAILABLE',error=str(exc),checked_at=datetime.now(IST).isoformat())
            if isinstance(exc, LocalTokenExpired):
                profile['local_reason']='LOCAL_TOKEN_EXPIRED'
                try:
                    profile['token_expiry_ist']=datetime.fromtimestamp(exc.expiry,IST).isoformat()
                except (OSError,OverflowError,ValueError):
                    pass  # Out-of-range expiry still blocks the request.
            return profile

    def data_status(self):
        quality=self._client.history.last_quality if isinstance(self._client,Client) else {}
        return dict(profile=dict(self._profile),quota=self.transport.status(),quality=dict(quality),master=dict(self.master.status),
                    adjustment_status='UNVERIFIED — no automatic corporate-action adjustment',
                    live_validation='NOT CERTIFIED; run PHASE0_CHECK.bat locally')

    def _check(self,result):
        if not isinstance(result,dict) or result.get('status')=='failure':
            raise BrokerUnavailable('Dhan rejected a data request or entitlement; no signal generated')
        self._last_ok=time.monotonic()
        return result.get('data',result)

    def history(self,item,now=None,minutes=5,lookback_days=6,oi=False):
        now=(now or datetime.now(IST)).astimezone(IST)
        key=(str(item['segment']),str(item['id']),minutes,lookback_days,oi,now.date().isoformat(),(now.hour*60+now.minute-555)//minutes)
        with self._lock:
            existing=self._history_cache.get(key)
            if existing and time.monotonic()-existing[0]<180:return existing[1].copy()
        start=now-timedelta(days=lookback_days)
        raw=self._check(self._sdk().intraday_minute_data(
            security_id=str(item['id']),exchange_segment=item['segment'],instrument_type=item['instrument'],
            from_date=start.strftime('%Y-%m-%d %H:%M:%S'),to_date=now.strftime('%Y-%m-%d %H:%M:%S'),interval=minutes,oi=oi))
        # Dhan v2 timestamps are Unix seconds. Candles starting at/after the current bar are ignored.
        try:
            frame=pd.DataFrame({k:raw[k] for k in ('open','high','low','close','volume')},
                  index=pd.to_datetime(raw['timestamp'],unit='s',utc=True).tz_convert(IST))
            if oi:
                if 'open_interest' not in raw:raise ValueError('Futures OI unavailable')
                frame['oi']=raw['open_interest']
            frame=frame.astype(float).sort_index()
            frame=frame[frame.index+pd.Timedelta(minutes=minutes)<=pd.Timestamp(now)]
            # A Dhan index response can contain a spurious late timestamp
            # (e.g. NIFTY 18:15). Do not shift timestamps globally: the
            # earlier 09:15–15:25 IST bars are already aligned correctly.
            frame=_regular_cash_session_bars(frame,item,minutes)
            if frame.empty:raise ValueError('No completed regular-session candles')
        except (KeyError,TypeError,ValueError) as exc:raise BrokerUnavailable('Invalid Dhan OHLCV') from exc
        with self._lock:
            self._history_cache={k:v for k,v in self._history_cache.items() if k[:5]!=key[:5] or k==key}
            self._history_cache[key]=(time.monotonic(),frame.copy())
        return frame

    def daily(self,item,now=None,days=450,oi=False):
        now=(now or datetime.now(IST)).astimezone(IST)
        start=now-timedelta(days=days)
        # Dhan daily toDate is exclusive. After the regular close, request
        # tomorrow so that today's *completed* daily bar can be included.
        # During a live session, never request an unfinished current bar.
        completed_today=now.hour*60+now.minute >= daily_close_minute(item.get('segment'),now.date())
        until=now+timedelta(days=1) if completed_today else now
        raw=self._check(self._sdk().historical_daily_data(
            security_id=str(item['id']),exchange_segment=item['segment'],instrument_type=item['instrument'],
            from_date=start.strftime('%Y-%m-%d'),to_date=until.strftime('%Y-%m-%d'),expiry_code=None if item.get('instrument') in ('OPTIDX','OPTSTK') else 0,oi=oi))
        try:
            cols=['open','high','low','close','volume']
            frame=pd.DataFrame({k:raw[k] for k in cols},
                index=pd.to_datetime(raw['timestamp'],unit='s',utc=True).tz_convert(IST).normalize()).astype(float)
            if oi:
                frame['oi']=raw['open_interest']
            # This is still read-only Dhan OHLCV. Today may be used only
            # after close; otherwise discard the incomplete session.
            if completed_today:
                out=frame[frame.index.date<=now.date()].sort_index()
                if not oi and (not len(out) or out.index[-1].date()<now.date()):
                    # Dhan publishes today's candle late in the evening. NSE's own end-of-day file fills it, only
                    # when NSE's previous close agrees with Dhan's last one (insights/official_close.py).
                    try:
                        from insights import official_close
                        out=official_close.fill(out,item,now)
                    except Exception:pass
                return out
            return frame[frame.index.date<now.date()].sort_index()
        except (ValueError,KeyError,TypeError):raise BrokerUnavailable('Invalid Dhan daily candles') from None

    @staticmethod
    def _unwrap_sdk_data(value):
        """Handle both flat Dhan payloads and nested SDK response envelopes.

        The SDK may return {status:success,data:{status:success,data:[...]}}
        from expiry_list. Only unwrap dicts composed of envelope keys so that
        real market payload fields such as oc and last_price stay intact.
        """
        for _ in range(3):
            if not isinstance(value,dict):
                break
            if value.get('status')=='failure':
                raise BrokerUnavailable('Dhan rejected a nested data response')
            if 'data' not in value or not set(value).issubset({'data','status','remarks'}):
                break
            value=value['data']
        return value

    def expiry_list(self,item):
        key=(str(item['segment']),str(item['id']))
        with self._lock:
            v=self._expiry_cache.get(key)
            if v and time.monotonic()-v[0]<3600:return list(v[1])
        data=self._unwrap_sdk_data(self._check(self._sdk().expiry_list(int(item['id']),item['segment'])))
        if not isinstance(data,list) or not data or not all(isinstance(x,str) and len(x)==10 for x in data):
            raise BrokerUnavailable('Invalid expiry list')
        with self._lock:self._expiry_cache[key]=(time.monotonic(),list(data))
        return data

    def option_chain(self,item,expiry):
        key=(str(item['segment']),str(item['id']),str(expiry))
        # One chain of a kind at a time. The pace (one request in 3.1 seconds, for the whole account) is kept by transport.Bucket, which also puts a click
        # before the scans. Until 1 January 2027 the wait and the request held the lock of the whole broker: every chart and scan stood still meanwhile.
        with self._lock:gate=self._chain_gates.setdefault(key,threading.Lock())
        with gate:
            with self._lock:cached=self._option_cache.get(key)
            if cached and time.monotonic()-cached[0]<30:return cached[1]
            data=self._unwrap_sdk_data(self._check(self._sdk().option_chain(int(item['id']),item['segment'],expiry)))
            if not isinstance(data,dict) or not isinstance(data.get('oc'),dict) or not data['oc']:
                raise BrokerUnavailable('Invalid Dhan option chain')
            with self._lock:self._option_cache[key]=(time.monotonic(),data)
            return data

    def market_quotes(self, items, now=None):
        """Single Dhan Market Quote batch for initial gainers/losers discovery.

        Quote volume is session-to-date, not relative volume. Deep 5m candle
        history is separately required before a symbol joins the shortlist.
        """
        from urllib.request import Request,urlopen
        now=(now or datetime.now(IST)).astimezone(IST)
        if not items:return {}
        self._sdk()
        groups={}
        for item in items[:500]:
            if item.get('id') and item.get('segment'):
                try:groups.setdefault(str(item['segment']),[]).append(int(item['id']))
                except (TypeError,ValueError):continue
        if not groups:return {}
        try:
            data=self.transport.request('POST','/marketfeed/quote',groups)
            raw=self._unwrap_sdk_data(self._check(data))
        except Exception:return {}
        if not isinstance(raw,dict):return {}
        out={}
        for item in items:
            segment=str(item.get('segment',''));key=str(item.get('id',''))
            part=raw.get(segment,{})
            quote=part.get(key,{}) if isinstance(part,dict) else {}
            if not isinstance(quote,dict):continue
            try:
                price=float(quote.get('last_price') or 0)
                ohlc=quote.get('ohlc') or {}
                session_open=float(ohlc.get('open') or 0)
                previous_close=float(ohlc.get('close') or 0)
                volume=float(quote.get('volume') or 0)
                if price<=0 or volume<=0:continue
                # In Dhan's quote OHLC, close is the previous session close.
                # If unavailable use session-open change, clearly labelled.
                baseline=previous_close if previous_close>0 else session_open
                if baseline<=0:continue
                change_pct=100*(price/baseline-1)
            except (TypeError,ValueError,ZeroDivisionError):continue
            if item.get('kind')!='option' and not -40<=change_pct<=40:continue
            out[key]=dict(change_pct=round(change_pct,3),volume=volume,
                last_price=round(price,2),
                baseline_type='PREVIOUS_CLOSE' if previous_close>0 else 'SESSION_OPEN',
                fetched_at=(datetime.now(IST) if item.get('kind')=='option' else now).isoformat(),source='DHAN SESSION QUOTE',
                last_trade_time=quote.get('last_trade_time'),depth=quote.get('depth'),oi=quote.get('oi'),
                average_price=quote.get('average_price'),day_open=session_open or None,day_high=ohlc.get('high'),day_low=ohlc.get('low'),previous_close=previous_close or None,
                buy_quantity=quote.get('buy_quantity'),sell_quantity=quote.get('sell_quantity'),
                upper_circuit_limit=quote.get('upper_circuit_limit'),lower_circuit_limit=quote.get('lower_circuit_limit'))
        return out

    def depth_snapshots(self, items, now=None):
        """One batched Dhan Market Quote read, never an order or trade tape.

        Returned ratios describe resting five-level depth only. They are not
        actual aggressor delta, footprint or institutional execution.
        """
        from urllib.request import Request, urlopen
        now=(now or datetime.now(IST)).astimezone(IST)
        if not items:return {}
        self._sdk()  # verify local token status before network request
        payload={}
        for item in items[:200]:
            if item.get('segment') and item.get('id'):
                payload.setdefault(str(item['segment']),[]).append(int(item['id']))
        if not payload:return {}
        try:
            obj=self.transport.request('POST','/marketfeed/quote',payload)
            data=self._unwrap_sdk_data(self._check(obj))
        except Exception:
            return {}  # optional evidence only; never block price-only analysis
        if not isinstance(data,dict):return {}
        results={}
        for item in items:
            raw=(data.get(str(item.get('segment')),{}).get(str(item.get('id')),{})
                 if isinstance(data.get(str(item.get('segment')),{}),dict) else {})
            if not isinstance(raw,dict):continue
            depth=raw.get('depth') or {}
            if not isinstance(depth,dict):continue
            def quantity(name):
                entries=depth.get(name) or []
                if not isinstance(entries,list):return 0
                return sum(max(0,float(x.get('quantity',0) or 0)) for x in entries[:5]
                           if isinstance(x,dict))
            try:bid=quantity('buy');ask=quantity('sell')
            except (ValueError,TypeError):continue
            if bid<=0 or ask<=0:continue
            # A received snapshot is not proof that the exchange last trade
            # timestamp is recent. Fail closed if it cannot be validated.
            last=raw.get('last_trade_time')
            fresh=False
            if last:
                try:
                    t=pd.to_datetime(last,dayfirst='/' in str(last))
                    if t.tzinfo is None:t=t.tz_localize(IST)
                    else:t=t.tz_convert(IST)
                    fresh=(t.date()==now.date() and 0<=(now-t.to_pydatetime()).total_seconds()<=120)
                except (ValueError,TypeError,OverflowError):pass
            results[str(item['id'])]=dict(verified=fresh,bid_ask_ratio=round(bid/ask,3),
                observed_at=now.isoformat(),last_trade_time=str(last) if last else None,
                source='DHAN FIVE-LEVEL RESTING MARKET DEPTH — NOT TRADE DELTA')
        return results

    def index_future(self,item,now=None):
        """Resolve genuine FUTIDX contracts; reject ambiguous/conflicting master rows."""
        import data as legacy_data
        from insights.data_layer.contracts import resolve_index_future
        if getattr(legacy_data,'_MASTER',None) is None:
            self.instruments()
        return resolve_index_future(getattr(legacy_data,'_MASTER',None),item,
                                    now or datetime.now(IST))

    def longterm_instruments(self):
        """NSE/BSE listed cash equities from the existing official Dhan master.

        This does not alter the narrower F&O universe. BSE listing inclusion
        is not proof of surveillance status; later eligibility gates require
        attributed ASM/GSM/circuit-list data.
        """
        import data as legacy_data
        if getattr(legacy_data,'_MASTER',None) is None:
            self.instruments()  # populates shared detailed instrument master
        master=getattr(legacy_data,'_MASTER',None)
        if master is None:
            raise BrokerUnavailable('Detailed Dhan equity instrument master unavailable')
        needed={'EXCH_ID','SEGMENT','INSTRUMENT','SECURITY_ID','SYMBOL_NAME','SERIES'}
        if not needed.issubset(master.columns):
            raise BrokerUnavailable('Unrecognized Dhan equity master columns')
        mask=(master['EXCH_ID'].isin(['NSE','BSE'])
              & (master['SEGMENT']=='E')
              & (master['INSTRUMENT']=='EQUITY'))
        from insights.data_layer.tab_terms import tick_rupees
        optional={'ISIN','ASM_GSM_FLAG','TICK_SIZE','UNDERLYING_SYMBOL'} & set(master.columns)
        subset=master.loc[mask,sorted(needed | optional)].copy().fillna('')
        # NSE regular EQ series; BSE cash series can differ.
        subset=subset[((subset.EXCH_ID=='NSE')&(subset.SERIES=='EQ'))
                      | ((subset.EXCH_ID=='BSE')&(subset.SERIES!=''))]
        subset=subset[subset.SECURITY_ID.ne('') & subset.SYMBOL_NAME.ne('')]
        subset=subset[~subset.SYMBOL_NAME.str.contains('TEST|DUMMY',case=False,regex=True)]
        subset=subset.drop_duplicates(['EXCH_ID','SECURITY_ID'])
        return [dict(symbol=row.SYMBOL_NAME,ticker=str(getattr(row,'UNDERLYING_SYMBOL','')).strip(),id=row.SECURITY_ID,
                     tick_size=tick_rupees(getattr(row,'TICK_SIZE',None)),
                     segment='NSE_EQ' if row.EXCH_ID=='NSE' else 'BSE_EQ',
                     instrument='EQUITY',kind='stock',
                     listed_exchange=row.EXCH_ID,isin=str(getattr(row,'ISIN','')).strip(),
                     asm_gsm_flag=str(getattr(row,'ASM_GSM_FLAG','')))
                for row in subset.itertuples(index=False)]

    def nifty500_instruments(self,now):
        # Refresh the detailed master once per local date for current ISIN mappings.
        # Existing modules retain their own universes; no option contracts are invented.
        from data import universe
        day=now.astimezone(IST).date()
        if getattr(self,'_nifty_master_day',None)!=day:
            self.instruments()
            self._nifty_master_day=day
        return self.longterm_instruments()

    def next_stock_future(self,item,front,now):
        from insights.data_layer.tab_terms import next_stock_future
        import data as legacy_data
        return next_stock_future(getattr(legacy_data,'_MASTER',None),item,front,now)

    def option_terms(self,item,sid,expiry,strike,side):
        from insights.data_layer.tab_terms import contract_terms
        import data as legacy_data
        return contract_terms(getattr(legacy_data,'_MASTER',None),item,sid,expiry,strike,side)

    def instruments(self):
        # Official Dhan-hosted detailed master via pre-existing source parser.
        import data as legacy_data
        legacy_data._MASTER=self.master.load()
        try:
            from insights.data_layer.tab_terms import tick_rupees
            frame=legacy_data._MASTER
            items=legacy_data.parse_master(frame)
            if 'TICK_SIZE' in frame:
                eq=frame[(frame.EXCH_ID=='NSE')&(frame.INSTRUMENT=='EQUITY')].drop_duplicates('SECURITY_ID')
                ticks=dict(zip(eq.SECURITY_ID.astype(str),eq.TICK_SIZE))
                for item in items:
                    if item['segment']=='NSE_EQ':
                        item['tick_size']=tick_rupees(ticks.get(str(item['id'])))
            vix=frame[(frame.EXCH_ID=='NSE')&(frame.INSTRUMENT=='INDEX')&(frame.SYMBOL_NAME.str.upper().str.replace(' ','',regex=False)=='INDIAVIX')]
            if len(vix)==1:
                items.append(dict(id=str(vix.iloc[0].SECURITY_ID),symbol='India VIX',segment='IDX_I',instrument='INDEX',kind='volatility'))
            return items
        except Exception:raise BrokerUnavailable('Official instrument mapping failed; inspect master schema') from None

