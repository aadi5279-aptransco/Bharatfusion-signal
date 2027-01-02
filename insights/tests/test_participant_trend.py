"""FII / DII / Pro / Retail net changes as in the uploaded sheet, the trend score and the NIFTY expiry windows. Numbers are made up."""
import unittest
from datetime import date

from insights import participant_trend as T
from insights.participant_trend_study import past_weeks


def report(fut, call, put):
    return dict(future_index_long=1000+fut, future_index_short=1000, option_index_call_long=5000+call, option_index_call_short=5000,
                option_index_put_long=5000+put, option_index_put_short=5000)


class TrendTest(unittest.TestCase):
    def test_arrows_what_each_trade_needs(self):
        from insights import participant_trend as P
        self.assertEqual([P.way('future', 5), P.way('call', -5), P.way('put', 5), P.way('put', -5), P.way('put', 0), P.way('call', None)], [1, -1, -1, 1, 0, 0])
        self.assertEqual(P.impact(dict(future=-8876, call=50360, put=-42021)), dict(net=37314, way=1))         # sold futures, but far more bought calls and sold puts
        self.assertEqual(P.impact(dict(future=100, call=0, put=190))['way'], 0)                                # a future against a put: they cancel out
        self.assertEqual(P.impact(dict(future=-100, call=-50, put=10))['way'], -1)
        self.assertIsNone(P.impact(dict(future=1, call=None, put=1)))

    def test_net_changes_and_words_match_the_sheet(self):
        before = {k: report(0, 0, 0) for k in ('FII', 'DII', 'PRO', 'CLIENT')}
        after = dict(FII=report(-8147, -9581, -87077), DII=report(398, 0, -2001), PRO=report(3038, 158745, -177312), CLIENT=report(4711, -149163, 266391))
        c = T.changes(before, after)
        self.assertEqual(c['FII'], dict(future=-8147, call=-9581, put=-87077))
        self.assertEqual(T.activity('future', -8147), 'Sold Future')
        self.assertEqual(T.activity('call', 158745), 'Bought Calls')
        self.assertEqual(T.activity('put', -177312), 'Sold Puts')
        self.assertEqual(T.activity('call', 0), 'Nil')
        # FII: sold future, sold calls, sold puts = -1 -1 +1; Pro: bought future, bought calls, sold puts = +3.
        self.assertEqual(T.trend(c), dict(score=2, trend='Bullish'))
        self.assertEqual(T.trend({'FII': dict(future=-1, call=-1, put=1)})['trend'], 'Bearish')
        self.assertEqual(T.trend({'FII': dict(future=1, call=-1, put=None)})['trend'], 'Neutral')

    def test_weekly_expiry_moves_to_tuesday_and_before_holidays(self):
        days = [date(2025, 8, d) for d in (25, 26, 27, 29)]+[date(2025, 9, d) for d in (1, 2, 3)]
        self.assertEqual(past_weeks(days), [date(2025, 8, 27), date(2025, 9, 2)])

    def test_table_has_the_day_and_each_expiry(self):
        days = ['2026-12-01', '2026-12-02', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10']
        history = {d: dict(oi={k: report(10*i*(1 if k != 'CLIENT' else -1), 5*i, -5*i) for k in ('FII', 'DII', 'PRO', 'CLIENT')}) for i, d in enumerate(days)}
        t = T.table(history, ['2026-12-01', '2026-12-08', '2026-12-15'])
        self.assertEqual(t['date'], '2026-12-10')
        self.assertEqual([r['participant'] for r in t['rows']], ['FII', 'DII', 'Pro', 'Retail'])
        self.assertEqual(t['rows'][0]['cells'][0], dict(instrument='Future', change=10, way=1, activity='Bought Future'))
        self.assertEqual(t['day_trend']['trend'], 'Bullish')
        first = t['expiries'][0]
        self.assertEqual((first['after'], first['last'], first['expiry'], first['complete']), ('2026-12-08', '2026-12-10', '2026-12-15', False))
        self.assertEqual(t['expiries'][1]['expiry'], '2026-12-08')
        self.assertTrue(t['expiries'][1]['complete'])
        self.assertEqual(T.table({}, [])['status'], 'WAITING FOR TWO NSE REPORTS')
        self.assertEqual(T.table(history, [])['expiries'], [])          # No verified dates, no expiry rows.


if __name__ == '__main__':
    unittest.main()
