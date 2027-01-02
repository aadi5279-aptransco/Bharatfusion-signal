"""Traps and key levels: what counts, what does not, and no hindsight."""
from datetime import datetime
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights import tab_evidence as te
from insights.ai_dashboard import analysis, market, traps
from insights.ai_dashboard.service import Dashboard
from insights.config import IST
from insights.exchange_calendar import session_kind, special_sessions
from insights.tests.test_ai_dashboard import history


SPECIAL=special_sessions()
DAYS=[d for d in pd.bdate_range('2026-01-05','2026-06-30',tz=IST) if session_kind(d.date(),set(),SPECIAL)=='REGULAR']


def wave(extra, volume=1000., top=110., count=64):
    """Price turns at 110 and at 100 again and again, then the given (open, high, low, close, volume) candles follow."""
    rows=[]
    for i in range(count):
        mid=105-4*np.cos(i*np.pi/8)                       # 101 to 109, with wicks of one rupee
        rows.append((mid,mid+1,mid-1,mid,volume))
    rows+=extra
    return pd.DataFrame(rows,columns=['open','high','low','close','volume'],index=pd.DatetimeIndex(DAYS[:len(rows)])).astype(float)


def mirror(df):
    """Turn the chart upside down."""
    return pd.DataFrame(dict(open=210-df.open,high=210-df.low,low=210-df.high,close=210-df.close,volume=df.volume),index=df.index)


BREAK=[(108,109.5,107.5,109,1000.),(109,112.5,109,112,3000.)]
FAILED=BREAK+[(112,112.2,107,107.2,2500.)]


def with_trap(base, extra=FAILED):
    """A long ordinary chart that ends in a range and a failed breakout above it."""
    tail=wave(extra)
    out=base.copy()
    scale=float(base.close.iloc[-len(tail)-1])/105
    out.iloc[-len(tail):]=np.c_[tail[['open','high','low','close']].to_numpy()*scale,tail.volume.to_numpy()*1000]
    return out


class TrapTests(unittest.TestCase):
    def test_failed_breakout_is_a_bull_trap_on_the_candle_that_confirms_it(self):
        df=wave(FAILED)
        found,_=traps.find(df,4)
        last=found[-1]
        self.assertEqual((last['side'],last['i'],last['first']),(1,len(df)-1,len(df)-2))
        self.assertAlmostEqual(last['level'],110,places=1)
        self.assertTrue(last['committed'])
        self.assertGreaterEqual(last['score'],65)
        self.assertAlmostEqual(last['volume_ratio'],3)

    def test_the_same_chart_upside_down_is_a_bear_trap(self):
        up,_=traps.find(wave(FAILED),4)
        down,_=traps.find(mirror(wave(FAILED)),4)
        self.assertEqual([(x['i'],-x['side'],x['score']) for x in up],[(x['i'],x['side'],x['score']) for x in down])

    def test_a_breakout_that_holds_is_not_a_trap(self):
        held=BREAK+[(112,114,111,113.5,2000.),(113,115,112,114.5,2000.),(114,116,113,115,2000.)]
        found,_=traps.find(wave(held),4)
        self.assertFalse([x for x in found if x['i']>=65])

    def test_a_failure_after_the_window_is_not_called_a_trap(self):
        late=BREAK+[(112,113,111,112,1500.)]*3+[(112,112,106,106.5,2500.)]
        found,_=traps.find(wave(late),4)
        self.assertFalse([x for x in found if x['first']==65])

    def test_an_unfinished_breakout_is_only_possible(self):
        found,pending=traps.find(wave(BREAK),4)
        self.assertFalse([x for x in found if x['i']>=64])
        self.assertEqual([x['side'] for x in pending],[1])
        shown=traps.read(wave(BREAK),'5m')['waiting']
        self.assertEqual([(x['kind'],x['candles_left']) for x in shown],[('Possible bull trap',3)])

    def test_later_candles_never_change_an_earlier_mark(self):
        rng=np.random.default_rng(3)
        c=100+np.cumsum(rng.normal(0,1,600)); o=np.r_[100,c[:-1]]
        df=pd.DataFrame(dict(open=o,high=np.maximum(o,c)+rng.random(600),low=np.minimum(o,c)-rng.random(600),close=c,volume=rng.random(600)*1000+100),
                        index=pd.bdate_range('2024-01-01',periods=600,tz=IST))
        whole,_=traps.find(df,5)
        self.assertGreater(len(whole),10)
        for cut in (200,333,450,599):
            self.assertEqual(traps.find(df.iloc[:cut],5)[0],[x for x in whole if x['i']<cut])

    def test_index_without_volume_is_scored_without_guessing(self):
        df=wave(FAILED,volume=0.); df['volume']=0.
        last=traps.find(df,4)[0][-1]
        self.assertIsNone(last['volume_ratio'])
        self.assertGreaterEqual(last['score'],45)


class LevelTests(unittest.TestCase):
    def test_repeated_turning_prices_become_strong_lines(self):
        rows=traps.levels(wave([]),4)
        sides={x['side']:x for x in rows if x['grade']=='Strong'}
        self.assertAlmostEqual(sides['resistance']['price'],110,places=1)
        self.assertAlmostEqual(sides['support']['price'],100,places=1)
        self.assertGreaterEqual(sides['resistance']['touches'],3)

    def test_one_turn_is_not_a_level(self):
        c=np.r_[np.linspace(100,150,60),np.linspace(149,120,30)]
        df=pd.DataFrame(dict(open=c,high=c+.5,low=c-.5,close=c,volume=1000.),index=pd.bdate_range('2026-01-05',periods=90,tz=IST))
        self.assertEqual(traps.levels(df,4),[])


class LayerTests(unittest.TestCase):
    """The layer sits beside a strategy. It may add a note and nothing else."""
    NOW=datetime(2026,6,30,20,tzinfo=IST)

    def test_existing_setup_is_unchanged_apart_from_the_note(self):
        item=dict(id='1',segment='NSE_EQ',symbol='TEST',instrument='EQUITY',tick_size=.05)
        df=wave(FAILED)
        plain=te.chart(df,'daily',item,self.NOW,set(),layered=False)
        layered=te.chart(df,'daily',item,self.NOW,set())
        self.assertEqual(plain,{k:v for k,v in layered.items() if k!='layers'})
        row=dict(symbol='TEST',direction='BUY',entry=110,sl=105,t1=117.5,t2=122.5,reasons=['Existing rule'],status='Existing status')
        before,after=(te.card(dict(row,charts=[c]),'swing-trades',self.NOW,{}) for c in (plain,layered))
        self.assertEqual({k:v for k,v in before.items() if k!='layers'},{k:v for k,v in after.items() if k!='layers'})
        self.assertEqual(before['layers'],[])
        self.assertIn(('against','Strong bull trap at ₹110 on the daily chart'),[(x['tone'],x['text']) for x in after['layers']])

    def test_the_same_trap_supports_a_sell_setup(self):
        item=dict(id='1',segment='NSE_EQ',symbol='TEST',instrument='EQUITY',tick_size=.05)
        c=te.chart(wave(FAILED),'daily',item,self.NOW,set())
        self.assertEqual([x['tone'] for x in traps.notes([c],'SELL') if 'trap' in x['text']],['with'])

    def test_short_or_unusable_charts_give_no_note(self):
        item=dict(id='1',segment='NSE_EQ',symbol='TEST',instrument='EQUITY',tick_size=.05)
        self.assertEqual(traps.notes([te.chart(None,'daily',item,self.NOW,set()),te.chart(wave([]).iloc[:30],'daily',item,self.NOW,set())],'BUY'),[])


class ResearchChartTests(unittest.TestCase):
    """Stock Research sends the layer with every timeframe and keeps what it already sent."""
    def test_chart_carries_traps_and_levels(self):
        df=with_trap(history())
        with tempfile.TemporaryDirectory() as d, patch.object(market,'history',return_value=df):
            board=Dashboard(d)
            out=board.chart('RELIANCE','1d',next(iter(analysis.swing.STRATS)),next(iter(analysis.EXIT_LABELS)))
        extra=out['layers']
        self.assertEqual(extra['traps'][-1]['kind'],'Bull trap')
        self.assertEqual(extra['traps'][-1]['time'],int(df.index[-1].timestamp()))
        self.assertIn(extra['traps'][-1]['time'],{x['time'] for x in out['candles']})
        self.assertTrue([x for x in extra['levels'] if x['grade']=='Strong'])
        self.assertTrue({'candles','read','signals','trades'}<=set(out))
        self.assertEqual(extra['measured'],traps.MEASURED)
        self.assertEqual(traps.read(df,'5m')['measured'],traps.UNMEASURED)
        json.dumps(extra,allow_nan=False)


if __name__=='__main__':
    unittest.main()