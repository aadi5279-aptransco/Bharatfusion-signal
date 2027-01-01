"""The live breakout and retest scan with its options: on time, restart-safe, read-only. All prices are made up."""
from datetime import date, datetime, timedelta
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights import option_math as om, option_retest_finder as live, retest_study as study
from insights.config import IST
from insights.data_layer.transport import ALLOWED, DataError
from insights.strategies import break_retest as rule
from insights.tests.test_break_retest import BREAKOUT, HISTORY, LAST, candles, flip

UP=list(np.linspace(100,101.2,25));DOWN=list(np.linspace(99,98,25))
PRICE=['open','high','low','close']


def at(clock, day=LAST):
    h,m,*s=map(int,clock.split(':'));return datetime(day.year,day.month,day.day,h,m,s[0] if s else 0,tzinfo=IST)


def scaled(f, k): return f.assign(**{c:f[c]*k for c in PRICE})


def contracts():
    """Rows as in Dhan's contract file: index options carry another underlying number than the price feed."""
    rows=[];n=[7000]
    def add(kind,exchange,symbol,under,ends,strikes,lot,tick):
        for e in ends:
            for k in strikes:
                for side in ('CE','PE'):
                    n[0]+=1;rows.append((str(n[0]),kind,exchange,symbol,under,e,str(float(k)),side,lot,tick,symbol))
    add('OPTIDX','NSE','NIFTY','26000',('2026-12-09','2026-12-15','2026-12-22'),range(24000,26001,50),'65.0','5.0000')
    add('OPTSTK','NSE','ACME','101',('2026-12-29','2027-01-25'),range(900,1101,20),'500.0','5.0000')
    add('OPTSTK','NSE','OTHER','102',('2026-12-29','2027-01-25'),range(900,1101,20),'500.0','5.0000')
    add('OPTFUT','MCX','CRUDEOIL','294',('2026-12-09','2026-12-16','2027-01-15'),range(6000,8001,50),'1.0','10.0000')
    for sid,end in (('900','2026-11-18'),('901','2026-12-18'),('902','2027-01-19')): rows.append((sid,'FUTCOM','MCX','CRUDEOIL','294',end,'0','XX','1.0','100.0','CRUDEOIL FUT'))
    return pd.DataFrame(rows,columns=['SECURITY_ID','INSTRUMENT','EXCH_ID','UNDERLYING_SYMBOL','UNDERLYING_SECURITY_ID','SM_EXPIRY_DATE','STRIKE_PRICE','OPTION_TYPE','LOT_SIZE','TICK_SIZE','DISPLAY_NAME'])


class Broker:
    """Answers like Dhan, including the candle that is still forming."""
    def __init__(self, charts):
        self.charts=charts;self.transport=self;self.calls=[];self.now=None;self.fail=None;self.lag=0;self.silent=set();self.book=contracts().set_index('SECURITY_ID')
    def configured(self): return True
    def instruments(self):
        made=dict([('IDX_I-13',dict(id='13',segment='IDX_I',symbol='NIFTY',instrument='INDEX',kind='index')),('NSE_EQ-101',dict(id='101',segment='NSE_EQ',symbol='Acme Ltd',ticker='ACME',instrument='EQUITY',kind='stock',future=dict(id='1'))),
                   ('NSE_EQ-102',dict(id='102',segment='NSE_EQ',symbol='Other Ltd',ticker='OTHER',instrument='EQUITY',kind='stock',future=dict(id='2')))])
        return [v for k,v in made.items() if k in self.charts]+[dict(id='5',segment='NSE_EQ',symbol='No options',ticker='NO',instrument='EQUITY',kind='stock',future=None),dict(id='21',segment='IDX_I',symbol='India VIX',instrument='INDEX',kind='volatility')]
    def price(self, key):
        f=self.charts[key];f=f[f.index<=pd.Timestamp(self.now)];when=f.index[-1];part=min(1.,(pd.Timestamp(self.now)-when).total_seconds()/300);return float(f.open.iloc[-1]+(f.close.iloc[-1]-f.open.iloc[-1])*part)
    def request(self, method, path, body):
        assert (method,path) in ALLOWED and path in ('/charts/intraday','/marketfeed/quote'),path
        if self.fail: raise DataError('refused',code=self.fail)
        if path=='/marketfeed/quote':
            self.calls.append(('quote',sum(len(v) for v in body.values())));out={}
            for segment,ids in body.items():
                for i in ids:
                    key=f'{segment}-{i}'
                    if key in self.charts: q=dict(last_price=self.price(key))
                    elif str(i) in self.silent: q=dict(last_price=5.,depth=dict(buy=[dict(price=0)],sell=[dict(price=0)]))
                    else:
                        r=self.book.loc[str(i)];under={'NIFTY':'IDX_I-13','ACME':'NSE_EQ-101','OTHER':'NSE_EQ-102','CRUDEOIL':'MCX_COMM-901'}[r.UNDERLYING_SYMBOL]
                        years=(datetime.fromisoformat(r.SM_EXPIRY_DATE+'T15:30:00+05:30')-self.now).total_seconds()/31_536_000;p=om.price(self.price(under),float(r.STRIKE_PRICE),years,.2,r.OPTION_TYPE)
                        q=dict(last_price=round(p,2),oi=1000,volume=10,last_trade_time=self.now.strftime('%d/%m/%Y %H:%M:%S'),depth=dict(buy=[dict(price=round(p*.995,2))],sell=[dict(price=round(p*1.005,2))]))
                    out.setdefault(segment,{})[str(i)]=q
            return dict(data=out,status='success')
        key=body['exchangeSegment']+'-'+body['securityId'];self.calls.append((key,body['fromDate']));f=self.charts.get(key)
        assert body['interval']=='5' and (date.fromisoformat(body['toDate'])-date.fromisoformat(body['fromDate'])).days<=90
        if f is None: raise DataError('none',code='DH-907')
        f=f[(f.index>=pd.Timestamp(body['fromDate'],tz=IST))&(f.index<pd.Timestamp(body['toDate'],tz=IST))&(f.index<=pd.Timestamp(self.now)-pd.Timedelta(seconds=self.lag))]
        return dict(data=dict(timestamp=[int(x.timestamp()) for x in f.index],**{k:f[k].tolist() for k in PRICE+['volume']}))


class Base(unittest.TestCase):
    holidays=frozenset()
    def finder(self, charts, root=None):
        if root is None: folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);root=folder.name
        self.root=root;self.b=Broker(charts);self.told=[];self.f=live.OptionRetest(self.b,root,lambda: set(self.holidays),notify=lambda *m: self.told.append(m),contracts=contracts);return self.f
    def go(self, clock, day=LAST):
        self.b.now=now=at(clock,day) if isinstance(clock,str) else clock;self.f.main(now);self.f.shares(now,lambda: now);return now
    def view(self, tab='index'): return self.f.view(tab,self.b.now)


NIFTY=scaled(candles(HISTORY+[BREAKOUT]),250)               # Signal when the ninth fifteen-minute candle closes at 11:30.


class ClockTests(unittest.TestCase):
    def test_candles_are_asked_for_once_closed(self):
        self.assertEqual([live.due(at(c),rule.CASH) for c in ('09:14','09:20','09:20:15','09:25:14','15:30:15','18:00')],[None,None,555,555,925,925])
        self.assertEqual(live.due(at('23:31'),rule.MCX),1405)


class SignalTests(Base):
    def run(self,result=None):
        # These stories play at 11:30, a quiet time of NIFTY in which the app sends no message (expiry/timing.py).
        from unittest import mock
        from insights.expiry import timing
        quiet='quiet_time' in self._testMethodName
        with mock.patch.dict(timing.SIGNALS,{} if quiet else {timing.NSE:((555,930),)}): return super().run(result)

    def test_a_signal_the_plan_does_not_confirm_is_listed_with_a_note_but_sends_no_message(self):
        self.finder({'IDX_I-13':NIFTY});asked=[];self.f.backs=lambda symbol,side: asked.append((symbol,side)) or False
        self.go('11:30:20');r=self.view()['open'][0]
        self.assertEqual(self.told,[]);self.assertIn(('NIFTY','CE'),asked);self.assertTrue(any('did not confirm this side' in n for n in r['notes']))

    def test_quiet_time_signal_is_listed_with_a_note_but_sends_no_message(self):
        self.finder({'IDX_I-13':NIFTY});self.go('11:30:20');r=self.view()['open'][0]
        self.assertEqual(self.told,[]);self.assertTrue(any('quiet time' in n for n in r['notes']))

    def test_signal_names_the_option_with_prices(self):
        f=self.finder({'IDX_I-13':NIFTY});self.go('11:29:50');self.assertEqual(self.view()['open'],[])
        self.assertTrue(any(w['side']==1 and w['names'] for w in self.view()['watch']))                  # The broken level was already on the list.
        self.go('11:30:20');v=self.view();self.assertEqual(len(v['open']),1);r=v['open'][0];o=r['option'];json.dumps(v,allow_nan=False)
        self.assertEqual((r['side'],r['live'],r['state'],o['side'],o['expiry'],o['lot'],o['tick']),(1,True,'NEW','CE','2026-12-15',65,.05))     # Today's own expiry is not used.
        spot=self.b.price('IDX_I-13');self.assertLessEqual(abs(o['strike']-spot),25);self.assertIn('NIFTY 15 DEC',o['name'])
        self.assertTrue(0<o['stop']<o['buy']<o['t1']<o['t2']);self.assertEqual(o['buy'],o['ask']);self.assertAlmostEqual(o['iv'],20,delta=1.5);self.assertTrue(.4<o['delta']<.65)
        self.assertTrue(r['stop']<r['entry']<r['limit']<r['t1']<r['t2']);self.assertEqual(o['cost'],round(o['buy']*65))
        self.assertEqual(r['now']['bid'],o['bid']);self.assertEqual(len(self.told),1);self.assertIn(o['name'],self.told[0][1]);self.assertEqual(self.told[0][3],'Index Options')
        self.go('11:31:30');self.go('11:35:20');self.assertEqual((len(self.f.records),len(self.told)),(1,1))

    def test_followed_to_both_targets_with_real_bids(self):
        self.finder({'IDX_I-13':NIFTY});now=self.go('11:30:20');states=[]
        while now<at('13:30'):
            now+=timedelta(seconds=50);self.go(now);r=next(iter(self.f.records.values()));states.append(r['state'])
        self.assertIn('HALF',states);self.assertEqual((r['state'],r['why'],len(r['sold'])),('CLOSED','TARGET 2',2));self.assertGreater(r['sold'][1],r['sold'][0])
        self.assertAlmostEqual(r['result']['pct'],100*(sum(r['sold'])/2/r['option']['buy']-1),delta=.1);self.assertGreater(r['sold'][0],r['option']['buy'])
        self.assertAlmostEqual(r['sold'][0],r['option']['t1'],delta=.12*r['option']['t1'])              # The estimate was close to what the buyer really paid.
        v=self.view();self.assertEqual((v['live']['signals'],v['live']['closed'],v['live']['won']),(1,1,1));self.assertEqual(v['closed'][0]['key'],r['key'])

    def test_a_chart_without_candles_is_asked_less_often(self):
        f=self.finder({'IDX_I-13':NIFTY});self.b.charts['IDX_I-13']=None;now=at('10:00:20')
        for _ in range(15): self.go(now);now+=timedelta(seconds=20)
        self.assertLessEqual(len([c for c in self.b.calls if c[0]=='IDX_I-13']),5)

    def test_old_signals_stay_in_the_live_record(self):
        f=self.finder({'IDX_I-13':NIFTY});done=dict(segment='IDX_I',id='13',group='index',state='CLOSED',live=True,side=1)
        f.records={'a':dict(done,key='a',at=at('11:00',date(2026,11,2)).isoformat(),result=dict(pct=20.,rupees=1)),'b':dict(done,key='b',at=at('11:00',date(2026,12,8)).isoformat(),result=dict(pct=-10.,rupees=-1)),
                   'c':dict(done,key='c',at=at('11:00',date(2026,11,2)).isoformat(),live=False)}
        for _ in range(2): self.go('10:00:20');self.go('10:05:20')
        self.assertEqual(sorted(k for k in f.records if len(k)==1),['b']);self.assertEqual({k:v for k,v in self.view()['live'].items()},dict(signals=2,closed=2,won=1,average=5.))
        self.assertEqual(live.OptionRetest(self.b,self.root,set,contracts=contracts).totals['index']['closed'],1)

    def test_falling_market_gives_a_put(self):
        self.finder({'IDX_I-13':scaled(flip(candles(HISTORY+[BREAKOUT])),250)});self.go('11:30:20');r=self.view()['open'][0];o=r['option']
        self.assertEqual((r['side'],o['side']),(-1,'PE'));self.assertTrue(o['stop']<o['buy']<o['t1']<o['t2']);self.assertTrue(r['t1']<r['entry']<r['stop']);self.assertLess(o['delta'],0)

    def test_opened_late_lists_the_signal_but_not_as_new(self):
        self.finder({'IDX_I-13':NIFTY});self.go('11:52');v=self.view();self.assertEqual((v['open'],len(v['late']),self.told),([],1,[]));self.assertIsNone(v['late'][0]['option']);self.assertEqual(v['live']['signals'],0)

    def test_restart_keeps_the_signal_and_stays_quiet(self):
        self.finder({'IDX_I-13':NIFTY});self.go('11:30:20');first=self.view()['open'][0];self.finder({'IDX_I-13':NIFTY},self.root);self.assertEqual(self.view_at('11:31')['open'][0]['key'],first['key'])
        self.go('11:36');r=self.view()['open'][0];self.assertEqual((r['option']['buy'],r['live'],self.told),(first['option']['buy'],True,[]))
    def view_at(self, clock): self.b.now=at(clock);return self.view()

    def test_option_without_buyers_still_shows_the_index_levels(self):
        self.finder({'IDX_I-13':NIFTY});self.b.silent=set(self.b.book.index);self.go('11:30:20');r=self.view()['open'][0];self.assertIn('No buyer',r['option']['error']);self.assertTrue(r['stop']<r['entry']<r['t1']);self.assertIn('unavailable',self.told[0][2])

    def test_late_candle_is_asked_again_and_not_too_often(self):
        self.finder({'IDX_I-13':NIFTY});self.b.lag=360;self.go('11:30:20');self.assertEqual(self.view()['open'],[]);n=len(self.b.calls);self.go('11:30:30');self.assertEqual(len([c for c in self.b.calls[n:] if c[0]!='quote']),0)
        self.b.lag=0;self.go('11:30:45');self.assertEqual(len(self.view()['open']),1)

    def test_past_candles_are_read_once_a_day(self):
        self.finder({'IDX_I-13':NIFTY})
        for c in ('10:00:20','10:05:20','10:10:20'): self.go(c)
        self.assertEqual([c[1]==LAST.isoformat() for c in self.b.calls if c[0]=='IDX_I-13'],[False,True,True])

    def test_dhan_refusal_reaches_the_loop(self):
        self.finder({'IDX_I-13':NIFTY});self.go('11:00:20');self.b.fail='AUTH_REJECTED'
        with self.assertRaises(DataError): self.go('11:05:20')

    def test_holiday_and_weekend_are_quiet(self):
        self.finder({'IDX_I-13':NIFTY});self.go('11:30:20',date(2026,12,13));self.assertEqual(self.b.calls,[])
        self.holidays={LAST.isoformat()};self.go('11:30:20');self.assertEqual({c[0] for c in self.b.calls},{'MCX_COMM-901'})      # Crude oil may trade on an NSE holiday.


class ShareTests(Base):
    def both(self, market): return self.finder({'IDX_I-13':scaled(candles(HISTORY+[market]),250),'NSE_EQ-101':scaled(candles(HISTORY+[BREAKOUT]),10),'NSE_EQ-102':scaled(candles(HISTORY+[[100.]*25]),10)})

    def test_share_signal_with_the_market(self):
        self.both(UP);self.go('11:15:25');self.go('11:30:25');v=self.view('stocks');r=v['open'][0];self.assertEqual((r['symbol'],r['option']['expiry'],r['option']['lot'],r['side']),('ACME','2026-12-29',500,1))
        self.assertEqual(len([m for m in self.told if m[3]=='F&O Stocks']),1);self.assertGreaterEqual((r['entry']-r['stop'])/r['entry'],.0070);self.assertIn('Checked 2 of the 2',v['status']);self.assertEqual(self.view('index')['watch'],[w for w in self.view('index')['watch'] if w['group']!='share'])

    def test_share_signal_against_the_market_is_explained(self):
        self.both(DOWN);self.go('11:30:25');v=self.view('stocks');self.assertEqual(v['open'],[]);self.assertTrue(any('NIFTY was down' in s['why'][0] for s in v['skips']));self.assertEqual([m for m in self.told if m[3]=='F&O Stocks'],[])

    def test_after_the_last_entry_only_open_signals_are_read(self):
        self.both(UP);rise=BREAKOUT[:9]+[101.25]*16;self.b.charts['NSE_EQ-101']=scaled(candles(HISTORY+[rise]),10)
        self.go('11:30:25');self.assertEqual(len(self.view('stocks')['open']),1);self.go('14:30:25');n=len(self.b.calls);self.go('14:45:25')
        self.assertEqual([c[0] for c in self.b.calls[n:] if c[0].startswith('NSE')],['NSE_EQ-101']);self.assertIn('1 open signals followed',self.view('stocks')['status'])
        self.go('15:15:25');r=self.view('stocks')['closed'][0];self.assertEqual((r['why'],r['live']),('TIME',True));self.assertTrue(r['sold'][0])

    def test_past_candles_are_ready_before_the_open(self):
        f=self.both(UP);now=self.b.now=at('08:40');self.assertEqual(f.warm(at('08:00'),lambda: at('08:00')),0);self.assertEqual(f.warm(now,lambda: now),3);n=len(self.b.calls)
        self.assertEqual(f.warm(now,lambda: now),3);self.assertEqual(len(self.b.calls),n);f.busy=lambda: True;self.assertEqual(f.warm(now,lambda: now),0);f.busy=lambda: False
        self.go('09:30:25');self.assertEqual({c[1] for c in self.b.calls[n:] if c[0] in ('NSE_EQ-101','NSE_EQ-102','IDX_I-13')},{LAST.isoformat()})

    def test_one_incomplete_chart_does_not_stop_the_others(self):
        f=self.both(UP);real=self.b.request
        def broken(method,path,body):
            got=real(method,path,body)
            if body.get('securityId')=='102': got['data']['close']=got['data']['close'][:-1]
            return got
        self.b.request=broken
        for c in ('11:15:25','11:30:25'): self.go(c)
        self.assertEqual([r['symbol'] for r in f.records.values() if r['group']=='share'],['ACME']);self.assertIn('Checked 1 of the 2 most traded shares up to 11:30. Not read: OTHER',f.status['stocks']);self.assertEqual(f.chosen(LAST),{'101','102'})
        f.traded={};f.slot=None
        with patch.object(live,'UNREAD',0): f.shares(self.b.now,lambda: self.b.now)
        self.assertIsNone(f.chosen(LAST))

    def test_only_the_most_traded_shares_are_followed(self):
        f=self.both(UP);self.b.charts['NSE_EQ-102']=self.b.charts['NSE_EQ-102'].assign(volume=lambda v: v.volume*9)
        with patch.object(live,'MOST_TRADED',1):
            self.go('09:30:25');self.assertEqual(f.traded['shares'],['102']);n=len(self.b.calls)
            for c in ('09:45:25','10:00:25'): self.go(c)
            self.assertNotIn('NSE_EQ-101',{c[0] for c in self.b.calls[n:]});self.assertIn('Checked 1 of the 1',f.status['stocks'])
            again=live.OptionRetest(self.b,self.root,set,contracts=contracts);self.assertEqual(again.chosen(LAST),{'102'});self.assertIsNone(again.chosen(LAST+timedelta(days=7)))

    def test_a_list_made_from_few_shares_serves_one_day(self):
        f=self.both(UP);self.b.charts['NSE_EQ-102']=None;self.go('09:30:25');self.assertEqual(f.chosen(LAST),{'101'});self.assertIsNone(f.chosen(LAST+timedelta(days=1)))

    def test_refusal_stops_the_scan_and_the_next_one_works(self):
        f=self.both(UP);self.go('11:15:25');self.b.now=at('11:30:25');f.main(self.b.now);self.b.fail='HTTP_429'
        with self.assertRaises(DataError): f.shares(self.b.now,lambda: self.b.now)
        self.b.fail=None;f.shares(self.b.now,lambda: self.b.now);self.assertEqual(len(self.view('stocks')['open']),1)

    def test_unread_end_of_day_is_settled_the_next_morning(self):
        self.both(UP);rise=BREAKOUT[:9]+[101.25]*16;tomorrow=LAST+timedelta(days=1)
        for k,d in (('NSE_EQ-101',[*HISTORY,rise,HISTORY[0]]),('NSE_EQ-102',[*HISTORY,[100.]*25,HISTORY[0]]),('IDX_I-13',[*HISTORY,UP,HISTORY[0]])): self.b.charts[k]=scaled(candles(d,last=tomorrow),250 if k[0]=='I' else 10)
        self.go('11:30:25');r=self.f.records;key=next(iter(k for k in r if k.startswith('NSE_EQ-101')));self.go('14:30:25');self.b.lag=4000
        for c in ('14:45:25','15:15:25','15:35:25'): self.go(c)
        self.assertNotEqual(self.f.records[key]['state'],'CLOSED');self.b.lag=0;self.go('09:30:25',tomorrow);self.assertEqual((self.f.records[key]['why'],self.f.records[key]['sold']),('TIME',[None]))

    def test_waits_for_niftys_own_candle(self):
        self.both(UP);self.b.now=at('11:30:25');self.assertEqual(self.f.shares(at('11:30:25'),lambda: at('11:30:25')),0);self.assertEqual(self.b.calls,[])

    def test_next_month_when_the_expiry_is_close(self):
        f=self.both(UP);f.prepare(at('09:00'));x=next(i for i in f.items if i['symbol']=='ACME')
        self.assertEqual([f.contract_choice(x,d,1000.)[0] for d in (date(2026,12,24),date(2026,12,25),date(2026,12,26))],['2026-12-29','2026-12-29','2027-01-25'])
        self.assertEqual(sorted(f.contract_choice(x,LAST,1012.)[1]),[1000.,1020.,1040.])


class CrudeTests(Base):
    def chart(self, last=LAST):
        long=lambda p: list(p)+[p[-1]]*(58-len(p));return scaled(candles([long(h) for h in HISTORY]+[long([100.]*3+BREAKOUT)],last=last,opens=540),70)

    def test_crude_runs_in_the_evening_and_on_an_nse_holiday(self):
        self.holidays={LAST.isoformat()};f=self.finder({'MCX_COMM-901':self.chart(),'IDX_I-13':NIFTY});signal=None;now=at('10:00:20')
        while now<at('13:30') and not signal: self.go(now);signal=next(iter(self.f.records.values()),None);now+=timedelta(minutes=5)
        self.assertEqual((signal['symbol'],signal['id'],signal['option']['expiry'],signal['option']['lot'],signal['option']['tick']),('CRUDE OIL','901','2026-12-16',100,.1))
        self.assertIn('CRUDE OIL 16 DEC',signal['option']['name']);self.assertFalse(any(c[0].startswith('IDX') for c in self.b.calls));self.go('21:00:20');self.assertIn('CRUDE OIL',self.view()['status'])

    def test_a_contract_that_is_gone_is_closed(self):
        f=self.finder({'MCX_COMM-901':self.chart()});f.records['x']=dict(key='x',id='900',segment='MCX_COMM',group='crude',state='RUNNING',at=at('11:00',LAST-timedelta(days=2)).isoformat(),live=True,side=1,sold=[]);self.go('10:00:20')
        self.assertEqual((f.records['x']['state'],f.records['x']['why']),('CLOSED','LOST'))


class ChartTests(Base):
    def test_chart_shows_levels_and_the_signal(self):
        f=self.finder({'IDX_I-13':NIFTY});self.go('11:30:20');c=f.chart('IDX_I','13',self.b.now);json.dumps(c,allow_nan=False)
        self.assertTrue(any('Previous day high' in v['name'] for v in c['levels']));self.assertEqual({m['text'] for m in c['marks']},{'Breakout','Retest','CE signal'});self.assertEqual(c['setup']['side'],1)
        self.assertEqual(datetime.fromtimestamp(c['marks'][-1]['time'],IST).strftime('%H:%M'),'11:15');self.assertIsNone(f.chart('IDX_I','99',self.b.now))


class MathTests(unittest.TestCase):
    def test_prices_and_volatility_agree(self):
        for side in ('CE','PE'):
            p=om.price(25000,25050,.02,.14,side);self.assertAlmostEqual(om.implied(p,25000,25050,.02,side),.14,places=5)
            self.assertAlmostEqual(om.delta(25000,25050,.02,.14,side),(om.price(25001,25050,.02,.14,side)-om.price(24999,25050,.02,.14,side))/2,places=4)
        c,p=(om.price(25080,25050,.02,.14,s) for s in ('CE','PE'));self.assertAlmostEqual(om.forward(c,p,25050,.02,25000),25080,places=4);self.assertEqual(om.forward(None,p,25050,.02,25000),25000)
        self.assertIsNone(om.implied(0.,25000,25050,.02,'CE'));self.assertEqual(om.price(100,90,0,.2,'CE'),10)


class StudyTests(unittest.TestCase):
    def test_expiry_days(self):
        days={(date(2026,1,1)+timedelta(days=k)).isoformat() for k in range(365) if (date(2026,1,1)+timedelta(days=k)).weekday()<5}-{'2026-01-26','2026-03-31'}
        pick=lambda sid,y,m,d: study.expiry(sid,date(y,m,d),days)
        self.assertEqual(pick('13',2026,12,7),(date(2026,12,8),1));self.assertEqual(pick('13',2026,12,8),(date(2026,12,15),2));self.assertEqual(pick('51',2026,12,9),(date(2026,12,10),1))
        self.assertEqual(pick('13',2026,3,30),(date(2026,4,7),2))                                        # The holiday moves Tuesday's expiry to Monday, the day itself.
        self.assertEqual(pick('25',2026,6,10),(date(2026,6,30),1));self.assertEqual(pick('2885',2026,6,26),(date(2026,6,30),1));self.assertEqual(pick('2885',2026,6,29),(date(2026,7,28),2))

    def test_one_strike_is_followed_when_the_market_moves(self):
        when=pd.Timestamp(at('11:30'));i=pd.date_range(when-pd.Timedelta(minutes=5),periods=4,freq='5min');f=lambda strikes,close: pd.DataFrame(dict(open=close,close=close,iv=[14.]*4,volume=[9.]*4,strike=strikes),index=i)
        rows={'ATM':f([100.,100.,150.,150.],[9.,10.,5.,5.]),'ATM-1':f([50.,50.,100.,100.],[60.,60.,30.,40.])};trade=dict(id='13',kind='INDEX',side='BUY',at=when,entry=101.,exits=[i[2],i[3]])
        got=study.premium(trade,lambda t,d,c,step,k: rows.get(step),{(LAST+timedelta(days=k)).isoformat() for k in range(30)});self.assertEqual((got['strike'],got['paid'],got['out'],round(got['gross'])),(100.,10.,[30.,40.],250))
        self.assertEqual(study.premium(dict(trade,entry=200.),lambda t,d,c,step,k: rows.get(step),{LAST.isoformat()})['missing'],'strikes not adjusted')


if __name__=='__main__':
    unittest.main()
