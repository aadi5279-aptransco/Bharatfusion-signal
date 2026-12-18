"""Expiry-day traps (insights/expiry/traps.py): each rule fires on its pattern and stays quiet on the honest version."""
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import traps as T

DAY = '2026-12-15'


def candles(rows, day=DAY, start='09:15'):
    """rows: (open, high, low, close, volume) per five-minute candle from `start`."""
    idx = pd.date_range(f'{day} {start}', periods=len(rows), freq='5min', tz=IST)
    return pd.DataFrame(rows, columns=['open', 'high', 'low', 'close', 'volume'], index=idx, dtype=float)


def flat(n, price=98., v=100.):
    return [(price, price+.3, price-.3, price, v)]*n


def now_of(f):
    return f.index[-1]+pd.Timedelta(minutes=5)


def rules(found):
    return [(t['rule'], t['side']) for t in found]


class LevelTrapTests(unittest.TestCase):
    def test_fake_break_of_yesterdays_high(self):
        f = candles(flat(12)+[(98, 101, 97.8, 99.6, 100), (99.6, 99.8, 98.5, 99, 100)])
        got = T.find(f, now_of(f), levels={'PDH': 100.})
        self.assertIn(('Fake break of a key level', 1), rules(got))
        self.assertIn("yesterday's high 100", got[0]['text'])
        held = candles(flat(12)+[(98, 101, 97.8, 100.6, 100), (100.6, 101.2, 100.2, 100.9, 100)])
        self.assertEqual(T.find(held, now_of(held), levels={'PDH': 100.}), [])

    def test_fake_break_of_last_weeks_low(self):
        f = candles(flat(12, 102)+[(102, 102.2, 99, 100.6, 100), (100.6, 101, 100.4, 100.8, 100)])
        got = T.find(f, now_of(f), levels={'PWL': 100.})
        self.assertEqual(rules(got), [('Fake break of a key level', -1)])
        self.assertIn("last week's low", got[0]['text'])

    def test_a_level_lost_long_ago_is_not_a_fake_break(self):
        f = candles(flat(12, 101)+[(101, 101.2, 99, 99.5, 100)]+flat(7, 99.5))
        self.assertEqual(T.find(f, now_of(f), levels={'PDH': 100.}), [])

    def test_stop_hunt_and_pin_at_the_call_wall(self):
        f = candles(flat(12, 24480)+[(24480, 24512, 24470, 24490, 100), (24490, 24495, 24480, 24488, 100)])
        got = rules(T.find(f, now_of(f), walls={'call': 24500}))
        self.assertIn(('Stop hunt at the OI wall', 1), got)
        self.assertIn(('Pinned at the OI wall', 1), got)
        far = rules(T.find(f, now_of(f), walls={'call': 24700, 'put': 24000}))
        self.assertEqual(far, [])

    def test_premium_collapse(self):
        f = candles(flat(30, 24480))
        got = T.find(f, now_of(f), straddle=180., first=dict(straddle=210., spot=24470., time='09:45'))
        self.assertEqual(rules(got), [('Premium collapse', 0)])
        moved = T.find(f, now_of(f), straddle=180., first=dict(straddle=210., spot=24300., time='09:45'))
        self.assertEqual(moved, [])

    def test_two_sided_stop_hunt(self):
        first3 = [(100, 101, 99, 100, 300)]*3
        f = candles(first3+flat(4, 100)+[(100, 101.6, 99.8, 100.4, 100)]+flat(3, 100.2)+[(100, 100.2, 98.5, 99.6, 100)]+flat(2, 100))
        got = T.find(f, now_of(f), levels={'ORH': 101., 'ORL': 99.})
        self.assertIn(('Two-sided stop hunt', 0), rules(got))
        one = candles(first3+flat(4, 100)+[(100, 101.6, 99.8, 100.4, 100)]+flat(3, 100.2))
        self.assertNotIn(('Two-sided stop hunt', 0), rules(T.find(one, now_of(one), levels={'ORH': 101., 'ORL': 99.})))


class VolumeTrapTests(unittest.TestCase):
    def push(self, last_volume):
        rows = [(100, 100.5, 99.5, 100, 5000)]*3                     # opening auction: not compared
        rows += flat(6, 100, 200)
        rows += [(100, 102, 99.9, 101.8, 1000), (101.8, 102.5, 101.5, 102, 400)]   # push to the first high 102.5
        rows += [(102, 102.1, 101, 101.2, 200)]*4                       # pullback
        rows += [(101.2, 103, 101.1, 102.8, last_volume)]               # new high of the day
        return candles(rows)

    def test_weaker_volume_at_a_new_high(self):
        f = self.push(600)
        got = T.find(f, now_of(f), vol=f)
        self.assertEqual(rules(got), [('Weaker volume at a new extreme', 1)])
        self.assertIn('40% smaller', got[0]['text'])
        self.assertEqual(T.find(self.push(1200), now_of(f), vol=self.push(1200)), [])

    def test_index_reads_its_futures_volume(self):
        f = self.push(600)
        index = f.assign(volume=0.)                                     # Dhan index candles carry no volume
        fut = f.assign(open=f.open+40, high=f.high+40, low=f.low+40, close=f.close+40)
        self.assertEqual(T.find(index, now_of(f), vol=None), [])
        self.assertEqual(rules(T.find(index, now_of(f), vol=fut)), [('Weaker volume at a new extreme', 1)])

    def test_new_low_on_weaker_selling(self):
        rows = [(100, 100.5, 99.5, 100, 5000)]*3+flat(6, 100, 200)
        rows += [(100, 100.1, 98, 98.2, 1000), (98.2, 98.5, 97.5, 98, 300)]
        rows += [(98, 99, 97.9, 98.8, 200)]*4
        rows += [(98.8, 98.9, 97, 97.2, 500)]
        f = candles(rows)
        self.assertEqual(rules(T.find(f, now_of(f), vol=f)), [('Weaker volume at a new extreme', -1)])

    def spike(self, after):
        rows = [(100, 100.4, 99.6, 100, 100)]*25
        rows += [(100, 101.6, 99.9, 101.4, 400)]                        # 4x volume, range above one ATR
        return candles(rows+after)

    def test_volume_spike_not_followed(self):
        f = self.spike([(101.4, 101.5, 100.5, 100.6, 150), (100.6, 100.8, 100.2, 100.4, 120)])
        got = T.find(f, now_of(f), vol=f)
        self.assertEqual(rules(got), [('Volume spike not followed', 1)])
        followed = self.spike([(101.4, 102, 101.3, 101.9, 150), (101.9, 102.3, 101.8, 102.2, 120)])
        self.assertEqual(T.find(followed, now_of(followed), vol=followed), [])

    def test_against_picks_the_blocked_side(self):
        traps = [dict(rule='a', side=1), dict(rule='b', side=-1), dict(rule='c', side=0)]
        self.assertEqual([t['rule'] for t in T.against(traps, 1)], ['a', 'c'])
        self.assertEqual([t['rule'] for t in T.against(traps, -1)], ['b', 'c'])

    def test_shown_only_rules_never_block(self):
        traps = [dict(rule='a', side=1), dict(rule='c', side=0)]
        with mock.patch.object(T, 'SHOWN_ONLY', ('a',)):
            self.assertEqual([t['rule'] for t in T.against(traps, 1)], ['c'])


class DecideTests(unittest.TestCase):
    """The rule written before the back-test was read: shown only when blocked moments did better by more than one SE."""

    def result(self, nifty, shares):
        def block(rules):
            return dict(pairs=1000, all_mean=-5.0, rules=rules)
        return dict(nifty=dict(EARLIER=dict(option_60m=block(nifty)), LATER=dict(option_60m=block({}))),
                    shares=dict(EARLIER=dict(price_60m_bps=block(shares)), LATER=dict(price_60m_bps=block({}))))

    def test_decision(self):
        from insights.expiry import trap_study as TS
        nifty = {'Fake break of a key level': dict(n=200, diff=-3.0, se=1.0),
                 'Premium collapse': dict(n=80, diff=2.5, se=1.0),
                 'Two-sided stop hunt': dict(n=12, diff=9.0, se=4.0),
                 'Weaker volume at a new extreme': dict(n=500, diff=9.0, se=1.0)}      # NIFTY volume is not the yardstick
        shares = {'Weaker volume at a new extreme': dict(n=400, diff=-1.0, se=.5),
                  'Volume spike not followed': dict(n=300, diff=.4, se=.5)}
        shown, verdicts = TS.decide(self.result(nifty, shares))
        self.assertEqual(shown, ['Premium collapse'])
        text = '\n'.join(verdicts)
        self.assertIn('Stop hunt at the OI wall: cannot be tested', text)
        self.assertIn('Two-sided stop hunt: only 12', text)
        self.assertIn('Volume spike not followed: blocked moments did about the same', text)
        self.assertEqual(len(verdicts), len(T.RULES))
        rows = TS.summary(dict(self.result(nifty, shares), verdicts=verdicts))['rows']
        self.assertEqual([r['rule'] for r in rows], list(T.RULES)+['Any trap'])
        self.assertEqual(rows[0]['nifty_earlier']['n'], 200)


if __name__ == '__main__':
    unittest.main()
