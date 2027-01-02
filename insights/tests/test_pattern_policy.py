"""Only a recorded pass may release entry levels."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from insights import pattern_policy as policy, tab_evidence as te
from insights.config import IST


def row(**change):
    return dict(dict(timeframe='daily', pattern='Doji', direction='BUY', trades=200, win_rate=.5, expectancy_r=.2, profit_factor=1.4,
                     holdout_trades=30, holdout_expectancy_r=.1, enabled=True, reasons=[]), **change)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'policy.json'
        patcher = patch.object(policy, 'PATH', self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, *rows, rules=None):
        policy.write(rows, rules or policy.current_rules(), dict(first='2016-11-01'))

    def test_missing_or_damaged_record_enables_nothing(self):
        self.assertFalse(policy.record('Doji', 'BUY', 'daily')['enabled'])
        self.path.write_text('{"version":"pattern-policy-1","rows":', 'utf-8')
        self.assertFalse(policy.record('Doji', 'BUY', 'daily')['enabled'])

    def test_a_pass_applies_only_to_its_own_side_and_timeframe(self):
        self.save(row())
        self.assertTrue(policy.record('Doji', 'BUY', 'daily')['enabled'])
        self.assertFalse(policy.record('Doji', 'SELL', 'daily')['enabled'])
        self.assertFalse(policy.record('Doji', 'BUY', '5m')['enabled'])

    def test_changed_pattern_rules_cancel_an_old_pass(self):
        self.save(row(), rules='0'*64)
        r = policy.record('Doji', 'BUY', 'daily')
        self.assertFalse(r['enabled'])
        self.assertIn('changed', r['label'])

    def test_levels_need_a_pass(self):
        index = pd.date_range('2026-11-02', periods=30, tz=IST)
        frame = pd.DataFrame(dict(open=100., high=101., low=99., close=100.5, volume=1000.), index=index)
        p = dict(pattern='Doji', direction='BUY', timeframe='daily', geometry_confirmed=True, score=80, time=index[-1].isoformat(), available_at=index[-1].isoformat())
        item = dict(id='1', symbol='A', segment='NSE_EQ', instrument='EQUITY', tick_size=.05)
        self.assertIsNone(te.pattern_plan(p, item, frame, index[-1]))
        self.save(row(enabled=False, reasons=['Loses money after costs']))
        self.assertIsNone(te.pattern_plan(p, item, frame, index[-1]))
        self.save(row(trades=201))
        plan = te.pattern_plan(p, item, frame, index[-1])
        self.assertLess(plan['sl'], plan['entry'])

    def test_saved_summary_holds_no_candles(self):
        self.save(dict(row(), bars=[1, 2], isin='INE000A01012'))
        saved = json.loads(self.path.read_text('utf-8'))
        self.assertEqual(set(saved['rows'][0]), {'timeframe', 'pattern', 'direction', 'trades', 'win_rate', 'expectancy_r', 'profit_factor',
                                                 'holdout_trades', 'holdout_expectancy_r', 'enabled', 'reasons'})


if __name__ == '__main__':
    unittest.main()