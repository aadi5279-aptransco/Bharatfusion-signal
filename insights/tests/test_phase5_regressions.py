"""Failures found during Phase 5. Broker fault tests never contact an external service."""
from datetime import datetime
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from urllib.error import HTTPError

import numpy as np
import pandas as pd

from insights.alpha.challengers import raw_scores
from insights.alpha.lab_data import NAMES, structure
from insights.config import IST
from insights.data_layer.history import HistoryStore, validate
from insights.data_layer.transport import DataError, LIMITS, Transport
from insights.indicators import add_features, clean_bars
from insights.tests.test_research_benchmarks import session


def clock(value):
    return datetime.fromisoformat('2026-11-18T' + value).replace(tzinfo=IST)


def response(times):
    return dict(timestamp=[t.timestamp() for t in times], open=[100]*len(times),
                high=[101]*len(times), low=[99]*len(times), close=[100]*len(times),
                volume=[0]*len(times))


def transport(folder, sender, sleep=None):
    return Transport(folder, lambda: ('fixture', 'fixture-token'), sender=sender,
                     buckets={k: Mock() for k in LIMITS}, sleep=sleep or Mock())


def frame():
    rng = np.random.default_rng(5)
    close = 300 + rng.normal(size=240).cumsum()
    return pd.DataFrame(dict(open=close, high=close+rng.uniform(.1,2,240),
                             low=close-rng.uniform(.1,2,240), close=close, volume=120.),
                        index=pd.date_range(clock('09:15'), periods=240, freq='5min'))


class Phase5Regressions(TestCase):
    def test_rewind_cached_intraday_and_daily(self):
        for period, path, times, before, after, expected in [
            (5, '/charts/intraday', [clock('10:15'),clock('10:20'),clock('10:25')],
             clock('10:24'),clock('11:00'),1),
            (1440,'/charts/historical',[clock('00:00')],clock('15:39'),clock('15:40'),0)
        ]:
            with self.subTest(period=period), TemporaryDirectory() as folder:
                sender=Mock(return_value=response(times))
                store=HistoryStore(transport(folder,sender))
                query=dict(fromDate='2026-11-18',toDate='2026-11-19',interval=str(period),securityId='test')
                self.assertEqual(len(store.fetch(path,query,after)['data']['timestamp']),len(times))
                second=HistoryStore(store.transport).fetch(path,query,before)
                self.assertEqual(len(second['data']['timestamp']),expected,'cache replay exposed a later close')
                self.assertEqual(sender.call_count,1)

    def test_zero_volume_count_uses_unique_bars(self):
        _,quality=validate(response([clock('10:15')]*2),5,clock('10:25'))
        self.assertEqual((quality['valid'],quality['identical_duplicates'],quality['zero_volume']),(1,1,1))

    def test_model_features_and_inference_at_decision(self):
        bars=session('2026-11-18').bars
        i=35
        raw=dict(direction='BUY',rule_score=68,patterns=['Hammer'],known_at=bars[i].closed_at.isoformat())
        short=structure(bars[:i+1],raw)
        full=structure(bars,raw)
        model=dict(kind='logistic',linear=dict(centre=[0.]*len(NAMES),scale=[1.]*len(NAMES),
                                                beta=[.01]*len(NAMES),bias=0.))
        self.assertTrue(np.array_equal(raw_scores(model,np.array([short[0]]))[0],
                                       raw_scores(model,np.array([full[0]]))[0]),'model probability changed at t')
        self.assertEqual(short[:2],full[:2])
        np.testing.assert_array_equal(short[2],full[2])

    def test_empty_and_error_envelopes_fail_closed(self):
        for obj in ({},{'errorCode':'DH-901','errorMessage':'private payload'}):
            with self.subTest(obj=tuple(obj)),TemporaryDirectory() as folder:
                wire=transport(folder,Mock(return_value=obj))
                with self.assertRaises(DataError) as caught:
                    wire.request('GET','/profile')
                self.assertNotIn('private payload',str(caught.exception))
                self.assertIsNone(wire.last_success)

    def test_retry_after_is_not_shortened(self):
        rate=HTTPError('',429,'limited',{'Retry-After':'61'},None)
        with TemporaryDirectory() as folder:
            sleep=Mock()
            wire=transport(folder,Mock(side_effect=[rate,{'ok':True}]),sleep)
            self.assertEqual(wire.request('GET','/profile'),{'ok':True})
            self.assertGreaterEqual(sleep.call_args.args[0],61)

    def test_infinite_volume_is_invalid(self):
        data=frame()
        data.iloc[-1,data.columns.get_loc('volume')]=np.inf
        with self.assertRaises(ValueError):
            clean_bars(data)

    def test_indicator_parity_and_warmups(self):
        try:
            import talib
        except ImportError:
            self.skipTest('Install requirements-phase5.txt to run the independent reference')
        data=frame()
        for flat in (False,True):
            if flat:
                data.loc[:,['open','high','low','close']]=100.
            got=add_features(data)
            close,high,low=(data[k].to_numpy() for k in ('close','high','low'))
            reference={f'ema{n}':talib.EMA(close,n) for n in (9,20,21,50,200)}
            reference.update(atr=talib.ATR(high,low,close,14), adx=talib.ADX(high,low,close,14))
            for name,want in reference.items():
                with self.subTest(name=name,flat=flat):
                    np.testing.assert_allclose(got[name].to_numpy(),want,rtol=1e-11,atol=1e-10,equal_nan=True)
