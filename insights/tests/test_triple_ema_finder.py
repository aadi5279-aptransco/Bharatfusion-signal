"""The live Triple EMA scan: on time, restart-safe, read-only, and out of the market cycle's way. All prices are made up."""
from datetime import date, datetime, timedelta
import tempfile
import time
import unittest

import numpy as np
import pandas as pd

from insights import triple_ema_finder as live
from insights.config import IST
from insights.data_layer.transport import ALLOWED, DataError
from insights.strategies import triple_ema as rule
from insights.tests.test_gap_finder import sessions
from insights.tests.test_triple_ema import candles, flip, story, top_of

HOLIDAYS=set()


def at(day, clock):
    h,m=map(int,clock.split(':'));return datetime(day.year,day.month,day.day,h,m,tzinfo=IST)


def breakout(rise=6):
    closes=story();level=top_of(closes)
    return closes+list(np.linspace(closes[-1]+.4,level-.2,rise))+[level+.3,level+.6]


class Broker:
    """Serves hourly and daily candles the way Dhan does, including the candle that is still forming."""
    def __init__(self, charts, last, daily=None):
        self.transport=self;self.calls=[];self.now=None;self.fail=None;self.scale=1.;self.hours={};self.days={};self.delay=0
        for key,f in charts.items():
            self.hours[key]=f.set_axis(pd.DatetimeIndex([pd.Timestamp(d,tz=IST)+pd.Timedelta(minutes=555+60*k) for d in sessions(last,(len(f)+6)//7) for k in range(7)][:len(f)]))
        for key,f in (daily or {}).items():
            self.days[key]=f.set_axis(pd.DatetimeIndex([pd.Timestamp(d,tz=IST) for d in sessions(last,len(f))]))
    def configured(self): return True
    def instruments(self):
        made=[dict(id=k.split('-')[1],segment=k.split('-')[0],symbol='Company '+k,ticker='T'+k[-2:]+k[0],instrument='INDEX' if k.startswith('IDX') else 'EQUITY',
                   kind='index' if k.startswith('IDX') else 'stock',future=None if k.startswith('IDX') else dict(id='1')) for k in self.hours]
        return made+[dict(id='5',segment='NSE_EQ',symbol='No future',ticker='NF',instrument='EQUITY',kind='stock',future=None),dict(id='6',segment='IDX_I',symbol='VIX',instrument='INDEX',kind='volatility')]
    def request(self, method, path, body):
        assert (method,path) in ALLOWED and path.startswith('/charts/')
        self.calls.append((path,body['exchangeSegment']+'-'+body['securityId'],body['fromDate']))
        if self.delay: time.sleep(self.delay)
        if self.fail: raise DataError('refused',code=self.fail)
        hourly=path=='/charts/intraday';f=(self.hours if hourly else self.days).get(body['exchangeSegment']+'-'+body['securityId'])
        if f is None: raise DataError('none',code='DH-907')
        if hourly: assert (date.fromisoformat(body['toDate'])-date.fromisoformat(body['fromDate'])).days<=90
        f=f[(f.index>=pd.Timestamp(body['fromDate'],tz=IST))&(f.index<pd.Timestamp(body['toDate'],tz=IST))&(f.index<=pd.Timestamp(self.now))]
        if not hourly: f=f[f.index.date<self.now.date()] if self.now.hour<18 else f
        f=f*self.scale
        return dict(data=dict(timestamp=[int(x.timestamp()) for x in f.index],**{k:f[k].tolist() for k in ('open','high','low','close','volume')}))


class Base(unittest.TestCase):
    def finder(self, charts, last, clock, **extra):
        self.dir=tempfile.TemporaryDirectory();self.addCleanup(self.dir.cleanup)
        self.b=Broker(charts,last,extra.pop('daily',None));self.f=live.TripleEma(self.b,self.dir.name,lambda: HOLIDAYS,**extra);return self.go(clock)
    def go(self, clock):
        self.b.now=clock;self.f.tick(clock);return self.f.view(clock)


class ScheduleTests(unittest.TestCase):
    def test_each_candle_is_read_once_it_has_closed(self):
        d=date(2026,12,9);hour=lambda c: live.last_hour(at(d,c),HOLIDAYS).strftime('%d %H:%M')
        self.assertEqual([hour(c) for c in ('09:10','10:16','10:17','14:20','15:17','15:31','15:32','23:00')],
                         ['08 15:15','08 15:15','09 09:15','09 13:15','09 14:15','09 14:15','09 15:15','09 15:15'])
        self.assertEqual(live.last_hour(at(date(2026,12,13),'11:00'),HOLIDAYS).strftime('%d %H:%M'),'11 15:15')       # Sunday.
        self.assertEqual(live.last_day(at(d,'18:19'),HOLIDAYS),date(2026,12,8));self.assertEqual(live.last_day(at(d,'18:20'),HOLIDAYS),d)


class FinderTests(Base):
    # breakout() has 390 candles: 55 full sessions and 5 candles, so the signal is the 13:15 candle that closes at 14:15.
    LAST=date(2026,12,9)

    def test_signal_appears_after_the_close_and_not_before(self):
        f=candles(breakout());self.assertEqual(len(f)%7,5)
        v=self.finder({'NSE_EQ-13':f,'IDX_I-13':flip(f)},self.LAST,at(self.LAST,'14:16'))
        self.assertEqual(v['new'],[]);w=v['frames']['1H']['waiting'];self.assertEqual({(r['side'],r['closes']) for r in w},{('BUY',1),('SELL',1)})
        v=self.go(at(self.LAST,'14:17'));new={r['side']:r for r in v['new']};self.assertEqual(set(new),{'BUY','SELL'})
        buy,sell=new['BUY'],new['SELL']
        self.assertEqual((buy['segment'],sell['segment'],sell['index']),('NSE_EQ','IDX_I',True))                    # Same number, different things.
        self.assertTrue(buy['stop']<buy['entry']<buy['first']<buy['full'] and sell['stop']>sell['entry']>sell['first']>sell['full'])
        self.assertEqual(buy['at'],at(self.LAST,'14:15').isoformat());self.assertTrue(buy['live']);self.assertIsNone(buy['fill'])
        self.assertFalse(any(k.endswith('-5') or k.endswith('-6') for _,k,_ in self.b.calls))                       # Only what has a future.

    def test_one_small_request_for_each_share_after_the_first_load_and_none_after_a_restart(self):
        f=candles(breakout());self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'13:20'));self.b.calls.clear()
        self.go(at(self.LAST,'14:17'));hourly=[c for c in self.b.calls if c[0]=='/charts/intraday'];self.assertEqual(len(hourly),1)
        self.assertGreaterEqual(hourly[0][2],(self.LAST-timedelta(days=5)).isoformat());self.b.calls.clear()
        again=live.TripleEma(self.b,self.dir.name,lambda: HOLIDAYS);now=at(self.LAST,'14:30');again.tick(now);v=again.view(now)
        self.assertEqual([c for c in self.b.calls if c[0]=='/charts/intraday'],[]);self.assertEqual(len(v['new']),1);self.assertTrue(v['new'][0]['live'])

    def test_a_trade_is_followed_from_the_next_open_and_its_signal_never_rewritten(self):
        closes=breakout();base=closes[-1];f=candles(closes+list(base+1.5*np.arange(1,17)))
        self.finder({'NSE_EQ-13':f},date(2026,12,10),at(date(2026,12,8),'12:00'));n=len(closes)-1;days=sorted(set(self.b.hours['NSE_EQ-13'].index.date))
        when=self.b.hours['NSE_EQ-13'].index[n];v=self.go(when.to_pydatetime()+timedelta(minutes=62));first=dict(v['new'][0])
        v=self.go(at(date(2026,12,10),'20:00'));r=(v['running']+v['closed']+v['new'])[0]
        for k in ('entry','stop','first','full','at','seen_at','live'): self.assertEqual(r[k],first[k],k)
        self.assertEqual(r['fill'],round(float(f.open.iloc[n+1]),2));self.assertEqual((r['options']['A']['why'],r['options']['A']['r']),('3R',3.0));self.assertTrue(r['reached_first'])
        self.assertEqual(v['live']['options']['A'],dict(closed=1,won=1,average=3.0));self.assertTrue(r['options']['C']['open']);self.assertGreater(r['options']['C']['stop'],r['stop'])

    def test_signals_found_in_old_candles_do_not_count_as_live(self):
        done=breakout();f=candles(done+[done[-1]]*2);v=self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'20:00'))
        self.assertEqual([r['live'] for r in v['new']],[False]);self.assertEqual(v['live']['signals'],0)

    def test_a_split_reloads_the_history_and_moves_the_levels(self):
        f=candles(breakout()+[107.]);v=self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'14:17'));before=v['new'][0];self.b.calls.clear();self.b.scale=.5
        v=self.go(at(self.LAST,'15:17'));r=(v['new']+v['running']+v['closed'])[0];self.assertAlmostEqual(r['stop'],before['stop']/2,delta=.011)
        self.assertGreater(len([c for c in self.b.calls if c[0]=='/charts/intraday']),1)
        self.assertEqual(len(self.f.records),1)

    def test_refusal_stops_the_scan_and_is_tried_again_later(self):
        f=candles(breakout());charts={f'NSE_EQ-{n}':f for n in range(20,40)}
        self.finder(charts,self.LAST,at(self.LAST,'13:20'));self.b.calls.clear();self.b.fail='HTTP_429'
        with self.assertRaises(DataError): self.go(at(self.LAST,'14:17'))
        self.assertLess(len(self.b.calls),6);self.b.fail=None;self.b.calls.clear()
        self.f.tick(at(self.LAST,'14:18'));self.assertEqual([c for c in self.b.calls if c[0]=='/charts/intraday'],[])
        v=self.go(at(self.LAST,'14:20'));self.assertEqual(len(v['new']),20)

    def test_candles_not_published_yet_are_waited_for(self):
        f=candles(breakout());self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'13:20'));self.b.hours['NSE_EQ-13']=self.b.hours['NSE_EQ-13'].iloc[:-1]
        v=self.go(at(self.LAST,'14:17'));self.assertIn('Waiting for Dhan',v['status']);self.assertEqual(v['new'],[])
        self.b.hours={'NSE_EQ-13':Broker({'NSE_EQ-13':f},self.LAST).hours['NSE_EQ-13']};self.assertEqual(len(self.go(at(self.LAST,'14:20'))['new']),1)

    def test_market_cycle_goes_first_but_cannot_block_for_ever(self):
        f=candles(breakout());busy=[True];waited=[]
        self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'14:50'),busy=lambda: busy[0]);self.assertEqual(self.b.calls,[])      # The gap-up list's minutes.
        self.f.stop_event.wait=lambda s: (waited.append(s),busy.__setitem__(0,len(waited)<4))
        self.go(at(self.LAST,'15:00'));self.assertEqual(len(waited),4);self.assertTrue(self.b.calls)
        busy[0]=True;self.f.stop_event.wait=lambda s: waited.append(s);old=live.PATIENCE;live.PATIENCE=.05
        try: self.assertEqual(len(self.go(at(self.LAST,'15:17'))['frames']),1)
        finally: live.PATIENCE=old

    def test_daily_signals_come_from_official_evening_candles(self):
        f=candles(breakout());v=self.finder({'NSE_EQ-13':candles([100.]*406)},self.LAST,at(self.LAST,'18:10'),daily={'NSE_EQ-13':f})
        self.go(at(self.LAST,'18:11'));self.assertEqual(v['new'],[]);v=self.go(at(self.LAST,'18:25'))
        self.assertEqual([(r['frame'],r['side'],r['live']) for r in v['new']],[('1D','BUY',True)]);self.assertEqual(v['frames']['1D']['asof'],at(self.LAST,'15:30').isoformat())

    def test_chart_shows_what_the_scan_used(self):
        f=candles(breakout());self.finder({'NSE_EQ-13':f},self.LAST,at(self.LAST,'14:17'));c=self.f.chart('NSE_EQ','13','1H')
        self.assertEqual(len(c['candles']),live.BARS);self.assertEqual([len(c['ema'][k]) for k in ('30','50','100')],[live.BARS]*3)
        self.assertEqual([m['text'] for m in c['marks']],['30 EMA crosses','Retest','Entry signal']);self.assertEqual(c['setup']['status'],'SIGNAL');self.assertIsNone(self.f.chart('NSE_EQ','999','1H'))


if __name__=='__main__':
    unittest.main()