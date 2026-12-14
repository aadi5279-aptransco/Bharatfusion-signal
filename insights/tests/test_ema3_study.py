"""The past-data test of the Triple EMA strategy. All prices are made up."""
import unittest

import numpy as np
import pandas as pd

from insights import ema3_study as study
from insights import triple_ema_results
from insights.strategies import triple_ema as rule
from insights.tests.test_triple_ema import candles
from insights.tests.test_triple_ema_finder import breakout

SHARE=dict(id='1',symbol='MADE',instrument='EQUITY')


def rising():
    full=breakout();return candles(full+list(full[-1]+1.5*np.arange(1,40)))


class Study(unittest.TestCase):
    def test_an_index_and_a_share_with_the_same_number_keep_separate_files(self):
        self.assertNotEqual(study.name(dict(id='13',instrument='INDEX')),study.name(dict(id='13',instrument='EQUITY')))

    def test_entry_is_the_open_after_the_signal_and_the_target_pays_three(self):
        f=rising();found=[r for r in study.trades(SHARE,f,'1H') if r['side']=='BUY'];self.assertEqual(len(found),1)
        r=found[0];i=f.index.get_loc(r['at']);signal=next(x for x in rule.setups(f,'BUY') if x['signal'] is not None)
        self.assertEqual(i,signal['signal']);self.assertAlmostEqual(r['risk'],(f.open.iloc[i+1]-signal['stop'])/f.open.iloc[i+1])
        self.assertAlmostEqual(r['A'],3);self.assertEqual(r['why'],'3R');self.assertTrue(r['first'])

    def test_the_comparison_enters_other_shares_at_the_same_moment(self):
        f=rising();t=pd.DataFrame([r for r in study.trades(SHARE,f,'1H') if r['side']=='BUY'])
        falling=candles(list(500-.5*np.arange(len(f))));rng=lambda: np.random.default_rng(1)
        self.assertTrue(falling.index.equals(f.index))
        # The other share falls, so the same Buy trade is stopped there. The share itself is never its own comparison.
        got=study.by_chance(t,[('MADE',[f]),('FALLING',[falling])],rng());self.assertEqual(len(got),1);self.assertAlmostEqual(got[0],-1,places=2)
        self.assertTrue(np.isnan(study.by_chance(t,[('MADE',[f])],rng())[0]))
        # A share without that candle cannot be compared.
        self.assertTrue(np.isnan(study.by_chance(t,[('FALLING',[falling.drop(t['at'].iloc[0])])],rng())[0]))

    def test_costs_are_taken_from_every_trade_and_a_thin_stop_costs_more(self):
        when=pd.Timestamp('2024-03-04 10:15',tz=study.IST)
        t=pd.DataFrame([dict(at=when+pd.Timedelta(days=7*k),side='BUY',risk=risk,A=1.,first=True) for k,risk in enumerate((.036,.018))])
        s=study.summary(t,'A',study.EARLIER);self.assertEqual(s['trades'],2);self.assertAlmostEqual(s['net_r'],1-(.1+.2)/2);self.assertEqual(s['won'],100.)
        self.assertEqual(study.summary(t,'A',study.LATER),dict(trades=0))

    def test_the_tab_states_the_loss(self):
        told=triple_ema_results.TESTED;self.assertIn('lost money',told['summary'])
        for r in told['rows']:
            self.assertEqual(set(r),{'name','period','exit','trades','won','net_r','low_r','high_r','chance_r'});self.assertLessEqual(r['low_r'],r['net_r']);self.assertLessEqual(r['net_r'],r['high_r'])


if __name__=='__main__':
    unittest.main()