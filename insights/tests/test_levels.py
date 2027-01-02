"""Shared price levels (insights/levels.py): which week, day, month and quarter count as 'previous', with holidays."""
import unittest
from datetime import date, datetime, timedelta

import pandas as pd

from insights import levels as LV
from insights.config import IST


def trading_days(a, b, commodity=False):
    d, out = a, []
    while d <= b:
        if LV.session_kind(d, (), commodity) != 'CLOSED':
            out.append(d)
        d += timedelta(days=1)
    return out


def daily(days):
    rows = []
    for n, d in enumerate(days):
        o = 1000.0+n
        rows.append(dict(open=o, high=o+10+n % 7, low=o-10-n % 5, close=o+2, volume=100.0))
    return pd.DataFrame(rows, index=pd.DatetimeIndex([pd.Timestamp(d) for d in days]).tz_localize(IST))


def five_min(day, upto='15:25', base=2000.0):
    idx = pd.date_range(f'{day} 09:15', f'{day} {upto}', freq='5min', tz=IST)
    n = range(len(idx))
    return pd.DataFrame({'open': [base+i for i in n], 'high': [base+i+3 for i in n], 'low': [base+i-3 for i in n],
                         'close': [base+i+1 for i in n], 'volume': 10.0}, index=idx)


def expect(frame, a, b):
    x = frame[(frame.index.date >= a) & (frame.index.date <= b)]
    return dict(O=x.open.iloc[0], H=x.high.max(), L=x.low.min(), C=x.close.iloc[-1], n=len(x))


def group(result, gid):
    return next(g for g in result['groups'] if g['id'] == gid)


def values(g):
    return {lv['key'][-1]: lv['value'] for lv in g['levels']}


def at(text):
    return pd.Timestamp(text, tz=IST)


class PreviousWeekTests(unittest.TestCase):
    def test_midweek_takes_last_complete_week(self):
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 15)))
        now = at('2026-12-16 11:00')                                   # Wednesday
        r = LV.levels(d, five_min('2026-12-16', '10:55'), now)
        pw = group(r, 'previous_week')
        e = expect(d, date(2026, 12, 7), date(2026, 12, 11))
        self.assertEqual((pw['first'], pw['last'], pw['sessions']), ('2026-12-07', '2026-12-11', 5))
        v = values(pw)
        self.assertEqual((v['O'], v['H'], v['L'], v['C']), (e['O'], e['H'], e['L'], e['C']))
        self.assertEqual(v['E'], round((e['H']+e['L'])/2, 2))
        self.assertEqual([lv['basis'] for lv in pw['levels']], ['observed']*4+['calculated'])
        self.assertEqual(pw['period'], '7-11 Dec 2026')

    def test_good_friday_week_is_complete_on_thursday_evening(self):
        # 31 Mar and 3 Apr 2026 are NSE holidays: the week of 30 Mar has three sessions and ends on Thursday 2 Apr.
        d = daily(trading_days(date(2026, 1, 1), date(2026, 4, 2)))
        r = LV.levels(d, None, at('2026-04-03 10:00'))
        pw = group(r, 'previous_week')
        self.assertEqual((pw['first'], pw['last'], pw['sessions']), ('2026-03-30', '2026-04-02', 3))
        g, forming = LV.split(d, 'W', at('2026-04-02 12:00'))         # Thursday during the session: still running
        self.assertEqual(forming['start'], '2026-03-30')
        self.assertEqual(g.index[-1].date(), date(2026, 3, 23))

    def test_friday_evening_before_dhan_publishes_the_day(self):
        days = trading_days(date(2026, 6, 1), date(2026, 12, 18))
        d = daily(days[:-1])                                          # Friday 18 Dec not in the daily table yet
        now = at('2026-12-18 17:00')
        r = LV.levels(d, five_min('2026-12-18'), now)                 # ...but its 5-minute candles are complete
        pw = group(r, 'previous_week')
        self.assertEqual((pw['first'], pw['last'], pw['sessions']), ('2026-12-14', '2026-12-18', 5))
        self.assertIn('5-minute', pw['source'])
        f = five_min('2026-12-18')
        self.assertEqual(values(pw)['C'], f.close.iloc[-1])
        self.assertEqual(values(pw)['H'], max(f.high.max(), expect(d, date(2026, 12, 14), date(2026, 12, 17))['H']))
        # Neither the daily candle nor the 5-minute candles: say so, never fall back to the week before.
        r = LV.levels(d, None, now)
        pw = group(r, 'previous_week')
        self.assertEqual(pw['status'], 'DATA INSUFFICIENT')
        self.assertIn('2026-12-18', pw['reason'])

    def test_saturday_takes_the_week_just_finished(self):
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 18)))
        pw = group(LV.levels(d, None, at('2026-12-19 10:00')), 'previous_week')
        self.assertEqual((pw['first'], pw['last']), ('2026-12-14', '2026-12-18'))

    def test_budget_sunday_session_belongs_to_its_week(self):
        # 26 Jan 2026 (Monday) is closed; Sunday 1 Feb 2026 is a full Budget-day session.
        d = daily(trading_days(date(2025, 11, 1), date(2026, 2, 1)))
        self.assertIn(date(2026, 2, 1), [i.date() for i in d.index])
        g, forming = LV.split(d, 'W', at('2026-01-31 10:00'))         # Saturday: the week still has its Sunday session
        self.assertEqual(forming['start'], '2026-01-26')
        pw = group(LV.levels(d, None, at('2026-02-02 10:00')), 'previous_week')
        self.assertEqual((pw['first'], pw['last'], pw['sessions']), ('2026-01-27', '2026-02-01', 5))

    def test_crude_oil_week_ends_at_the_mcx_close(self):
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 17), commodity=True))
        close = 23*60+55
        g, forming = LV.split(d, 'W', at('2026-12-18 20:00'), close=close, commodity=True)
        self.assertEqual(forming['start'], '2026-12-14')
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 18), commodity=True))
        pw = group(LV.levels(d, None, at('2026-12-19 09:00'), close=close, commodity=True), 'previous_week')
        self.assertEqual(pw['last'], '2026-12-18')


class DayAndRangeTests(unittest.TestCase):
    def setUp(self):
        self.d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 15)))

    def test_previous_and_current_day_during_the_session(self):
        f = pd.concat([five_min('2026-12-15', base=1500.0), five_min('2026-12-16', '11:20')])
        r = LV.levels(self.d, f, at('2026-12-16 11:27'))
        pd_, cd = group(r, 'previous_day'), group(r, 'current_day')
        self.assertEqual(pd_['last'], '2026-12-15')
        e = expect(self.d, date(2026, 12, 15), date(2026, 12, 15))
        self.assertEqual(values(pd_)['H'], e['H'])
        self.assertFalse(cd['complete'])
        today = five_min('2026-12-16', '11:20')
        self.assertEqual((values(cd)['O'], values(cd)['H'], values(cd)['L']), (today.open.iloc[0], today.high.max(), today.low.min()))

    def test_opening_range(self):
        f = five_min('2026-12-16', '11:20')
        r = LV.levels(self.d, f, at('2026-12-16 11:27'), opening_minutes=15)
        orr = group(r, 'opening_range')
        first = f.iloc[:3]
        self.assertEqual((values(orr)['H'], values(orr)['L']), (first.high.max(), first.low.min()))
        self.assertTrue(orr['complete'])
        early = LV.levels(self.d, five_min('2026-12-16', '09:20'), at('2026-12-16 09:24'), opening_minutes=30)
        self.assertFalse(group(early, 'opening_range')['complete'])
        with self.assertRaises(ValueError):
            LV.levels(self.d, f, at('2026-12-16 11:27'), opening_minutes=7)

    def test_before_the_open_and_on_a_holiday(self):
        r = LV.levels(self.d, None, at('2026-12-16 08:30'))
        self.assertEqual(group(r, 'previous_day')['last'], '2026-12-15')
        self.assertIn('not opened yet', group(r, 'current_day')['reason'])
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 24)))
        r = LV.levels(d, None, at('2026-12-25 12:00'))                # Christmas: closed
        self.assertIn('closed today', group(r, 'current_day')['reason'])
        self.assertEqual(group(r, 'previous_day')['last'], '2026-12-24')

    def test_missing_last_session_is_reported(self):
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 14)))  # 15 Dec missing, no 5-minute candles
        r = LV.levels(d, None, at('2026-12-16 11:00'))
        self.assertEqual(group(r, 'previous_day')['status'], 'DATA INSUFFICIENT')
        self.assertIn('2026-12-15', group(r, 'previous_day')['reason'])


class MonthQuarterTests(unittest.TestCase):
    def test_month_and_quarter(self):
        d = daily(trading_days(date(2026, 5, 1), date(2026, 12, 15)))
        r = LV.levels(d, None, at('2026-12-16 11:00'))
        pm, pq = group(r, 'previous_month'), group(r, 'previous_quarter')
        e = expect(d, date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual((pm['first'][:7], values(pm)['H'], values(pm)['L']), ('2026-11', e['H'], e['L']))
        e = expect(d, date(2026, 7, 1), date(2026, 9, 30))
        self.assertEqual((values(pq)['O'], values(pq)['C']), (e['O'], e['C']))
        self.assertIn('Q2 FY27', pq['period'])

    def test_data_starting_inside_the_quarter(self):
        d = daily(trading_days(date(2026, 8, 10), date(2026, 12, 15)))
        r = LV.levels(d, None, at('2026-12-16 11:00'))
        self.assertEqual(group(r, 'previous_quarter')['status'], 'DATA INSUFFICIENT')
        self.assertEqual(group(r, 'previous_month')['status'], 'READ')

    def test_flat_keys(self):
        d = daily(trading_days(date(2026, 5, 1), date(2026, 12, 15)))
        flat = LV.flat(LV.levels(d, None, at('2026-12-16 11:00')))
        for k in ('PWO', 'PWH', 'PWL', 'PWC', 'PWE', 'PDH', 'PMH', 'PQL'):
            self.assertIn(k, flat)


if __name__ == '__main__':
    unittest.main()
