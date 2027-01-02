"""The contract list is converted several times a day while the web pages are being served."""
import unittest
from unittest.mock import patch

import pandas as pd
from pandas.core.strings.accessor import StringMethods

from data import parse_master

TOMORROW = (pd.Timestamp.now(tz='Asia/Kolkata')+pd.Timedelta(days=20)).strftime('%Y-%m-%d')
LATER = (pd.Timestamp.now(tz='Asia/Kolkata')+pd.Timedelta(days=48)).strftime('%Y-%m-%d')


def master(stocks):
    blank = dict(EXCH_ID='NSE', SEGMENT='D', SERIES='', UNDERLYING_SYMBOL='', OPTION_TYPE='', STRIKE_PRICE='', LOT_SIZE='50', SM_EXPIRY_DATE='')
    rows = [dict(blank, SEGMENT='I', INSTRUMENT='INDEX', SECURITY_ID='13', UNDERLYING_SECURITY_ID='', SYMBOL_NAME='NIFTY')]
    for n in range(1, stocks+1):
        # Dhan writes the underlying ID both as 101 and as 101.0.
        under = f'{100+n}' if n%2 else f'{100+n}.0'
        rows.append(dict(blank, SEGMENT='E', INSTRUMENT='EQUITY', SERIES='EQ', SECURITY_ID=str(100+n), UNDERLYING_SECURITY_ID='', SYMBOL_NAME=f'STOCK {n}', UNDERLYING_SYMBOL=f'S{n}'))
        for k, expiry in enumerate((LATER, TOMORROW)):
            rows.append(dict(blank, INSTRUMENT='FUTSTK', SECURITY_ID=str(5000+10*n+k), UNDERLYING_SECURITY_ID=under, SYMBOL_NAME=f'S{n}-FUT', SM_EXPIRY_DATE=expiry))
        for k, side in enumerate(('CE', 'PE')):
            rows.append(dict(blank, INSTRUMENT='OPTSTK', SECURITY_ID=str(9000+10*n+k), UNDERLYING_SECURITY_ID=under, SYMBOL_NAME=f'S{n}-{side}', SM_EXPIRY_DATE=TOMORROW, OPTION_TYPE=side, STRIKE_PRICE='100'))
    return pd.DataFrame(rows)


class ContractListTests(unittest.TestCase):
    def test_each_stock_gets_its_own_contracts(self):
        items = {x['id']: x for x in parse_master(master(3))}
        self.assertEqual(set(items), {'13', '101', '102', '103'})
        for n in (1, 2, 3):
            item = items[str(100+n)]
            self.assertEqual((item['future']['id'], item['future']['expiry']), (str(5001+10*n), TOMORROW))
            self.assertEqual([(x['id'], x['side']) for x in item['options']], [(str(9000+10*n), 'CE'), (str(9001+10*n), 'PE')])

    def test_the_id_column_is_not_cleaned_again_for_every_stock(self):
        calls, real = [], StringMethods.replace
        def counted(self, *a, **kw):
            calls.append(1)
            return real(self, *a, **kw)
        with patch.object(StringMethods, 'replace', counted):
            parse_master(master(40))
        self.assertLessEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()