"""Expiries follow the exchange's own list, and scanners may only name patterns that exist."""
from datetime import date, datetime
from pathlib import Path
import ast
import unittest

import pandas as pd

from insights import phase5_swing
from insights.config import IST
from insights.data_layer.contracts import resolve_index_future
from insights.exchange_calendar import session_kind

ITEM = dict(id='13', symbol='NIFTY', segment='IDX_I', instrument='INDEX')


def future(security, expiry):
    return dict(EXCH_ID='NSE', INSTRUMENT='FUTIDX', SECURITY_ID=security, UNDERLYING_SECURITY_ID='13', UNDERLYING_SYMBOL='NIFTY',
                SM_EXPIRY_DATE=expiry, SYMBOL_NAME='NIFTY-FUT', TICK_SIZE='0.05')


class ExpiryShiftTests(unittest.TestCase):
    """Tuesday 24 November 2026 was an exchange holiday, so the monthly contract ended on Monday the 23rd."""
    rows = pd.DataFrame([future('1', '2026-11-23'), future('2', '2026-12-29')])

    def front(self, *when):
        return resolve_index_future(self.rows, ITEM, datetime(*when, tzinfo=IST))['id']

    def test_the_tuesday_was_closed(self):
        self.assertEqual(session_kind(date(2026, 11, 24)), 'CLOSED')
        self.assertEqual(session_kind(date(2026, 11, 23)), 'REGULAR')

    def test_shifted_contract_is_front_on_its_last_day_and_gone_after_the_holiday(self):
        self.assertEqual(self.front(2026, 11, 20, 10, 0), '1')
        self.assertEqual(self.front(2026, 11, 23, 15, 0), '1')
        self.assertEqual(self.front(2026, 11, 25, 9, 20), '2')

    def test_no_weekday_rule_chooses_an_expiry(self):
        for path in Path(phase5_swing.__file__).parent.rglob('*.py'):
            if 'tests' in path.parts:
                continue
            for n, line in enumerate(path.read_text('utf-8').splitlines(), 1):
                self.assertFalse('weekday()' in line and 'expir' in line.lower(), f'{path.name}:{n}')


class PatternNameTests(unittest.TestCase):
    def test_every_name_a_scanner_compares_with_exists(self):
        """'Pennant' alone matched nothing, so intraday pennants were silently ignored."""
        known, checked = set(phase5_swing.catalogue()), 0
        for path in Path(phase5_swing.__file__).parent.glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text('utf-8'))):
                if not (isinstance(node, ast.Compare) and isinstance(node.left, ast.Subscript) and isinstance(node.left.slice, ast.Constant)
                        and node.left.slice.value == 'pattern' and isinstance(node.ops[0], (ast.In, ast.NotIn, ast.Eq, ast.NotEq))):
                    continue
                right = node.comparators[0]
                names = [x.value for x in right.elts if isinstance(x, ast.Constant)] if isinstance(right, (ast.Tuple, ast.List, ast.Set)) \
                    else [right.value] if isinstance(right, ast.Constant) else []
                for name in names:
                    checked += 1
                    self.assertIn(name, known, f'{path.name}:{node.lineno}')
        self.assertGreaterEqual(checked, 6)


if __name__ == '__main__':
    unittest.main()