"""The Triple EMA rules against hand-made charts where every step is known."""
import unittest

import numpy as np
import pandas as pd

from insights.config import IST
from insights.strategies import triple_ema as rule


def stamps(count, start='2026-01-05'):
    days=pd.bdate_range(start,periods=count//7+2)
    return pd.DatetimeIndex([pd.Timestamp(d,tz=IST)+pd.Timedelta(minutes=555+60*k) for d in days for k in range(7)][:count])


def candles(closes, wick=.15):
    c=np.asarray(closes,float);o=np.r_[c[0],c[:-1]]
    return pd.DataFrame(dict(open=o,high=np.maximum(o,c)+wick,low=np.minimum(o,c)-wick,close=c,volume=1e5),index=stamps(len(c)))


def story(after=()):
    """A gentle decline, a turn, a first move up, a pullback to the EMAs, then whatever `after` says."""
    base=list(100-.01*np.arange(340)+.25*np.sin(np.arange(340)/5))
    up=list(base[-1]+np.linspace(.2,6,30))
    back=list(up[-1]-np.linspace(.3,3.2,12))
    return base+up+back+list(after)


def top_of(closes): return max(closes[340:382])+.15


def flip(f):
    """The same chart upside down around 200."""
    return pd.DataFrame(dict(open=200-f.open,high=200-f.low,low=200-f.high,close=200-f.close,volume=f.volume),index=f.index)


class RuleTests(unittest.TestCase):
    def test_a_full_trade_follows_every_step_in_order(self):
        closes=story();level=top_of(closes);f=candles(closes+list(np.linspace(closes[-1]+.4,level-.2,8))+[level+.3,level+.6])
        x=rule.setups(f,'BUY')[-1]
        self.assertEqual(x['status'],'SIGNAL');self.assertEqual(x['signal'],len(f)-1)            # Second close beyond the level, not the first.
        self.assertTrue(x['cross']<x['moved']<x['touch']<x['signal'])
        self.assertAlmostEqual(x['level'],level,places=6);self.assertAlmostEqual(x['entry'],level+.6,places=6)
        self.assertAlmostEqual(x['swing'],f.low.iloc[x['touch']:].min(),places=6);self.assertLess(x['stop'],x['swing'])
        self.assertAlmostEqual(x['first'],x['entry']+1.5*x['risk']);self.assertAlmostEqual(x['full'],x['entry']+3*x['risk'])
        e=rule.lines(f);self.assertTrue(e[30][-1]>e[50][-1]>e[100][-1])
        self.assertEqual([s for s in rule.setups(f,'SELL') if s['status']=='SIGNAL'],[])

    def test_one_close_is_not_enough_and_a_failed_push_raises_the_level(self):
        closes=story();level=top_of(closes);rise=list(np.linspace(closes[-1]+.4,level-.2,8))
        one=rule.setups(candles(closes+rise+[level+.3]),'BUY')[-1]
        self.assertEqual((one['status'],one['stage'],one['closes'],one['signal']),('WAITING','BREAK',1,None))
        failed=rule.setups(candles(closes+rise+[level+.3,level-.1,level+.2,level+.3]),'BUY')[-1]
        self.assertEqual(failed['status'],'WAITING');self.assertAlmostEqual(failed['level'],level+.45,places=6)

    def test_no_signal_without_a_retest(self):
        base=story()[:370];f=candles(base+list(base[-1]+.4*np.arange(1,25)))
        x=rule.setups(f,'BUY')[-1];self.assertEqual((x['status'],x['stage'],x['touch']),('WAITING','RETEST',None))

    def test_crossing_back_before_entry_cancels(self):
        closes=story();f=candles(closes+list(closes[-1]-.4*np.arange(1,40)))
        x=[s for s in rule.setups(f,'BUY') if s['touch'] is not None][-1]
        self.assertEqual(x['status'],'CANCELLED');self.assertIsNone(x['signal'])

    def test_a_crossover_without_a_squeeze_is_ignored(self):
        # A long steep rise keeps the 100 EMA far away; a dip then makes only the 30 and 50 cross.
        c=list(100+.5*np.arange(400));c+=list(c[-1]-1.1*np.arange(1,26));c+=list(c[-1]+1.2*np.arange(1,40));f=candles(c)
        e=rule.lines(f);out=(e[30]>e[50])&(e[30]>e[100]);crossed=[i for i in range(401,len(f)) if out[i] and not out[i-1]]
        self.assertEqual(len(crossed),1);self.assertEqual([s for s in rule.setups(f,'BUY') if s['cross']>=401],[])

    def test_sell_is_the_exact_mirror_of_buy(self):
        closes=story();level=top_of(closes);f=candles(closes+list(np.linspace(closes[-1]+.4,level-.2,8))+[level+.3,level+.6])
        b=rule.setups(f,'BUY')[-1];s=rule.setups(flip(f),'SELL')[-1]
        for k in ('status','cross','moved','touch','signal','retested','closes'): self.assertEqual(b[k],s[k],k)
        for k in ('level','entry','stop','first','full'): self.assertAlmostEqual(b[k],200-s[k],places=6,msg=k)
        self.assertGreater(s['stop'],s['entry']);self.assertLess(s['full'],s['entry'])

    def test_later_candles_never_change_an_earlier_signal(self):
        rng=np.random.default_rng(4);f=candles(100*np.exp(np.cumsum(rng.normal(0,.006,1500))),wick=.2);found=0
        for side in ('BUY','SELL'):
            full=[x for x in rule.setups(f,side) if x['status']=='SIGNAL']
            for x in full:
                early=rule.setups(f.iloc[:x['signal']+1],side)[-1];found+=1
                self.assertEqual({k:early[k] for k in ('signal','level','entry','stop','full')},{k:x[k] for k in ('signal','level','entry','stop','full')})
                before=rule.setups(f.iloc[:x['signal']],side);self.assertNotEqual(before[-1]['status'],'SIGNAL')
        self.assertGreater(found,5)

    def test_hourly_candles_keep_the_last_quarter_hour_once_it_has_closed(self):
        f=candles(np.full(14,100.));day=f.index[7].normalize()
        at=lambda h,m: len(rule.hourly(f,day+pd.Timedelta(hours=h,minutes=m)))
        self.assertEqual([at(10,14),at(10,15),at(15,15),at(15,29),at(15,30)],[7,8,13,13,14])
        odd=pd.concat([f,f.iloc[-1:].set_axis([day+pd.Timedelta(hours=18,minutes=15)])]);self.assertEqual(len(rule.hourly(odd)),14)

    def test_a_split_starts_the_history_again(self):
        f=candles(np.r_[np.full(50,100.),np.full(30,50.)]);f.iloc[50,0]=50.
        self.assertEqual([len(p) for p in rule.parts(f)],[50,30]);self.assertEqual([len(p) for p in rule.parts(f.iloc[:50])],[50])


class ExitTests(unittest.TestCase):
    def go(self, rows, option, side='BUY', limit=100):
        pad=[[100,100.2,99.8,100]]*320;f=pd.DataFrame(pad+rows,columns=['open','high','low','close'],index=stamps(320+len(rows))).astype(float).assign(volume=1.)
        if side=='SELL': f=flip(f.assign(volume=1.))
        return rule.follow(f,side,320,100 if side=='BUY' else 100.,98 if side=='BUY' else 102.,option,limit)

    def test_stop_target_and_gap(self):
        for side in ('BUY','SELL'):
            self.assertAlmostEqual(self.go([[100,101,99,100.5],[100.5,106.5,100,106]],'A',side)['r'],3)
            self.assertAlmostEqual(self.go([[100,107,97.5,106]],'A',side)['r'],-1)                # Both reached in one candle: the stop counts.
            self.assertAlmostEqual(self.go([[100,101,99,100],[95,96,94,95]],'A',side)['r'],-2.5)  # Gap through the stop.
            self.assertAlmostEqual(self.go([[100,103.2,99.5,103],[103,103.1,97,97.5]],'A2',side)['r'],.5*1.5-.5)

    def test_options_b_and_c_begin_only_after_one_and_a_half_r(self):
        weak=[[100,100.5,99.2,99.4]]*5
        self.assertTrue(self.go(weak,'B')['open']);self.assertEqual(self.go(weak,'C')['stop_now'],98)
        strong=[[100+k,101.2+k,99.8+k,101+k] for k in range(4)]+[[104,104.1,99.3,99.5]]
        self.assertEqual(self.go(strong,'B')['why'],'50 EMA')
        now=self.go(strong[:4],'C');self.assertTrue(now['open'] and now['first']);self.assertGreater(now['stop_now'],98)

    def test_time_limit_and_impossible_stop(self):
        r=self.go([[100,100.6,99.6,100.4]]*9,'A',limit=5);self.assertEqual((r['why'],r['at']),('TIME',324));self.assertAlmostEqual(r['r'],.2)
        f=candles(np.full(330,100.));self.assertIsNone(rule.follow(f,'BUY',320,100,101,'A',10))


if __name__=='__main__':
    unittest.main()