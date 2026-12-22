"""The research laboratory on synthetic markets: leaks must stop it, and statistics must not reward noise."""
from dataclasses import replace
from datetime import datetime, timedelta
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from insights.alpha.lab_data import NAMES, Example, Signal
from insights.config import IST
from insights.exchange_calendar import session_kind
from insights import phase5_daily_lab as lab, phase5_swing as ps


def sessions(start, n):
    d, out = datetime.fromisoformat(start).date(), []
    while len(out) < n:
        if session_kind(d) == 'REGULAR':
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def signal(day, end, value=0., r=1.):
    at = datetime.fromisoformat(day).replace(hour=15, minute=40, tzinfo=IST)
    vector = tuple([value]+[0.]*(len(NAMES)-1))
    return Signal(Example('INE000A01012', day, at, np.zeros((100, 5)), ('Doji',), ()), vector, 'RANGE',
                  dict(patterns=['Doji'], rule_score=80.), dict(status='RESOLVED', net_r=r, end=end+'T15:40:00+05:30'), 0)


class LeakTests(unittest.TestCase):
    def test_a_label_that_ends_inside_the_test_period_stops_the_run(self):
        rows = [signal('2024-06-20', '2024-07-03')]
        with self.assertRaisesRegex(AssertionError, 'overlaps test block'):
            lab.fit(rows, [], ['2024-06-20'], ['2024-07-01', '2024-07-02'])
        lab.assert_no_leak([signal('2024-06-10', '2024-06-24')], ['2024-07-01'])

    def test_training_on_test_dates_is_refused(self):
        with self.assertRaises(AssertionError):
            lab.assert_no_leak([signal('2024-07-02', '2024-07-08')], ['2024-07-01', '2024-07-02', '2024-07-31'])

    def test_walk_forward_folds_keep_the_embargo(self):
        days = sessions('2016-11-01', 2000)
        for train, test in lab.folds(days):
            self.assertGreater(ps.day_gap(train[-1], test[0]), lab.PURGE_DAYS)
            self.assertFalse(set(train) & set(test))

    def test_overlong_labels_are_dropped_and_counted(self):
        keep, dropped = lab.usable([signal('2024-01-01', '2024-01-10'), signal('2024-01-01', '2024-03-10')])
        self.assertEqual((len(keep), dropped), (1, 1))

    def test_development_refuses_holdout_candles(self):
        with patch.object(lab, 'prepare', return_value=dict(panel={}, results={1: {}}, days=[lab.HOLDOUT_START], rows=[])):
            with self.assertRaisesRegex(AssertionError, 'Hold-out candles'):
                lab.develop([])


class StatisticsTests(unittest.TestCase):
    def test_block_test_rejects_noise_and_finds_an_edge(self):
        days = sessions('2020-01-01', 600)
        rng = np.random.default_rng(4)
        noise, edge = rng.normal(0, 1, 600), rng.normal(.3, 1, 600)
        self.assertGreater(lab.block_test(noise-noise.mean(), days, days)[3], .2)
        self.assertLess(lab.block_test(edge, days, days)[3], .01)

    def test_holm_is_monotone_and_counts_every_test(self):
        rows = [dict(p=.01), dict(p=.04), dict(p=.03), dict(p=None)]
        lab.holm(rows, 'p')
        self.assertEqual([r.get('p_adjusted') for r in rows], [.03, .06, .06, None])

    def test_calibration_error_of_known_probabilities(self):
        rng = np.random.default_rng(1)
        p = rng.uniform(.2, .8, 5000)
        wins = rng.random(5000) < p
        good = lab.calibration(list(zip(p, np.where(wins, 1., -1.))))
        bad = lab.calibration(list(zip(p, np.where(rng.random(5000) < .2, 1., -1.))))
        self.assertLess(good['ece'], .05)
        self.assertGreater(bad['ece'], .2)

    def test_random_strategies_do_not_pass_selection(self):
        days = sessions('2020-01-01', 400)
        rng = np.random.default_rng(8)
        names = [f's{i}' for i in range(12)]
        returns = {k: dict(zip(days, rng.normal(0, .01, 400))) for k in names+['rules']}
        out = lab.compare(days, returns, ['rules'], names)
        self.assertLess(out['best_that_trades']['deflated_sharpe'], .95)
        self.assertGreater(out['best_of_all_vs_benchmark']['rules']['p'], .05)

    def test_summary_is_plain_arithmetic(self):
        rows = [dict(net_r=r, isin='A', exit_day=str(i)) for i, r in enumerate((1., -1., -1., 2.))]
        s = lab.summary(rows)
        self.assertEqual((s['trades'], s['win_rate'], s['expectancy_r'], s['profit_factor'], s['max_drawdown_r']), (4, .5, .25, 1.5, 2.))


class ApprovalTests(unittest.TestCase):
    good = dict(pattern='Doji', direction='BUY', trades=400, dates=200, expectancy_r=.2, p_adjusted=.01, excess_p_adjusted=.01)
    stress = {k: {'Doji|BUY': dict(expectancy_r=.1)} for k in ('double_costs', 'one_session_late')}
    held = dict(patterns=[dict(pattern='Doji', direction='BUY', trades=40, expectancy_r=.1)])
    paper = {'Doji|BUY': dict(trades=10_000, expectancy_r=.1)}

    def decide(self, row=None, stress=None, held=None, paper=None):
        return lab.approve_patterns([dict(self.good, **(row or {}))], stress or self.stress, held or self.held, paper)[0]

    def test_every_gate_is_necessary(self):
        self.assertTrue(self.decide(paper=self.paper)['enabled'])
        for change in (dict(trades=99), dict(dates=49), dict(expectancy_r=-.1), dict(p_adjusted=.2), dict(excess_p_adjusted=.2), dict(direction='SELL')):
            self.assertFalse(self.decide(change, paper=self.paper)['enabled'], change)
        self.assertFalse(self.decide(stress=dict(self.stress, double_costs={}), paper=self.paper)['enabled'])
        for trades, r in ((5, .1), (40, -.1)):
            lost = dict(patterns=[dict(pattern='Doji', direction='BUY', trades=trades, expectancy_r=r)])
            self.assertFalse(self.decide(held=lost, paper=self.paper)['enabled'])

    def test_history_alone_never_enables_a_pattern(self):
        row = self.decide()
        self.assertTrue(row['historical_pass'])
        self.assertFalse(row['enabled'])
        self.assertEqual(row['reasons'], ['No completed paper-forward record'])


class LedgerTests(unittest.TestCase):
    def report(self, **change):
        return dict(dict(version='v', code_hash=lab.code_hash(), data_hash='d', spec={}, holdout_start=lab.HOLDOUT_START, last='2025-11-28',
                         patterns=[dict(trades=5), dict(trades=0)], weekly_patterns=[dict(trades=1)]), **change)

    def test_studies_are_counted_once_and_unsuccessful_ones_stay(self):
        with tempfile.TemporaryDirectory() as root:
            lab.record_development(self.report(), root)
            lab.record_development(self.report(), root)
            lab.record_development(self.report(data_hash='e'), root)
            n = lab.experiment_count(root)
            self.assertEqual((n['studies'], n['model_trials'], n['pattern_tests'], n['holdout_openings']), (2, 2*len(lab.STRATEGIES), 4, 0))
            self.assertTrue(n['ledger_verified'])

    def test_changed_code_cannot_open_the_holdout(self):
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(ValueError, 'Run development again'):
            lab.holdout([], self.report(code_hash='old'), {}, root=root)

    def test_a_finished_holdout_is_returned_not_repeated(self):
        with tempfile.TemporaryDirectory() as root:
            r = self.report()
            identity = dict(code_hash=r['code_hash'], data_hash='d', start=lab.HOLDOUT_START, end=lab.HOLDOUT_END)
            book = lab.ledger(root)
            with book.transaction() as db:
                book.append(db, 'x/result', 'HOLDOUT_RESULT', 'study', lab.HOLDOUT_START, dict(identity=identity, evaluation=1))
            with patch.object(lab, 'prepare', side_effect=AssertionError('opened again')):
                self.assertEqual(lab.holdout([], r, {}, root=root)['evaluation'], 1)

    def test_holdout_with_an_index_benchmark_finishes_and_is_saved(self):
        """The index has returns but no trades. This once stopped the run after the opening was recorded."""
        day = lab.HOLDOUT_START
        names = ('rules', 'logistic_filter', *lab.STRATEGIES, 'random_entry', 'buy_hold')
        returns = {k: {day: 0.} for k in (*names, 'nifty')}
        returns['logistic/cautious'] = {}      # Stayed in cash; it must still be listed.
        later = dict(panel={}, results={1: {}, -1: {}}, days=[day], rows=[], found={})
        with tempfile.TemporaryDirectory() as root, patch.object(lab, 'prepare', return_value=later), patch.object(lab, 'fit', return_value={}), \
             patch.object(lab, 'choose', return_value=({}, {})), patch.object(lab, 'simulate_all', return_value=(returns, {k: [] for k in names})), \
             patch.object(lab, 'weekly_table', return_value=[]), patch.object(lab, 'intraday_tables', return_value={}), \
             patch.object(lab, 'pattern_stress', return_value={}), patch.object(lab, 'lookahead_check', return_value=dict(status='PASS')):
            body = lab.holdout([], self.report(), dict(rows=[], days=[], examples=[]), progress=lambda m: None, root=root)
            self.assertEqual(sorted(body['strategies']), sorted(returns))
            self.assertEqual(lab.saved_holdout(root), body)
            self.assertEqual(lab.experiment_count(root)['holdout_openings'], 1)


if __name__ == '__main__':
    unittest.main()