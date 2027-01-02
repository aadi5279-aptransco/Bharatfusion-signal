"""The gap study may not look ahead, must refuse trades nobody could make, and may not talk itself into a strategy."""
import unittest

import numpy as np
import pandas as pd

from insights import gap_study as study
from insights.config import IST
from insights.data_layer.transport import DataError


def days(count=300):
    rng=np.random.default_rng(2);c=100*np.exp(np.cumsum(rng.normal(0,.01,count)));o=c*(1+rng.normal(0,.003,count))
    return pd.DataFrame(dict(open=o,high=np.maximum(o,c)*1.01,low=np.minimum(o,c)*.99,close=c,volume=rng.integers(1e5,1e6,count).astype(float)),
                        index=pd.bdate_range('2025-01-01',periods=count).strftime('%Y-%m-%d'))


class StudyTests(unittest.TestCase):
    def test_morning_history_uses_only_earlier_days(self):
        d=days();whole=study.history_features(d);k=d.index[250];changed=d.copy();changed.loc[k:]*=3
        pd.testing.assert_series_equal(whole.loc[k],study.history_features(changed).loc[k])

    def test_afternoon_snapshot_ignores_candles_after_ten_to_three(self):
        i=pd.DatetimeIndex([pd.Timestamp(d,tz=IST)+pd.Timedelta(minutes=555+5*k) for d in ('2026-12-08','2026-12-09') for k in range(75)]);n=len(i)
        f=pd.DataFrame(dict(open=100+np.arange(n)*.1,high=101+np.arange(n)*.1,low=99+np.arange(n)*.1,close=100.05+np.arange(n)*.1,volume=1000.),index=i)
        late=f.copy();late.loc[late.index.hour*60+late.index.minute>=study.DECISION,['open','high','low','close','volume']]*=5
        seen=['day_open','high','low','last','volume','vwap','hour_ago','noon','bars']
        pd.testing.assert_frame_equal(study.day_rows(f)[seen],study.day_rows(late)[seen])
        self.assertEqual(study.day_rows(f).next_open.iloc[0],f.open.iloc[75]);self.assertTrue(np.isnan(study.day_rows(f).next_open.iloc[1]))

    def test_untradeable_rows_and_corporate_actions_do_not_count(self):
        t=pd.DataFrame(dict(chg=[.10,.10,.03,.03],off_high=[0.,-.02,0.,0.],locked=[0.,0.,1.,0.],entry=[110.,110,103,103],next_open=[121.,111,104,51.5],next_official_open=[121.,111,104,51.5]))
        self.assertEqual(study.tradeable(t).tolist(),[False,True,False,True])       # At the 10% circuit; fine; locked; fine.
        r=study.outcome(t);self.assertTrue(np.isnan(r[3]));self.assertAlmostEqual(r[1],111/110-1-study.COST)

    def test_no_method_is_called_a_strategy_unless_it_clearly_pays(self):
        row=lambda low,t,up,down,days=160: dict(days=days,trades=700,low_pct=low,t=t,gap_2_pct=up,gap_down_2_pct=down)
        self.assertEqual(study.choose(dict(a=row(-.1,1.4,10,5),b=row(-.2,.1,15,7))),('b','watchlist only'))
        self.assertEqual(study.choose(dict(a=row(.05,2.4,10,5),b=row(-.2,.1,15,7))),('a','trade candidate'))
        self.assertEqual(study.choose(dict(a=row(.05,9.,30,0,days=20),b=row(-.2,.1,15,7)))[0],'b')      # Too few days to count.

    def test_download_waits_after_a_refusal_instead_of_giving_up(self):
        said,slept,calls=[],[],[0];clock=[1000.]
        wait=study.Patience(said.append,first=300,sleep=lambda s:(slept.append(s),clock.__setitem__(0,clock[0]+s)))
        def request():
            calls[0]+=1
            if calls[0]<3: raise DataError('limit',code='HTTP_429')
            return 'ok'
        from unittest.mock import patch
        with patch.object(study.time,'monotonic',lambda: clock[0]):
            self.assertEqual(wait(request),'ok')
            # Inside the pretend clock: the real one counts from the PC's start, so this line hung for half an hour after a restart.
            with self.assertRaises(DataError): wait(lambda: (_ for _ in ()).throw(DataError('no',code='DH-905')))
        self.assertAlmostEqual(sum(slept),900,delta=5);self.assertEqual(len(said),2)     # 5 minutes, then 10.


if __name__=='__main__':
    unittest.main()