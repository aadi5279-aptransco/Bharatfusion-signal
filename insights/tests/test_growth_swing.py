"""The growth query of Swing Trades (fundamentals/growth.py) and its list (smart_money/growth_swing.py), on made-up figures and prices."""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from insights.config import IST
from insights.fundamentals import growth as G
from insights.smart_money import growth_swing as GS, results as R, swing_edge as SE

Q = ['Sep 2024', 'Dec 2024', 'Mar 2025', 'Jun 2025', 'Sep 2025', 'Dec 2025', 'Mar 2026', 'Jun 2026', 'Sep 2026']
Y = ['Mar 2022', 'Mar 2023', 'Mar 2024', 'Mar 2025', 'Mar 2026', 'TTM']


def statements(quarters=(100, 100, 100, 100, 100, 130, 130, 130, 130), years=(300, 330, 363, 399.3, 439.2, 520), profit=(5,)*9, yoy=None, revenue=False, cols=Q):
    name = 'Revenue' if revenue else 'Sales'
    rows = {name: list(quarters), 'Net Profit': list(profit)}
    if yoy is not None:
        rows['YoY Sales growth'] = list(yoy)
    return dict(quarters=dict(columns=list(cols), rows=rows), profit_loss=dict(columns=list(Y), rows={name: list(years), 'Net Profit': [10]*6}))


class TheQuery(unittest.TestCase):
    def test_ttm_growth_above_the_three_year_rate_with_a_profit_passes(self):
        m = G.measure(statements())
        self.assertEqual((m['sales_ttm'], m['sales3'], m['profit_ttm'], m['passes']), (30., 10., 20, True))
        self.assertEqual((m['quarter'], m['year']), ('Sep 2026', 'Mar 2026'))
        self.assertTrue(G.measure(statements(revenue=True))['passes'])                    # lenders report Revenue

    def test_slower_growth_or_a_loss_does_not(self):
        self.assertFalse(G.measure(statements(quarters=(100,)*5+(105,)*4))['passes'])
        self.assertFalse(G.measure(statements(profit=(5,)*5+(-9, -9, 5, 5)))['passes'])

    def test_missing_figures_are_not_guessed(self):
        self.assertIsNone(G.measure(statements(quarters=(100,)*8+(None,))))
        self.assertIsNone(G.measure(statements(years=(None, None, 363, 399, 439, 520))))
        self.assertIsNone(G.measure({}))
        gap = statements()
        gap['profit_loss']['columns'][1] = 'Mar 2021'                                       # not three years apart
        self.assertIsNone(G.measure(gap))

    def test_short_histories_use_the_pages_own_yearly_growth(self):
        st = statements(quarters=(130,)*4, profit=(5,)*4, yoy=(30,)*4, cols=Q[-4:])
        self.assertEqual(G.measure(st)['sales_ttm'], 30.)
        self.assertIsNone(G.measure(statements(quarters=(130,)*4, profit=(5,)*4, yoy=(30, None, 30, 30), cols=Q[-4:])))

    def test_a_past_day_sees_only_what_was_public_then(self):
        st = statements()
        self.assertEqual(G.measure(st, date(2026, 11, 20))['quarter'], 'Sep 2026')
        self.assertEqual(G.measure(st, date(2026, 11, 10))['quarter'], 'Jun 2026')        # 45 days after 30 September is 14 November
        self.assertEqual(G.measure(st)['quarter'], 'Sep 2026')

    def test_the_chartink_lines_say_the_same(self):
        t, before, last, three = 520., 400., 439.2, 330.                                    # cube without a root: same answer as the growth rates
        self.assertEqual(t**3*three > before**3*last, (t/before-1) > (last/three)**(1/3)-1)
        self.assertEqual(G.CHARTINK[0].count('quarterly sum(net sales,4)'), 3)
        self.assertEqual(G.CHARTINK[0].count('4 quarters ago sum(net sales,4)'), 3)


def row(symbol, setup, state='WAITING', rs=80, **more):
    return dict(symbol=symbol, id='1', setup=setup, title=GS.NAMES[setup], listed='2026-12-30', trigger=100., stop=95., risk_pct=5., rs=rs, close=99., risk_notes=[], target=None, state=state, left=4, **more)


class Book:
    def __init__(self, passing, failing=()):
        good, bad = dict(passes=True, sales_ttm=30., sales3=10.), dict(passes=False)
        self.data = {**{s: dict(name=s, growing=good, verdict='MIXED', read='2026-12-30') for s in passing}, **{s: dict(growing=bad) for s in failing}, 'NOFIGURES': dict(growing=None)}
        self.asked, self.note = [], None

    def rows(self):
        return self.data

    def ask(self, symbols):
        self.asked = list(symbols)
        return sum(s not in self.data for s in symbols)

    def reading(self):
        return False


class TheList(unittest.TestCase):
    def snapshot(self, rows, book, **more):
        with tempfile.TemporaryDirectory() as home:
            (Path(home)/GS.FILE).write_text(json.dumps(dict(asof='2026-12-31', built='x', rows=rows)), 'utf-8')
            return GS.snapshot(home, book, dict(rows=[dict(symbol='AAA', lists=['darvas', 'near', 'ai'])]), **more)

    def test_each_share_once_with_entry_stop_and_three_targets(self):
        rows = [row('AAA', 'converge'), row('AAA', 'near'), row('AAA', 'pullback', 'IN TRADE', entry=98.), row('BBB', 'near'), row('SLOW', 'near'), row('NOFIGURES', 'near'), row('NEW', 'near', rs=95)]
        book = Book(['AAA', 'BBB'], ['SLOW'])
        d = self.snapshot(rows, book, fno={'AAA'})
        self.assertEqual([r['symbol'] for r in d['rows']], ['AAA', 'BBB'])
        a = d['rows'][0]
        self.assertEqual((a['setup'], a['others'], a['lists'], a['fno']), ('near', [GS.NAMES['converge'], GS.NAMES['pullback']], ['Darvas box breakouts'], True))
        self.assertEqual((a['buy'], a['stop'], a['target1'], a['target2'], a['target3']), (100., 95., 105., 110., 115.))
        self.assertEqual((d['passing'], d['measured'], d['waiting']), (2, 3, 1))
        self.assertEqual(book.asked[0], 'NEW')                                              # the strongest share without a page is read first

    def test_what_can_still_be_bought_comes_first_and_finished_trades_are_apart(self):
        rows = [row('AAA', 'near', 'IN TRADE', entry=99.), row('BBB', 'pocket'), row('AAA', 'coil', 'STOP', entry=100., exit=95., net=-5.5, day='2026-12-29'), row('BBB', 'coil', 'TARGET', entry=100., exit=110., net=9.5, day='2026-12-30')]
        d = self.snapshot(rows, Book(['AAA', 'BBB']))
        self.assertEqual([(r['symbol'], r['state']) for r in d['rows']], [('BBB', 'WAITING'), ('AAA', 'IN TRADE')])
        self.assertEqual(d['rows'][1]['buy'], 99.)
        self.assertEqual([r['state'] for r in d['done']], ['TARGET', 'STOP'])

    def test_live_prices_move_a_waiting_setup_into_the_trade(self):
        GS._QUOTES.update(at=0., data={})
        broker = SimpleNamespace(market_quotes=lambda items, now: {'1': dict(last_price=101., day_high=102., day_low=99.5, day_open=99.6)})
        d = self.snapshot([row('AAA', 'near')], Book(['AAA']), broker=broker, now=datetime(2027, 1, 1, 11, 0, tzinfo=IST), live=True)
        GS._QUOTES.update(at=0., data={})
        self.assertTrue(d['live'])
        self.assertEqual((d['rows'][0]['state'], d['rows'][0]['buy'], d['rows'][0]['price']), ('IN TRADE', 100., 101.))

    def test_a_close_at_the_entry_is_not_called_a_crossing(self):
        d = self.snapshot([dict(row('AAA', 'near'), close=100.)], Book(['AAA']))
        self.assertTrue(d['rows'][0]['guide']['headline'].startswith('Wait. Buy only above'))

    def test_before_the_first_build_it_says_so(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(GS.snapshot(home, Book([]))['status'], 'WAITING')

    def test_every_setup_has_a_rule_a_name_and_a_result(self):
        self.assertEqual(set(GS.ORDER), set(GS.NAMES))
        self.assertEqual(set(GS.ORDER), set(GS.CHOSEN))
        self.assertEqual(set(GS.ORDER), set(R.GROWTH_SWING['setups']))
        self.assertEqual(GS.ORDER[0], 'near')
        self.assertEqual(set(SE.NAMES) & set(GS.OWN), set())


if __name__ == '__main__':
    unittest.main()
