"""The self-correction replay: limits fire on time, nothing is learned from the future, and the record is complete."""
from dataclasses import replace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from insights import phase5_selfcorrect as sc
from insights.alpha.model_lab import POLICY
from insights.tests.test_phase5_daily_lab import sessions, signal


def trade(isin, day, end, r):
    s = signal(day, end, r=r)
    return replace(s, example=replace(s.example, isin=isin))


class BookTests(unittest.TestCase):
    def test_at_most_three_positions_and_never_two_in_one_stock(self):
        book = sc.Book()
        day = '2024-01-01'
        offers = [(trade(f'INE{i}', day, '2024-01-05', 1.), .6, float(i)) for i in range(5)]
        book.offer([*offers, offers[4]])
        self.assertEqual([s.example.isin for s in book.taken], ['INE4', 'INE3', 'INE2'])
        self.assertEqual(len(book.taken), POLICY.max_positions)

    def test_a_result_is_known_only_after_its_last_day(self):
        book = sc.Book()
        book.offer([(trade('A', '2024-01-01', '2024-01-05', 1.), .6, 1.)])
        self.assertEqual(book.close('2024-01-05'), [])
        self.assertEqual(len(book.close('2024-01-08')), 1)


class MonitorTests(unittest.TestCase):
    def test_drawdown_limit(self):
        losing = [(trade('A', f'2024-01-{i:02d}', f'2024-01-{i:02d}', -1.), .5) for i in range(1, 7)]
        self.assertIsNone(sc.breach(losing[:5], ['2024-01-01']))
        self.assertIn('Drawdown', sc.breach(losing, ['2024-01-01']))

    def test_old_losses_leave_the_window(self):
        losing = [(trade('A', f'2024-01-{i:02d}', f'2024-01-{i:02d}', -1.), .5) for i in range(1, 7)]
        self.assertIsNone(sc.breach(losing, ['2024-01-05']))

    def test_overconfident_model_is_withdrawn_without_a_drawdown(self):
        rows = [(trade('A', f'2024-01-{1+i//2:02d}', f'2024-01-{1+i//2:02d}', 1. if i % 2 else -1.), .9) for i in range(40)]
        self.assertIn('Calibration', sc.breach(rows, ['2024-01-01']))
        self.assertIsNone(sc.breach([(s, .5) for s, _ in rows], ['2024-01-01']))


class ReplayTests(unittest.TestCase):
    """Stand-in models take every signal whose first feature has the sign they were trained to like."""
    @classmethod
    def setUpClass(cls):
        cls.days = sessions('2021-06-01', 1120)
        rng = np.random.default_rng(3)
        cls.rows = []
        for i, d in enumerate(cls.days[:-10]):
            for k in range(2):
                value = float(rng.choice([-1., 1.]))
                cls.rows.append(replace(signal(d, cls.days[i+5], value, float(rng.normal(value*.8, .5))),
                                        example=replace(signal(d, cls.days[i+5]).example, isin=f'INE{k}')))

    def run_replay(self, rows, **options):
        seen = []
        def fit(train, examples, days, test_days):
            inside = set(days)
            use = [s for s in train if s.day in inside]
            if len(use) < 50:
                return {}
            seen.append((max(s.outcome['end'][:10] for s in use), test_days[0]))
            liked = 1. if sum(s.features[0]*s.outcome['net_r'] for s in use) > 0 else -1.
            return {'tree_7': dict(likes=liked, slope=1., intercept=0.)}
        def accepted(model, rows):
            if not model:
                return []
            side = model['likes']*(1 if model['slope'] > 0 else -1) if 'likes' in model else 0
            return [(s, .7, 1.) for s in rows if side == 0 or s.features[0] == side]
        with tempfile.TemporaryDirectory() as folder, patch.object(sc.lab, 'fit', fit), patch.object(sc, 'accepted', accepted):
            return sc.replay(rows, [], self.days, root=folder, **options), seen

    def test_every_fit_uses_only_finished_results(self):
        out, seen = self.run_replay(self.rows)
        self.assertEqual(out['reviews'], 36)
        self.assertTrue(seen)
        for last_result, boundary in seen:
            self.assertLess(last_result, boundary)

    def test_later_results_cannot_change_earlier_decisions(self):
        late = '2024-06-01'
        changed = [replace(s, outcome=dict(s.outcome, net_r=-s.outcome['net_r'])) if s.outcome['end'][:10] >= late else s for s in self.rows]
        one, two = (self.run_replay(rows)[0]['changes'] for rows in (self.rows, changed))
        before = lambda changes: [c for c in changes if c['day'] < late]
        self.assertTrue(before(one))
        self.assertEqual(before(one), before(two))

    def test_an_old_model_expires_and_the_audit_is_complete(self):
        out, _ = self.run_replay(self.rows)
        self.assertTrue(any('Older than' in c.get('reason', '') for c in out['changes']))
        self.assertEqual(out['audit']['events_saved'], out['audit']['events_expected'])
        self.assertTrue(all(out['audit'][k] for k in ('hash_chain', 'champion_history_rebuilt', 'edit_blocked')))

    def test_a_reversed_edge_withdraws_the_champion(self):
        turned = [replace(s, outcome=dict(s.outcome, net_r=-s.outcome['net_r'])) if s.day >= '2024-02-01' else s for s in self.rows]
        out, _ = self.run_replay(turned)   # The champion of January 2024 is one month old here.
        stopped = [c for c in out['changes'] if c['kind'] in ('DEMOTED', 'ROLLBACK') and 'Drawdown' in c['reason']]
        self.assertTrue(stopped)
        self.assertTrue('2024-02-01' <= stopped[0]['day'] <= '2024-04-30', stopped[0])

    def test_wrong_challengers_are_tested_and_refused(self):
        out, _ = self.run_replay(self.rows, saboteurs=True)
        self.assertGreater(out['bad_challengers_tested'], 70)
        self.assertEqual(out['bad_challengers_promoted'], 0)


if __name__ == '__main__':
    unittest.main()