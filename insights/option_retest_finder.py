"""Breakout, trap and retest signals with the at-the-money CE or PE, beside the existing option strategies.

  indices and crude oil   new five-minute candles every five minutes, signals on fifteen-minute candles
  futures-listed shares   once after each fifteen-minute candle, those already past a level first; after the last entry
                          time only those with an open signal that was given in time

This layer has its own two threads and files. It reads the market, never places orders, and never changes what the
other option strategies decide. Signals are written down once, when first seen, and then only followed.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import threading
import time

import numpy as np
import pandas as pd

from insights import holidays as nse_list, option_math as om, option_retest_results as results
from insights.config import IST, backoff
from insights.data_layer.transport import DataError
from insights.files import swap
from insights.gap_finder import minute, step, trading
from insights.gap_study import frame
from insights.expiry import timing
from insights.strategies import break_retest as rule

INDEX, CRUDE, SHARE = 'index','crude','share'
UNDERLYING = {'13':('NIFTY','NSE'),'25':('BANKNIFTY','NSE'),'51':('SENSEX','BSE'),'27':('FINNIFTY','NSE'),'442':('MIDCPNIFTY','NSE')}
NIFTY = 'IDX_I-13'
MARKET = {'NSE':'NSE_FNO','BSE':'BSE_FNO','MCX':'MCX_COMM'}
CRUDE_LOT = 100                      # Barrels. Dhan's contract file counts one lot as one unit.
SPAN = 50                            # Calendar days of candles; the levels look back 20 sessions.
GRACE = 15                           # Seconds after a close before its candle is asked for.
RETRY = 20
LATE = 180                           # After this long a missing candle is taken as "nothing traded".
FRESH = 600                          # Seconds in which a new signal can still be entered.
CHASE = .3                           # Do not enter once price has run this much of the risk past the entry.
QUOTES = 45                          # Seconds between price updates of open signals.
SHARE_EXPIRY = 3                     # Share options this close to expiry are skipped for the next month: they settle in shares.
LAST_SHARES = rule.SHARE.last_entry
KEEP_DAYS = 10                       # Older finished signals only count in the live record.
LISTED = 25
MOST_TRADED = 120                    # Shares that are scanned: as many as were tested. Options of less traded shares cost more to buy and sell.
UNREAD = 10
HURRY = 40                           # Shares read without waiting for the market cycle.
TABS = {'index':(INDEX,CRUDE),'stocks':(SHARE,)}
TITLES = {INDEX:'Index Options',CRUDE:'Index Options',SHARE:'F&O Stocks'}
log = logging.getLogger(__name__)


def money(v, digits=2):
    return None if v is None or not np.isfinite(v) else round(float(v),digits)


def tick(v, size):
    size=size or .05
    return None if v is None or not np.isfinite(v) else round(max(size,round(v/size)*size),2)


def at_minute(day, minutes):
    return datetime(day.year,day.month,day.day,tzinfo=IST)+timedelta(minutes=int(minutes))


def session_of(item):
    return {INDEX:rule.CASH,CRUDE:rule.MCX,SHARE:rule.SHARE}[item['group']]


def due(now, session):
    """Start (in minutes) of the newest five-minute candle that should be available, or None before the first one closes."""
    gone=now.hour*60+now.minute+now.second/60-GRACE/60-session.opens
    k=int(min(gone,session.closes-session.opens)//session.step)-1
    return session.opens+k*session.step if k>=0 else None


def week(day): return '{}-{:02d}'.format(*day.isocalendar()[:2])


def cost(r):
    """Sorts signals by how much of the option's price its buyers and sellers are apart."""
    v=(r.get('option') or {}).get('spread');return (v is None,v or 0.)


class OptionRetest:
    def __init__(self, broker, root, holidays, busy=lambda: False, notify=None, contracts=None, workers=2, backs=None):
        self.broker=broker;self.holidays=holidays;self.busy=busy;self.notify=notify;self.backs=backs;self.workers=workers;self.source=contracts
        self.home=Path(root)/'option_retest'
        self.lock=threading.RLock();self.preparing=threading.Lock();self.stop_event=threading.Event();self.threads=[]
        self.day=None;self.items=[];self.book=None;self.frames={};self.tested={};self.tries={};self.quoted=0.;self.slot=None;self.loading=set();self.full=None;self.news=[]
        self.lists=self.read('day.json') or dict(day=None,watch={},traps={},skips={},asof={})
        self.records=self.read('signals.json') or {}
        self.totals=self.read('totals.json') or {}
        self.traded=self.read('traded.json') or {}
        self.status={'index':'Starts with the next five-minute candle','stocks':'Starts with the next fifteen-minute candle'}

    # -------------------------------------------------------------- files

    def path(self, *names):
        path=self.home.joinpath(*names);path.parent.mkdir(parents=True,exist_ok=True)
        return path

    def write(self, name, value):
        path=self.path(name);tmp=path.with_name(path.name+'.tmp')
        tmp.write_text(json.dumps(value,allow_nan=False),'utf-8');swap(tmp,path)

    def read(self, name):
        try: return json.loads((self.home/name).read_text('utf-8'))
        except (OSError,ValueError): return None

    # -------------------------------------------------------------- Dhan, read only

    def wire(self):
        w=getattr(self.broker,'transport',None)
        return w if w is not None and self.broker.configured() else None

    def master(self):
        if self.source: return self.source()
        import data as legacy
        return legacy._MASTER

    def prepare(self, now):
        """The day's instruments and option contracts. Runs once each morning."""
        with self.preparing: return True if self.day==now.date() and self.items else self.collect(now.date())

    def collect(self, day):
        found=self.broker.instruments();m=self.master()
        if m is None or not len(m): return False
        rows=m[m.INSTRUMENT.isin(['OPTIDX','OPTSTK','OPTFUT'])].astype(str);to=(day+timedelta(days=75)).isoformat();when=rows.SM_EXPIRY_DATE.str[:10]
        rows=rows[(when>=day.isoformat())&(when<=to)]
        # Indices have a second number in the contract file, so they are matched by name.
        key=np.where(rows.INSTRUMENT=='OPTIDX','I-'+rows.EXCH_ID+'-'+rows.UNDERLYING_SYMBOL,np.where(rows.INSTRUMENT=='OPTFUT','C-'+rows.UNDERLYING_SYMBOL,'S-'+rows.EXCH_ID+'-'+rows.UNDERLYING_SECURITY_ID.str.removesuffix('.0')))
        keep=pd.DataFrame(dict(key=key,expiry=rows.SM_EXPIRY_DATE.str[:10],strike=pd.to_numeric(rows.STRIKE_PRICE,errors='coerce'),side=rows.OPTION_TYPE,sid=rows.SECURITY_ID.str.removesuffix('.0'),
                               lot=pd.to_numeric(rows.LOT_SIZE,errors='coerce'),tick=pd.to_numeric(rows.TICK_SIZE,errors='coerce')/100,exchange=rows.EXCH_ID))
        book={k:g for k,g in keep[keep.side.isin(['CE','PE'])].dropna().groupby('key')}
        items=[]
        for x in sorted(found,key=lambda x: x.get('ticker') or x['symbol']):
            sid=str(x['id'])
            if x.get('kind')=='index' and sid in UNDERLYING:
                name,exchange=UNDERLYING[sid];items.append(dict(id=sid,segment=x['segment'],instrument='INDEX',symbol=name,group=INDEX,book=f'I-{exchange}-{name}'))
            elif x.get('kind')=='stock' and x.get('future') and x.get('segment')=='NSE_EQ':
                items.append(dict(id=sid,segment='NSE_EQ',instrument='EQUITY',symbol=x.get('ticker') or x['symbol'],group=SHARE,book='S-NSE-'+sid))
        items=[x for x in items if x['book'] in book];items.sort(key=lambda x: list(UNDERLYING).index(x['id']) if x['group']==INDEX else 99)
        crude=self.crude_future(m,book.get('C-CRUDEOIL'),day)
        if crude: items.append(crude)
        with self.lock:
            self.items=items;self.book=book;self.day=day;self.frames={};self.tested={};self.tries={};self.slot=None;self.loading=set();self.full=None;listed={x['segment']+'-'+x['id'] for x in items}
            for r in self.records.values():
                if r['state']!='CLOSED' and r['segment']+'-'+r['id'] not in listed: r.update(state='CLOSED',why='LOST',note='This contract is no longer followed')
            if self.lists.get('day')!=day.isoformat() and (trading(day,self.holidays() or set()) or crude and day.weekday()<5): self.lists=dict(day=day.isoformat(),watch={},traps={},skips={},asof={})
        return True

    def crude_future(self, m, options, day):
        """The crude oil future behind the options that will be used: the first one that expires on or after them."""
        if options is None: return None
        ends=sorted(e for e in options.expiry.unique() if e>day.isoformat())
        f=m[(m.INSTRUMENT=='FUTCOM')&(m.EXCH_ID=='MCX')&(m.UNDERLYING_SYMBOL=='CRUDEOIL')].astype(str)
        f=f[f.SM_EXPIRY_DATE.str[:10]>=ends[0]].sort_values('SM_EXPIRY_DATE') if ends else f[:0]
        return dict(id=str(f.SECURITY_ID.iloc[0]).removesuffix('.0'),segment='MCX_COMM',instrument='FUTCOM',symbol='CRUDE OIL',group=CRUDE,book='C-CRUDEOIL') if len(f) else None

    def ask(self, item, start, stop):
        body=dict(securityId=item['id'],exchangeSegment=item['segment'],instrument=item['instrument'],oi=False,fromDate=start.isoformat(),toDate=stop.isoformat(),interval='5')
        try: return frame(self.wire().request('POST','/charts/intraday',body))
        except DataError as exc:
            if exc.code in ('DH-907','DH-905'): return None               # Dhan's answer for a period without candles.
            raise
        except (KeyError,TypeError,ValueError): raise DataError('Dhan sent incomplete candles',code='DATA_ERROR') from None      # Only this chart waits.

    def refresh(self, item, now):
        """Five-minute candles up to now, without the one still forming. The past is read once a day, today each time."""
        key=item['segment']+'-'+item['id'];today=now.date();start=pd.Timestamp(today,tz=IST)
        old=self.frames.get(key)
        if old is None: old=self.past(key,today)
        if old is None:
            f=self.ask(item,today-timedelta(days=SPAN),today+timedelta(days=1))
            if f is None: return None
            old=f[f.index<start];new=f[f.index>=start]
            if len(old):
                path=self.path('min5',key+'.npz');tmp=path.with_suffix('.tmp.npz')
                np.savez_compressed(tmp,day=today.isoformat(),time=old.index.tz_convert('UTC').as_unit('s').asi8,**{k:old[k].to_numpy() for k in old});swap(tmp,path)
        else:
            old=old[old.index<start];new=self.ask(item,today,today+timedelta(days=1))
        if new is not None: new=new[(new.index>=start)&(new.index<=pd.Timestamp(now)-pd.Timedelta(minutes=5))]
        f=pd.concat([old,new]) if new is not None and len(new) else old
        with self.lock: self.frames[key]=f
        return f

    def past(self, key, today):
        try:
            with np.load(self.home/'min5'/(key+'.npz')) as z:
                if str(z['day'])!=today.isoformat(): return None         # Yesterday's copy may miss a split or bonus.
                return pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.to_datetime(z['time'],unit='s',utc=True).tz_convert(IST))
        except (OSError,ValueError,KeyError): return None

    def quote(self, wanted):
        """Last price, best bid and ask for many instruments in one request. `wanted` holds (segment, id) pairs."""
        body={}
        for segment,sid in set(wanted): body.setdefault(segment,[]).append(int(sid))
        data=self.wire().request('POST','/marketfeed/quote',body).get('data') or {};out={}
        for segment,rows in data.items():
            for sid,q in rows.items():
                depth=q.get('depth') or {};top=lambda side: next((float(x['price']) for x in depth.get(side) or [] if x.get('price')),None)
                try: traded=datetime.strptime(q.get('last_trade_time') or '','%d/%m/%Y %H:%M:%S').replace(tzinfo=IST)
                except ValueError: traded=None
                out[segment,str(sid)]=dict(last=float(q.get('last_price') or 0) or None,bid=top('buy'),ask=top('sell'),oi=q.get('oi'),volume=q.get('volume'),traded=traded)
        return out

    # -------------------------------------------------------------- one chart

    def charts(self, item, f, now):
        """The five- and fifteen-minute charts of completed candles, or None when today has no candles yet."""
        session=session_of(item);fast=rule.Chart(f,session);day=int(now.strftime('%Y%m%d'))
        if not len(fast.days) or fast.days[-1]!=day or len(fast.days)<3: return None
        joined=rule.fifteen(fast.f,session.opens)
        last=joined.index[-1];end=last+pd.Timedelta(minutes=15)
        if fast.index[-1]+pd.Timedelta(minutes=5)<end and pd.Timestamp(now)<end+pd.Timedelta(seconds=LATE): joined=joined.iloc[:-1]
        slow=rule.Chart(joined,session.slow())
        return (fast,slow,len(slow.days)-1) if len(slow.days) and slow.days[-1]==day else None

    def evaluate(self, item, now):
        """Today's setups of one chart: new signals are written down, waiting ones listed."""
        key=item['segment']+'-'+item['id'];f=self.frames.get(key);got=self.charts(item,f,now) if f is not None and len(f) else None
        if got is None: return []
        fast,slow,k=got;market=None
        if key not in self.tested: self.tested[key]=rule.tested_levels(slow,k)
        if item['group']==SHARE:
            m=self.frames.get(NIFTY);market=rule.Chart(m if m is not None else f[:0],rule.CASH)
        rows,kept,lines=rule.trades(slow,fast,k,self.tested[key],False,market);x=slow;price=float(fast.c[-1]);atr=float(x.atr[-1])
        about=dict(id=item['id'],segment=item['segment'],symbol=item['symbol'],group=item['group'])
        clock=lambda i: (x.index[i]+pd.Timedelta(minutes=15)).isoformat()
        watch=[];traps=[]
        closed=minute(now)>=x.session.last_entry
        for r in kept:
            if r['kind'] not in rule.KINDS: continue
            row=dict(about,kind=r['kind'],side=r['side'],level=money(r['level']['price']),names=r['level']['names'],broke_at=clock(r['broke']),price=money(price))
            if r['state']=='TRAPPED': traps.append(dict(row,trapped_at=clock(r['at'])))
            elif r['state']=='WAITING' and not closed and np.isfinite(atr) and atr>0:
                blocked=rule.against(r,fast,len(fast.f)-1,market) if market is not None else []
                watch.append(dict(row,stage=r['stage'],away=round(abs(price-r['level']['price'])/atr,2),blocked=blocked))
        skips=[dict(about,kind=r['kind'],side=r['side'],level=money(r['level']['price']),names=r['level']['names'],at=at_minute(now.date(),r['ready']).isoformat(),why=r['skip']) for r in rows if r.get('skip')]
        with self.lock:
            for name,v in (('watch',watch),('traps',traps),('skips',skips)):
                if v: self.lists[name][key]=v
                else: self.lists[name].pop(key,None)
            self.lists['asof'][key]=(fast.index[-1]+pd.Timedelta(minutes=5)).isoformat()
        fresh=[]
        for r in rows:
            if r.get('skip'): continue
            ready=at_minute(now.date(),r['ready']);name=f"{key}:{r['kind']}:{'BUY' if r['side']>0 else 'SELL'}:{ready.isoformat()}"
            with self.lock: known=name in self.records
            if not known: fresh.append(self.remember(name,item,r,slow,ready,now))
        return fresh

    # -------------------------------------------------------------- the option

    def contract_choice(self, item, day, price):
        """The expiry to use and its strikes nearest to the price, as {strike: {CE: row, PE: row}}."""
        rows=self.book.get(item['book']);gap=SHARE_EXPIRY if item['group']==SHARE else 0
        ends=[e for e in sorted(rows.expiry.unique()) if (date.fromisoformat(e)-day).days>gap]
        if not ends: return None,{}
        g=rows[rows.expiry==ends[0]];near=sorted(g.strike.unique(),key=lambda k: abs(k-price))[:3];out={}
        for r in g[g.strike.isin(near)].itertuples():
            out.setdefault(float(r.strike),{})[r.side]=dict(sid=r.sid,segment=MARKET[r.exchange],lot=CRUDE_LOT if item['group']==CRUDE else int(r.lot),tick=float(r.tick) or .05)
        return ends[0],{k:v for k,v in out.items() if len(v)==2}

    def option(self, item, r, now, price):
        """The at-the-money CE (rising) or PE (falling): price to pay, and what it should be worth at the stop and targets."""
        expiry,strikes=self.contract_choice(item,now.date(),price)
        if not strikes: return dict(error='No listed option expiry fits'),None
        here=(item['segment'],item['id']);q=self.quote([here]+[(c['segment'],c['sid']) for v in strikes.values() for c in v.values()])
        spot=(q.get(here) or {}).get('last') or price
        strike=min(strikes,key=lambda k: abs(k-spot));side='CE' if r['side']>0 else 'PE';other='PE' if side=='CE' else 'CE'
        c=strikes[strike][side];mine=q.get((c['segment'],c['sid'])) or {};pair=q.get((strikes[strike][other]['segment'],strikes[strike][other]['sid'])) or {}
        out=dict(sid=c['sid'],segment=c['segment'],name=f"{item['symbol']} {date.fromisoformat(expiry):%d %b} {strike:g} {side}".upper(),strike=strike,side=side,expiry=expiry,days=(date.fromisoformat(expiry)-now.date()).days,
                 lot=c['lot'],tick=c['tick'],bid=mine.get('bid'),ask=mine.get('ask'),last=mine.get('last'),oi=mine.get('oi'),volume=mine.get('volume'),quoted_at=now.isoformat())
        bid,ask=out['bid'],out['ask']
        if not bid or not ask or ask<bid: return dict(out,error='No buyer and seller for this option right now'),spot
        mid=(bid+ask)/2;end=datetime.combine(date.fromisoformat(expiry),datetime.min.time(),IST)+timedelta(hours=23 if item['group']==CRUDE else 15,minutes=30)
        years=(end-now).total_seconds()/31_536_000;two=lambda v: (v['bid']+v['ask'])/2 if v.get('bid') and v.get('ask') else None
        call,put=(mid,two(pair)) if side=='CE' else (two(pair),mid)
        ahead=om.forward(call,put,strike,years,spot);iv=om.implied(mid,ahead,strike,years,side);sign=1 if side=='CE' else -1;half=(ask-bid)/2
        def worth(level):
            """What a seller would get with the underlying at `level`, soon: the same volatility, no time lost."""
            if iv: value=om.price(ahead+level-spot,strike,years,iv,side)
            else: value=mid+sign*.5*(level-spot)
            return tick(max(0.,value-half),c['tick'])
        out.update(spread=round(100*(ask-bid)/mid,2),iv=round(100*iv,1) if iv else None,delta=round(om.delta(ahead,strike,years,iv,side),2) if iv else None,buy=ask)
        risk=r['side']*(spot-r['stop'])
        if risk>0:
            out.update(stop=worth(r['stop']),t1=worth(spot+r['side']*rule.T1*risk),t2=worth(spot+r['side']*rule.T2*risk))
            out.update(cost=round(ask*c['lot']),risk=round((ask-out['stop'])*c['lot']),gain1=round((out['t1']-ask)*c['lot']),gain2=round((out['t2']-ask)*c['lot']))
        return out,spot

    def remember(self, name, item, r, slow, ready, now):
        clock=lambda i: None if i is None else (slow.index[i]+pd.Timedelta(minutes=15)).isoformat()
        entry=r['fill_price'] if r.get('fill') is not None else r['entry'];age=(now-ready).total_seconds()
        rec=dict(key=name,id=item['id'],segment=item['segment'],symbol=item['symbol'],group=item['group'],kind=r['kind'],title=rule.NAMES[r['kind']],side=r['side'],level=money(r['level']['price']),names=r['level']['names'],
                 broke_at=clock(r['broke']),trapped_at=clock(r.get('trapped')),retest_at=clock(r['touch']),at=ready.isoformat(),seen_at=now.isoformat(),live=0<=age<=FRESH,state='NEW',option=None,touched={},sold=[],why=None,r=None)
        if rec['live']:
            try: rec['option'],spot=self.option(item,r,now,entry)
            except DataError as exc: rec['option'],spot=dict(error='Option price unavailable: '+str(exc)[:80]),None
            except (KeyError,TypeError,ValueError) as exc: rec['option'],spot=dict(error='Option price could not be read ('+type(exc).__name__+')'),None
            entry=spot or entry
        if rec['live']: rec['now']=dict(price=money(entry),bid=(rec['option'] or {}).get('bid'),last=(rec['option'] or {}).get('last'),at=now.isoformat())
        sign=r['side'];risk=sign*(entry-r['stop'])
        rec.update(entry=money(entry),stop=money(r['stop']),risk_pct=round(100*risk/entry,2))
        if risk<=0: rec.update(state='CLOSED',why='MISSED',note='Price had already passed the stop')
        else: rec.update(t1=money(entry+sign*rule.T1*risk),t2=money(entry+sign*rule.T2*risk),limit=money(entry+sign*CHASE*risk))
        rec['notes']=self.notes(r,rec)
        try:
            from insights import fake_breakout as fb
            if getattr(slow,'fake_check',None) is None: slow.fake_check=fb.prepare(slow.o,slow.h,slow.l,slow.c,slow.v)
            rec['fake']=fb.check(slow.fake_check,r['at'],r['broke'],r['side'],float(r['level']['price']),'share-day' if item['group']==SHARE else 'index-day')
        except (KeyError,TypeError,ValueError,IndexError): rec['fake']=None
        with self.lock: self.records[name]=rec
        if rec['live'] and rec['state']=='NEW':
            if item['group']==SHARE:
                with self.lock: self.news.append(rec)
            # An index only messages in its movement times (expiry/timing.py) and when its plan is confirmed on that side; the signal stays in the list, with a note.
            elif timing.signal_time(item['symbol'],now) and self.backed(rec): self.tell('option-retest:'+name,f"Index Options — BUY {self.called(rec)} — {rec['title']}"+(' — AVOID, likely fake breakout' if (rec.get('fake') or {}).get('avoid') else ''),self.terms(rec)+f". {item['symbol']} stop {rec['stop']:,.2f}. Research signal; no order placed.",'Index Options')
        return rec

    @staticmethod
    def called(rec): return (rec['option'] or {}).get('name') or rec['symbol']+(' CE' if rec['side']>0 else ' PE')

    @staticmethod
    def terms(rec):
        o=rec['option'] or {}
        return f"Near ₹{o['buy']:,.2f}, stop ₹{o['stop']:,.2f}, targets ₹{o['t1']:,.2f} and ₹{o['t2']:,.2f}" if o.get('t2') else 'Option price unavailable'

    def tell(self, *message):
        if self.notify:
            try: self.notify(*message)
            except Exception as exc: log.warning('Option retest alert failed (%s)',type(exc).__name__)

    def tell_shares(self, slot):
        """One message for each check, with the cheapest options to trade first."""
        with self.lock: news,self.news=sorted(self.news,key=cost),[]
        if news:
            self.tell(f"option-retest:stocks:{news[0]['at']}",f"F&O Stocks — {len(news)} new breakout and retest signal{'s' if len(news)>1 else ''} at {slot//60:02d}:{slot%60:02d}",
                      '. '.join(f"BUY {self.called(x)}: {self.terms(x)}" for x in news[:6])+(f". And {len(news)-6} more in the tab" if len(news)>6 else '')+'. Research signals; no order placed.','F&O Stocks')

    def backed(self, rec):
        """Does the plan of Index Options confirm this side now? (expiry/engine.backs)"""
        return self.backs is None or self.backs(rec['symbol'],'CE' if rec['side']>0 else 'PE')

    def notes(self, r, rec):
        """What a careful trader would want to know before buying this option."""
        out=[];o=rec['option'] or {}
        if o.get('spread') and o['spread']>(3 if rec['group']==SHARE else 1.5): out.append(f"Wide gap between buyers and sellers: {o['spread']:.1f}% of the price is lost at once")
        if o.get('t1') and o['t1']<=o['buy']: out.append('That gap is so wide that even target 1 would lose money')
        if o.get('days') is not None and o['days']<=2: out.append(f"Expires in {o['days']} day{'s' if o['days']!=1 else ''}, so it loses value quickly if price stands still")
        if r.get('room') is not None and r['room']<rule.T1: out.append('Another level stands before target 1')
        if not r['trend']: out.append('Against the larger trend')
        if r.get('rvol') is not None and r['rvol']<1: out.append('The breakout candle had less volume than usual')
        if rec['group']!=SHARE and not timing.signal_time(rec['symbol'],datetime.fromisoformat(rec['at'])): out.append('It came in the quiet time of this index, when a bought option mostly loses time value: do not enter on it')
        elif rec['group']!=SHARE and not self.backed(rec): out.append('The plan at the top of Index Options did not confirm this side when it came: do not enter on it')
        return out

    # -------------------------------------------------------------- following

    def follow(self, now):
        """Moves every open signal along its own five-minute candles, with exactly the tested rules."""
        with self.lock:
            for rec in self.records.values():
                if rec['state']!='CLOSED': self.advance(rec,now)
            old=(now-timedelta(days=KEEP_DAYS)).isoformat();gone=[r for r in self.records.values() if r['state']=='CLOSED' and r['at']<old]
            for r in gone:
                t=self.totals.setdefault(r['group'],dict(signals=0,closed=0,won=0,total=0.));t['signals']+=bool(r['live'])
                if r['live'] and r.get('result'): t['closed']+=1;t['won']+=r['result']['pct']>0;t['total']=round(t['total']+r['result']['pct'],1)
                del self.records[r['key']]
            if gone: self.write('totals.json',self.totals);self.write('signals.json',self.records)

    def advance(self, rec, now):
        key=rec['segment']+'-'+rec['id'];f=self.frames.get(key)
        if f is None or not len(f): return
        at=datetime.fromisoformat(rec['at']);item=dict(group=rec['group']);fast=rule.Chart(f,session_of(item));day=np.flatnonzero(fast.days==int(at.strftime('%Y%m%d')))
        over=at.date()<now.date()                 # Today's trade ends with the last candle before the exit time, never with an older one.
        if not len(day):
            if over: rec.update(state='CLOSED',why='LOST',note='The candles of that day are no longer available')
            return
        s,e=int(fast.starts[day[0]]),int(fast.ends[day[0]]);i=s+int(np.searchsorted(fast.minute[s:e],minute(at)))
        if i>=e:
            if over: rec.update(state='CLOSED',why='LOST',note='No candle traded after the signal')
            return
        g=rule.follow(fast,dict(side=rec['side'],stop=rec['stop']),i,rec['entry'],e,over)
        if g is None: return
        before=len(rec['sold']);opt=rec.get('option') or {}
        exits=[j for j in g['exits']];rec['sold_at']=[(fast.index[j]+pd.Timedelta(minutes=5)).isoformat() for j in exits]
        for n in range(before,len(exits)):
            what='t1' if n==0 and g['half'] is not None else {'STOPPED':'stop','TARGET 2':'t2','BACK TO ENTRY':'entry'}.get(g['why'])
            seen=rec['touched'].get(what);recent=(pd.Timestamp(now)-fast.index[exits[n]]).total_seconds()<=900
            rec['sold'].append(seen['bid'] if seen and seen.get('bid') else (rec.get('now') or {}).get('bid') if recent else None)
        rec['r']=round(g['split'],2) if g['split'] is not None else round((rule.T1+g['now'])/2 if g['half'] is not None else g['now'],2)
        if g['open']: rec['state']='HALF' if g['half'] is not None else 'NEW' if (now-at).total_seconds()<=FRESH else 'RUNNING'
        else:
            rec.update(state='CLOSED',why=g['why'])
            if opt.get('buy') and rec['sold'] and all(rec['sold']): rec['result']=dict(pct=round(100*(float(np.mean(rec['sold']))/opt['buy']-1),1),rupees=round((float(np.mean(rec['sold']))-opt['buy'])*opt['lot']))

    def prices(self, now):
        """Live bid of every open option, and the moment its underlying first touched the stop or a target."""
        open_=[r for r in list(self.records.values()) if r['state']!='CLOSED' and datetime.fromisoformat(r['at']).date()==now.date()]
        want=[(r['segment'],r['id']) for r in open_]+[(r['option']['segment'],r['option']['sid']) for r in open_ if (r.get('option') or {}).get('sid')]
        if not want: return 0
        q=self.quote(want)
        with self.lock:
          for r in open_:
            u=q.get((r['segment'],r['id'])) or {};o=r.get('option') or {};p=q.get((o.get('segment'),o.get('sid'))) or {};spot=u.get('last')
            r['now']=dict(price=money(spot) if spot else None,bid=p.get('bid'),last=p.get('last'),at=now.isoformat())
            if not spot or 'stop' not in r or 't1' not in r: continue
            for name,hit in (('stop',r['side']*(spot-r['stop'])<=0),('t1',r['side']*(spot-r['t1'])>=0),('t2',r['side']*(spot-r['t2'])>=0),('entry','t1' in r['touched'] and r['side']*(spot-r['entry'])<=0)):
                if hit and name not in r['touched']: r['touched'][name]=dict(at=now.isoformat(),bid=p.get('bid'))
        return len(open_)

    # -------------------------------------------------------------- clocks

    def open_for(self, group, now):
        """Is this market expected to trade today, and has its first candle had time to close?"""
        s={INDEX:rule.CASH,CRUDE:rule.MCX,SHARE:rule.SHARE}[group];m=minute(now);holidays=self.holidays()
        on=now.weekday()<5 and nse_list.mcx_sessions(now.date())[m>=nse_list.EVENING] if group==CRUDE else holidays is not None and trading(now.date(),holidays)     # Crude trades in the evening of some NSE holidays.
        return on and s.opens+5<=m<=s.closes+10

    def main(self, now):
        """Indices and crude oil: new candles every five minutes. Then live prices of every open signal, shares included."""
        now=now.astimezone(IST)
        if self.wire() is None: self.status['index']='Dhan is not configured';return 0
        groups=[g for g in (INDEX,CRUDE) if self.open_for(g,now)]
        if self.holidays() is None: self.status['index']='NSE\'s holiday list for this year is not here yet; the app asks again every hour'
        if not groups: return 0
        if not self.prepare(now): self.status['index']='Waiting for the contract list';return 0
        todo=[x for x in self.items if x['group'] in groups]
        done=0;failed=[]
        for x in todo:
            key=x['segment']+'-'+x['id'];want=due(now,session_of(x))
            if want is None or self.stop_event.is_set(): continue
            f=self.frames.get(key);target=pd.Timestamp(at_minute(now.date(),want))
            if f is not None and len(f) and f.index[-1]>=target: continue
            last=self.tries.get(key)
            if last and last[0]==want and ((now-last[1]).total_seconds()<RETRY or (now-last[2]).total_seconds()>LATE): continue
            self.tries[key]=(want,now,last[2] if last and last[0]==want else now)
            try:
                if self.refresh(x,now) is None:
                    self.tries[key]=(want,now+timedelta(seconds=2*RETRY),self.tries[key][2]);failed.append(x['symbol']);continue      # Dhan has nothing for this chart, so it is asked less often.
            except DataError as exc:
                if exc.code in ('AUTH_REJECTED','CONNECTION_UNAVAILABLE','HTTP_429'): raise
                failed.append(x['symbol']);continue
            done+=1
            self.evaluate(x,now)
        if done: self.follow(now)
        pulse=now.timestamp()
        if done or not 0<=pulse-self.quoted<QUOTES:
            self.quoted=pulse;self.prices(now)
            if done: self.save()
        seen=[self.lists['asof'].get(x['segment']+'-'+x['id']) for x in self.items if x['group'] in groups];seen=[s for s in seen if s]
        if seen: self.status['index']=f"Candles checked up to {datetime.fromisoformat(max(seen)):%H:%M} for {len(seen)} of {sum(x['group'] in groups for x in self.items)}: {', '.join(x['symbol'] for x in self.items if x['group'] in groups and x['segment']+'-'+x['id'] in self.lists['asof'])}"
        elif failed: self.status['index']='No candles yet from Dhan for '+', '.join(failed)
        return done

    def share_slot(self, now):
        """Minutes after midnight of the newest fifteen-minute close that shares should be checked for, or None."""
        s=rule.SHARE;k=int((minute(now)+(now.second-GRACE-5)/60-s.opens)//15)
        return min(s.opens+15*k,s.exit+5) if k>=1 else None

    def chosen(self, day):
        """The most traded shares of this week's list, or None when it has not been made yet."""
        return set(self.traded['shares']) if self.traded.get('for') in (week(day),day.isoformat()) else None

    def rank(self, day, unread=()):
        """Once a week: shares in order of the money traded in them on a usual day, from the candles before today.

        Shares that Dhan failed to send stay on the list. After many failures the list is not kept, and the next check makes it again.
        """
        start=pd.Timestamp(day,tz=IST);value={};listed=sum(x['group']==SHARE for x in self.items)
        for x in self.items:
            f=self.frames.get(x['segment']+'-'+x['id']) if x['group']==SHARE else None
            f=None if f is None else f[f.index<start]
            if f is not None and len(f): value[x['id']]=float((f.close*f.volume).groupby(f.index.date).sum().median())
        if not value: return None
        best=sorted(value,key=value.get,reverse=True)[:MOST_TRADED]+[i for i in unread if i not in value]
        if len(unread)>UNREAD: return set(best)
        # A list made while many shares could not be read serves only for this day.
        with self.lock: self.traded={'for':week(day) if len(value)>=.9*listed else day.isoformat(),'shares':best};self.write('traded.json',self.traded)
        return set(self.traded['shares'])

    def shares(self, now, clock=None):
        """The most traded futures-listed shares, once for each fifteen-minute candle. Shares already past a level come first."""
        now=now.astimezone(IST)
        if self.wire() is None or self.holidays() is None: self.status['stocks']='Dhan is not configured, or NSE\'s holiday list for this year is not here yet';return 0
        if not self.open_for(SHARE,now): return 0
        slot=self.share_slot(now)
        if slot is None or self.slot==(now.date(),slot) or not self.prepare(now): return 0
        clock=clock or (lambda: datetime.now(IST));need=pd.Timestamp(at_minute(now.date(),slot-5));market=self.frames.get(NIFTY)
        if market is None or not len(market) or market.index[-1]<need:
            if (now-at_minute(now.date(),slot)).total_seconds()<LATE: return 0                 # NIFTY's own candle comes first.
        items=[x for x in self.items if x['group']==SHARE];whole=slot<=LAST_SHARES or self.full!=now.date();top=self.chosen(now.date())
        busy={r['id'] for r in list(self.records.values()) if r['group']==SHARE and r['state']!='CLOSED' and (r['live'] or whole)}
        if not whole: items=[x for x in items if x['id'] in busy]
        elif top is not None: items=[x for x in items if x['id'] in top or x['id'] in busy]
        near={}
        for x in items:
            # Only a share already back at its level can give a signal with this candle. The rest may wait for the market cycle.
            v=[(w['stage']!='CONFIRM',w['away']) for w in self.lists['watch'].get(x['segment']+'-'+x['id'],[]) if not w['blocked'] and (w['stage']=='CONFIRM' or w['away']<=1)]
            if v: near[x['id']]=min(v)
        first=sorted((x for x in items if x['id'] in near),key=lambda x: near[x['id']])[:HURRY];urgent={x['id'] for x in first};rest=[x for x in items if x['id'] not in urgent];done=[0];failed=[];unread=[];refused=[];until=time.monotonic()+600;lock=threading.Lock()
        def stale(): return self.stop_event.is_set() or bool(refused) or self.share_slot(clock())!=slot
        def one(job):
            x,hurry=job
            while not hurry and self.busy() and time.monotonic()<until and not stale(): self.stop_event.wait(.5)
            if stale(): return
            at=clock()
            try: f=self.refresh(x,at)
            except DataError as exc:
                with lock:
                    failed.append(x['symbol']);unread.append(x['id'])
                    if exc.code in ('AUTH_REJECTED','CONNECTION_UNAVAILABLE','HTTP_429'): refused.append(exc)
                return
            if f is None or not len(f):
                with lock: failed.append(x['symbol'])
                return
            if whole and top is not None: self.evaluate(x,clock())
            with lock:
                done[0]+=1
                if whole and done[0]%20==0: self.status['stocks']=f"Checking the {slot//60:02d}:{slot%60:02d} candles: {done[0]} of {len(items)} shares"
        with ThreadPoolExecutor(self.workers) as pool: list(pool.map(one,[(x,True) for x in first]+[(x,not whole) for x in rest]))
        if refused: raise refused[0]
        if self.stop_event.is_set(): return done[0]
        if whole and top is None:                                      # The first check of a week reads every share, to choose the list.
            top=self.rank(now.date(),unread) or set();items=[x for x in items if x['id'] in top or x['id'] in busy];done[0]=0
            for x in items:
                if x['id'] not in unread: self.evaluate(x,clock());done[0]+=1
        self.slot=(now.date(),slot);self.follow(clock());self.save();self.tell_shares(slot)
        if not whole:
            self.status['stocks']=f"The last entry check was at {LAST_SHARES//60:02d}:{LAST_SHARES%60:02d}. "+(f"{len(items)} open signals followed up to {slot//60:02d}:{slot%60:02d}" if items else 'No signal is open');return done[0]
        self.full=now.date()
        self.status['stocks']=f"Checked {done[0]} of the {len(items)} most traded shares up to {slot//60:02d}:{slot%60:02d}"+(f". Not read: {', '.join(sorted(failed)[:8])}" if failed else '')+('. No new entries after '+f'{LAST_SHARES//60:02d}:{LAST_SHARES%60:02d}' if slot>=LAST_SHARES else '')
        return done[0]

    def warm(self, now, clock=None):
        """Before the market opens: the past candles of every share, so the first check is quick."""
        if not trading(now.date(),self.holidays() or set()) or not 8*60+20<=minute(now)<9*60+14 or self.busy() or self.wire() is None or not self.prepare(now): return 0
        clock=clock or (lambda: datetime.now(IST))
        top=self.chosen(now.date())
        for x in self.items:
            key=x['segment']+'-'+x['id']
            if key in self.frames or key in self.loading or x['group']==SHARE and top is not None and x['id'] not in top: continue
            if self.stop_event.is_set() or self.busy() or minute(clock())>=9*60+14: break
            self.loading.add(key);self.refresh(x,now);self.status['stocks']=f'Reading past candles: {len(self.frames)} of {len(self.items)}'
        return len(self.frames)

    def save(self):
        with self.lock: self.write('signals.json',self.records);self.write('day.json',self.lists)

    def start(self):
        if self.threads: return
        def loop(tab,work,pause):
            fails=0
            while not self.stop_event.is_set():
                try: work(datetime.now(IST));fails=0
                except Exception as exc:
                    fails+=1
                    self.status[tab]='Delayed: '+(str(exc)[:120] if isinstance(exc,DataError) else type(exc).__name__)
                    if fails==1 or fails%20==0: log.warning('Option retest delayed (%s), %d in a row',type(exc).__name__,fails)
                self.stop_event.wait(backoff(pause,fails))
        def stocks(now):
            if not self.warm(now): self.shares(now)
        for tab,work,pause,name in (('index',self.main,5,'OptionRetest'),('stocks',stocks,5,'OptionRetestShares')):
            t=threading.Thread(target=loop,args=(tab,work,pause),name=name,daemon=True);t.start();self.threads.append(t)

    def stop(self):
        self.stop_event.set()

    # -------------------------------------------------------------- screen

    def view(self, tab, now):
        groups=TABS[tab];now=now.astimezone(IST)
        with self.lock: rows,lists=json.loads(json.dumps([sorted((r for r in self.records.values() if r['group'] in groups),key=lambda r:r['at'],reverse=True),self.lists]))
        today=[r for r in rows if r['at'][:10]==now.date().isoformat()];since=(now-timedelta(days=KEEP_DAYS)).isoformat()
        pick=lambda name: [r for v in lists[name].values() for r in v if r['group'] in groups]
        watch=sorted(pick('watch'),key=lambda r:(bool(r['blocked']),r['stage']!='CONFIRM',r['away']));done=[r for r in rows if r['live'] and r['state']=='CLOSED' and r.get('result')]
        pct=[r['result']['pct'] for r in done];past=[self.totals[g] for g in groups if g in self.totals];add=lambda k: sum(t[k] for t in past);count=len(done)+add('closed')
        return dict(tab=tab,status=self.status[tab],day=lists['day'],today=lists['day']==now.date().isoformat(),checked=sum(1 for k in lists['asof'] if (k.startswith('NSE_EQ'))==(tab=='stocks')),listed=sum(x['group'] in groups for x in self.items),
                    open=sorted((r for r in rows if r['state']!='CLOSED' and r['live']),key=lambda r:(r['state']!='NEW',cost(r) if r['state']=='NEW' else (False,0.))),late=[r for r in rows if r['state']!='CLOSED' and not r['live']][:60],closed=[r for r in rows if r['state']=='CLOSED' and r['at']>=since][:60],signals_today=len(today),
                    watch=watch[:LISTED],watch_count=len(watch),traps=sorted(pick('traps'),key=lambda r:r['trapped_at'],reverse=True)[:LISTED],skips=sorted(pick('skips'),key=lambda r:r['at'],reverse=True)[:LISTED],
                    live=dict(signals=sum(r['live'] for r in rows)+add('signals'),closed=count,won=sum(v>0 for v in pct)+add('won'),average=round((sum(pct)+add('total'))/count,1) if count else None),
                    last_entry={'index':'14:30, crude oil 22:15','stocks':'14:30'}[tab],tested=results.TESTED[tab],version=rule.VERSION)

    def chart(self, segment, number, now):
        """Fifteen-minute candles with today's levels and signals, as the scan sees them."""
        find=lambda: next((x for x in self.items if x['segment']==segment and x['id']==number),None)
        item=find();f=self.frames.get(segment+'-'+number)
        if (item is None or f is None) and self.wire() is not None:          # After a restart in the evening nothing is loaded yet.
            try:
                if self.prepare(now) and (item:=find()): f=self.refresh(item,now)
            except DataError: return None
        if item is None or f is None or not len(f): return None
        fast=rule.Chart(f,session_of(item));x=rule.Chart(rule.fifteen(fast.f,fast.session.opens),fast.session.slow())
        if len(x.days)<2: return None
        k=len(x.days)-1;first=max(0,len(x.f)-140);epoch=x.index.tz_convert('UTC').as_unit('s').asi8;today=datetime.strptime(str(x.days[k]),'%Y%m%d').date().isoformat()
        tested=self.tested.get(segment+'-'+number) or rule.tested_levels(x,k);marks=[]
        rows=[r for r in self.records.values() if r['segment']==segment and r['id']==number]
        when=lambda iso: int(np.searchsorted(epoch,datetime.fromisoformat(iso).timestamp()-900))
        for r in rows:
            for name,text in (('broke_at','Breakout' if r['kind']=='BREAK' else 'False breakout'),('retest_at','Retest'),('at','CE signal' if r['side']>0 else 'PE signal')):
                if r.get(name) and first<=when(r[name])<len(epoch): marks.append(dict(time=int(epoch[when(r[name])]),text=text,side=r['side'] if name!='broke_at' or r['kind']=='BREAK' else -r['side']))
        newest=max(rows,key=lambda r:r['at'],default=None);seen=set();marks=[m for m in marks if (m['time'],m['text']) not in seen and not seen.add((m['time'],m['text']))]
        o=x.f.iloc[first:]
        return dict(symbol=item['symbol'],day=today,candles=[dict(time=int(t),open=a,high=b,low=c,close=d) for t,(a,b,c,d) in zip(epoch[first:],o[['open','high','low','close']].round(2).to_numpy().tolist())],
                    levels=[dict(price=money(v['price']),name=' + '.join(v['names'])) for v in rule.levels(x,k,tested) if abs(v['price']/x.c[-1]-1)<.05],marks=sorted(marks,key=lambda m:m['time']),
                    setup={n:newest[n] for n in ('side','state','level','entry','stop','t1','t2') if newest.get(n) is not None} if newest and newest['at'][:10]==today else None)
