"""The 09:08 pre-open list (insights/preopen.py, the user's request of 22 Dec 2026): near-price buy and sell side, F&O and
liquid intraday shares, saved every day for a later back-test, and Dhan's order book added after 09:15."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from insights.config import IST
from insights import preopen as PO

DAY = datetime(2026, 12, 22, 9, 0, tzinfo=IST)


def row(sym, iep, prev, near_buy, near_sell, total_buy=None, total_sell=None, series='EQ'):
    levels = [dict(price=iep - .5, buyQty=near_buy, sellQty=0), dict(price=iep + .5, buyQty=0, sellQty=near_sell)]
    return dict(metadata=dict(symbol=sym, series=series, iep=iep, previousClose=prev),
                detail=dict(preOpenMarket=dict(IEP=iep, prevClose=prev, preopen=levels, finalQuantity=1000, lastUpdateTime='22-Dec-2026 09:08:00',
                                               totalBuyQuantity=total_buy if total_buy is not None else near_buy,
                                               totalSellQuantity=total_sell if total_sell is not None else near_sell)))


ALL = dict(data=[row('BUYCO', 100., 98., 90000, 10000), row('SELLCO', 200., 202., 1000, 40000), row('EVEN', 50., 50., 5000, 5000),
                 row('THIN', 10., 10., 900000, 1000), row('FOBUY', 1217., 1269.7, 657648, 1585, total_buy=13936301, total_sell=81542)])
FO = dict(data=[dict(metadata=dict(symbol='FOBUY'))])


class Broker:
    def market_quotes(self, items, now):
        return {str(x['id']): dict(last_price=1259.5, buy_quantity=23026132, sell_quantity=227127, day_high=1262, day_low=1210) for x in items}


class PreOpenTests(unittest.TestCase):
    def test_near_price_side_and_ranking(self):
        rows = PO.parse(ALL, {'BUYCO': 50., 'SELLCO': 80., 'EVEN': 30., 'THIN': 1., 'FOBUY': 317.})
        fob = next(r for r in rows if r['symbol'] == 'FOBUY')
        self.assertEqual((fob['near_buy'], fob['near_sell'], fob['change']), (657648., 1585., -4.15))
        self.assertEqual([PO.side(r) for r in rows], ['BUY', 'SELL', '', 'BUY', 'BUY'])
        ranked = PO.rank(rows, {'FOBUY'})
        self.assertEqual([r['symbol'] for r in ranked['fo_buy']], ['FOBUY'])
        self.assertEqual([r['symbol'] for r in ranked['intraday_buy']], ['FOBUY', 'BUYCO'])     # THIN trades too little
        self.assertEqual([r['symbol'] for r in ranked['intraday_sell']], ['SELLCO'])

    def test_read_once_after_09_08_saved_and_followed_after_09_15(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'research'/'gap_study').mkdir(parents=True)
            (root/'research'/'gap_study'/'shares.json').write_text(json.dumps([dict(symbol=s, id=str(i)) for i, s in enumerate(['BUYCO', 'SELLCO', 'FOBUY'])]), 'utf-8')
            home = root/'smart_money'
            home.mkdir()
            syms = ['BUYCO', 'SELLCO', 'FOBUY']
            np.savez(home/'panel.npz', days=np.array(['2026-12-21']*20), symbols=np.array(syms), close=np.full((20, 3), 100.), volume=np.full((20, 3), 2e6))
            asked = []
            sm = type('SM', (), {})()
            sm.root, sm.home, sm.broker, sm.holidays = root, home, Broker(), (lambda: set())
            pre = PO.PreOpen(sm, fetch=lambda url: asked.append(url) or (FO if url.endswith('FO') else ALL))
            pre.tick(DAY.replace(minute=7))
            self.assertEqual(asked, [])
            self.assertIn('read at 09:08', pre.snapshot(DAY.replace(minute=7))['note'])
            pre.tick(DAY.replace(minute=10))
            self.assertEqual(len(asked), 2)
            self.assertTrue((root/'preopen'/'2026-12-22.json').is_file())
            got = pre.snapshot(DAY.replace(minute=10))
            self.assertEqual([r['symbol'] for r in got['fo_buy']], ['FOBUY'])
            self.assertIn('Not back-tested', got['tested'])
            pre._last_follow = 0.
            pre.tick(DAY.replace(minute=20))
            fob = pre.snapshot(DAY.replace(minute=20))['fo_buy'][0]
            self.assertEqual((fob['dhan_buy'], fob['since_iep']), (23026132, round(100*(1259.5/1217-1), 2)))
            self.assertEqual(pre.snapshot(DAY.replace(minute=20))['days_saved'], 1)


if __name__ == '__main__':
    unittest.main()
