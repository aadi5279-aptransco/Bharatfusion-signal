"""Breakout, trap and retest rules on made-up prices."""
import unittest

import numpy as np
import pandas as pd

from insights.config import IST
from insights.strategies import break_retest as rule
from insights.tests.test_gap_finder import sessions
from datetime import date

LAST=date(2026,12,9)


def five(path, opens=555, wick=.04, volume=1000.):
    """Three five-minute candles on the way to each fifteen-minute close."""
    out=[];prev=path[0]
    for c in path:
        for k in range(3):
            o=prev+(c-prev)*k/3;e=prev+(c-prev)*(k+1)/3;out.append((o,max(o,e)+wick,min(o,e)-wick,e,volume))
        prev=c
    return out


def quiet(n=25, seed=0):
    """A day between about 99.4 and 100.6."""
    return list(100+.55*np.sin(np.arange(n)*2*np.pi/8+seed))


def candles(days, last=LAST, opens=555, **extra):
    """Five-minute candles; each day is a list of fifteen-minute closes."""
    rows=[];when=[]
    for d,path in zip(sessions(last,len(days)),days):
        b=five(path,**extra);rows+=b;when+=[pd.Timestamp(d,tz=IST)+pd.Timedelta(minutes=opens+5*i) for i in range(len(b))]
    return pd.DataFrame(rows,columns=['open','high','low','close','volume'],index=pd.DatetimeIndex(when))


def flip(f, about=200.):
    g=about-f[['open','high','low','close']];g['high'],g['low']=about-f['low'],about-f['high'];g['volume']=f['volume'];return g


def charts(f, session=rule.CASH):
    fast=rule.Chart(f,session);return rule.Chart(rule.fifteen(fast.f,session.opens),session.slow()),fast


def signals(f, session=rule.CASH, **extra):
    slow,fast=charts(f,session);return rule.trades(slow,fast,len(slow.days)-1,**extra)


HISTORY=[quiet(seed=k) for k in range(24)]
BREAKOUT=[100.,100.1,100.2,100.1,100.9,101.2,100.95,100.7,101.2,101.5,101.9,102.4,102.9,103.4]+[103.4]*11       # Through about 100.6, back to it, and up.
TRAP=[100.,100.1,100.2,100.1,100.9,100.2,100.,99.95,100.3,100.5,100.,99.7,99.2,98.6,98.]+[98.]*10               # Through it and straight back: the buyers are trapped.


class SignalTests(unittest.TestCase):
    def test_breakout_needs_its_retest(self):
        out,kept,lines=signals(candles(HISTORY+[BREAKOUT]));self.assertEqual([(r['kind'],r['side']) for r in out],[('BREAK',1)])
        r=out[0];level=r['level']['price'];self.assertIn('Previous day high',r['level']['names']);self.assertAlmostEqual(level,100.59,delta=.05)
        self.assertEqual(r['ready'],555+15*9)                              # The ninth candle turned up from the level and closed at 11:30.
        self.assertLess(r['stop'],level+.1);self.assertGreaterEqual((r['fill_price']-r['stop'])/r['fill_price'],.0034)
        self.assertEqual(r['trade']['why'],'TARGET 2');self.assertAlmostEqual(r['trade']['split'],(rule.T1+rule.T2)/2)
        straight=BREAKOUT[:6]+list(np.linspace(101.6,106,19));self.assertEqual(signals(candles(HISTORY+[straight]))[0],[])     # It never came back, so there is no entry.

    def test_falling_market_is_the_same_rule_upside_down(self):
        up=signals(candles(HISTORY+[BREAKOUT]))[0][0];down=signals(flip(candles(HISTORY+[BREAKOUT])))[0][0]
        self.assertEqual((down['side'],down['ready']),(-1,up['ready']));self.assertAlmostEqual(up['trade']['risk'],down['trade']['risk'],delta=.01)

    def test_a_failed_breakout_is_traded_the_other_way(self):
        out,kept,_=signals(candles(HISTORY+[TRAP]));self.assertTrue(any(r['state']=='TRAPPED' and r['side']==1 for r in kept))
        self.assertEqual([(r['kind'],r['side']) for r in out][:1],[('TRAP',-1)]);self.assertGreater(out[0]['stop'],out[0]['level']['price'])

    def test_later_candles_never_change_an_earlier_signal(self):
        rng=np.random.default_rng(5);found=0
        for seed in range(6):
            walk=100+np.cumsum(rng.normal(0,.16,(26,25)),axis=None).reshape(26,25);f=candles([list(d) for d in walk],wick=.05)
            whole=[(r['kind'],r['side'],r['ready'],round(r['stop'],6)) for r in signals(f)[0]];found+=len(whole);today=f.index[-75]
            for minutes in range(30,375,15):
                cut=f[f.index<today+pd.Timedelta(minutes=minutes)];part=signals(cut,final=False)[0]
                self.assertEqual([(r['kind'],r['side'],r['ready'],round(r['stop'],6)) for r in part],[w for w in whole if w[2]<=555+minutes],(seed,minutes))
        self.assertGreater(found,6)

    def test_no_entry_after_the_last_time(self):
        late=quiet()[:14]+[100.1,100.2,100.1,100.9,101.2,100.95,100.7,101.2,101.5,101.9,102.4]
        out,kept,_=signals(candles(HISTORY+[late]));self.assertFalse(any(r['ready']>rule.CASH.last_entry for r in out))

    def test_share_needs_the_market_and_its_own_average_price(self):
        f=candles(HISTORY+[BREAKOUT]);rising=rule.Chart(candles(HISTORY+[list(np.linspace(100,101,25))]),rule.CASH);falling=rule.Chart(candles(HISTORY+[list(np.linspace(100,98,25))]),rule.CASH)
        self.assertIsNotNone(signals(f,rule.SHARE,market=rising)[0][0]['trade'])
        r=signals(f,rule.SHARE,market=falling)[0][0];self.assertIsNone(r['trade']);self.assertIn('NIFTY was down',r['skip'][0])
        r=signals(f,rule.SHARE,market=rule.Chart(f[:0],rule.CASH))[0][0];self.assertIn('could not be read',r['skip'][0])              # Unknown is not good enough.
        heavy=f.copy();heavy.loc[heavy.index[-75+12:-75+18],'volume']=1e7;r=signals(heavy,rule.SHARE,market=rising)[0]
        self.assertTrue(all('average price' in ' '.join(x.get('skip',[])) or x['trade'] for x in r))

    def test_levels_are_known_before_they_are_used(self):
        slow,_=charts(candles(HISTORY+[BREAKOUT]));k=len(slow.days)-1;lines=rule.levels(slow,k,rule.tested_levels(slow,k));start=slow.starts[k]
        names=' '.join(n for v in lines for n in v['names'])
        for wanted in ('Previous day high','Previous day low','Five-day high','Opening range high'): self.assertIn(wanted,names)
        for v in lines: self.assertEqual(v['start'],start+(2 if any('Opening' in n for n in v['names']) else 0))


class FollowTests(unittest.TestCase):
    def chart(self, rows):
        f=candles(HISTORY[:3]);day=pd.DataFrame(rows,columns=['open','high','low','close'],index=f.index[-75:][:len(rows)]);day['volume']=1.
        return rule.Chart(pd.concat([f[:-75],day]),rule.CASH),150
    def follow(self, rows, side=1, stop=99., entry=100., **extra):
        x,s=self.chart(rows);return rule.follow(x,dict(side=side,stop=stop),s,entry,len(x.f),**extra)

    def test_stop_counts_first(self):
        g=self.follow([(100,103,98.9,102)]);self.assertEqual((g['one'],g['two'],g['split'],g['why']),(-1.,-1.,-1.,'STOPPED'))
    def test_half_then_back_to_entry(self):
        g=self.follow([(100,101.6,100,101.5),(101.5,101.6,99.9,100)]);self.assertEqual((g['one'],g['split'],g['why']),(1.5,.75,'BACK TO ENTRY'));self.assertEqual(len(g['exits']),2)
    def test_both_targets(self):
        g=self.follow([(100,101.6,100,101.5),(101.5,102.6,101.2,102)]);self.assertEqual((g['one'],g['two'],g['split'],g['why']),(1.5,2.5,2.,'TARGET 2'))
    def test_open_past_the_stop_costs_more(self):
        g=self.follow([(100,100.5,99.5,100),(98,98.5,97.5,98)]);self.assertEqual(g['split'],-2.)
    def test_unfinished_trade_stays_open(self):
        rows=[(100,100.5,99.5,100.4)]*3;g=self.follow(rows,final=False);self.assertTrue(g['open']);self.assertAlmostEqual(g['now'],.4)
        g=self.follow(rows);self.assertEqual((g['open'],g['why']),(False,'TIME'))
    def test_falling_side_and_bad_stop(self):
        self.assertEqual(self.follow([(100,100,97.4,97.5)],side=-1,stop=101.)['split'],2.);self.assertIsNone(self.follow([(100,101,99,100)],stop=100.5))


class JoinTests(unittest.TestCase):
    def test_fifteen_minute_candles(self):
        f=candles(HISTORY[:2]);g=rule.fifteen(f);self.assertEqual(len(g),50);self.assertEqual(g.index[0].strftime('%H:%M'),'09:15')
        self.assertEqual((g.open.iloc[3],g.high.iloc[3],g.low.iloc[3],g.close.iloc[3],g.volume.iloc[3]),(f.open.iloc[9],f.high[9:12].max(),f.low[9:12].min(),f.close.iloc[11],3000.))
        self.assertEqual(rule.fifteen(f.drop(f.index[0])).index[0].strftime('%H:%M'),'09:15')             # The first trade came late; the candle keeps its place.


if __name__=='__main__':
    unittest.main()
