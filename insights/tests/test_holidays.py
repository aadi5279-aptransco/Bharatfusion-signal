"""NSE's holiday list, read by the app itself every year (insights/holidays.py). No network: NSE's answer is made up in its own shape."""
import json
import os
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from insights import holidays as H, service
from insights.config import IST, is_market_session
from insights.exchange_calendar import session_kind, special_sessions
from insights.technical import data as DA


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=IST)


def answer(nse, mcx=None):
    row = lambda d, n, s=(None, None): dict(tradingDate=f'{date.fromisoformat(d):%d-%b-%Y}', weekDay=f'{date.fromisoformat(d):%A}', description=n, morning_session=s[0], evening_session=s[1], Sr_no=1)
    word = lambda x: 'Open' if x else 'Closed'
    return json.dumps(dict(CM=[row(d, n) for d, n in nse.items()], COM=[row(d, nse.get(d, 'New year'), (word(a), word(b))) for d, (a, b) in (mcx or {}).items()])).encode()


Y28 = {'2028-01-26': 'Republic Day', '2028-02-23': 'Mahashivratri', '2028-03-13': 'Holi', '2028-04-14': 'Good Friday', '2028-05-01': 'Maharashtra Day', '2028-08-15': 'Independence Day',
       '2028-10-02': 'Mahatma Gandhi Jayanti', '2028-10-17': 'Diwali Laxmi Pujan*', '2028-12-25': 'Christmas'}
CRUDE = dict(kind='commodity')


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for p in (patch.object(H, 'ROOT', self.root), patch.dict(os.environ, INSIGHTS_HOLIDAY_FILE='')):
            p.start()
            self.addCleanup(p.stop)

    def on(self, day):
        clock = patch.object(service, 'datetime', wraps=datetime)
        c = clock.start()
        self.addCleanup(clock.stop)
        c.now.side_effect = lambda tz=None: at(day+'T10:30:00')
        return service._holiday_set()


class TheList(Base):
    def test_2027_is_known_without_a_file_or_internet(self):
        days = self.on('2027-01-01')
        self.assertTrue(is_market_session(at('2027-01-01T10:30:00'), days))
        weekdays = sorted(d for d in days if d.startswith('2027') and date.fromisoformat(d).weekday() < 5)
        self.assertEqual(weekdays, ['2027-01-26', '2027-03-10', '2027-03-22', '2027-03-26', '2027-04-14', '2027-04-15', '2027-04-19', '2027-05-17', '2027-06-16', '2027-10-29'])
        for d in weekdays:
            self.assertFalse(is_market_session(at(d+'T10:30:00'), days), d)
        self.assertFalse(is_market_session(at('2026-12-25T10:30:00'), days))           # the session before: last year's list still counts

    def test_an_unknown_year_keeps_the_scans_waiting_until_nse_answers(self):
        self.assertIsNone(self.on('2028-01-03'))
        self.assertFalse(is_market_session(at('2028-01-03T10:30:00'), None))
        self.assertFalse(H.status(at('2028-01-03T10:30:00'))['known'])
        told = H.refresh(at('2028-01-03T08:00:00'), lambda url: answer(Y28))
        self.assertEqual([y for y, _ in told], [2028])
        self.assertIn('26 Jan (Republic Day)', told[0][1])
        days = service._holiday_set()
        self.assertTrue(is_market_session(at('2028-01-03T10:30:00'), days))
        self.assertFalse(is_market_session(at('2028-05-01T10:30:00'), days))

    def test_the_next_year_is_asked_for_from_december(self):
        asked = []
        get = lambda url: asked.append(url[-4:]) or (b'{}' if url.endswith('2028') and len(asked) < 4 else answer(Y28) if url.endswith('2028') else answer(H.BUILT_IN['2027']['nse']))
        H.refresh(at('2027-11-30T09:00:00'), get)
        self.assertEqual(asked, ['2027'])
        H.refresh(at('2027-12-01T09:00:00'), get)
        self.assertEqual(asked[1:], ['2027', '2028'])
        self.assertIsNone(H.year_list(2028))                                           # not published yet
        self.assertIn('not published', H.saved()['2028']['error'])
        self.assertEqual(H.refresh(at('2027-12-01T15:00:00'), get), [])                # once a day is enough
        self.assertEqual(len(asked), 3)
        self.assertEqual([y for y, _ in H.refresh(at('2027-12-20T09:00:00'), get)], [2028])
        self.assertTrue(H.status(at('2027-12-20T10:00:00'))['next_year'])

    def test_a_refusal_keeps_the_list_and_is_tried_again_an_hour_later(self):
        H.refresh(at('2027-02-01T09:00:00'), lambda url: answer(H.BUILT_IN['2027']['nse']))
        def refuse(url):
            raise RuntimeError('NSE returned HTTP 403')
        now = at('2027-02-02T09:00:00')
        self.assertEqual(H.refresh(now, refuse), [])
        self.assertEqual(len(H.year_list(2027)['nse']), 19)
        self.assertEqual(H.status(now)['error'], 'NSE returned HTTP 403')
        self.assertEqual(H.due(now+timedelta(minutes=50)), [])
        self.assertEqual(H.due(now+timedelta(minutes=61)), [2027])

    def test_a_holiday_added_or_moved_during_the_year_is_taken_over_and_told(self):
        old = H.BUILT_IN['2027']['nse']
        self.assertEqual(H.refresh(at('2027-02-01T09:00:00'), lambda url: answer(old)), [])
        new = {**{d: n for d, n in old.items() if d != '2027-06-16'}, '2027-06-17': 'Muharram', '2027-05-04': 'Election'}
        (year, text), = H.refresh(at('2027-02-02T09:00:00'), lambda url: answer(new))
        self.assertEqual((year, text), (2027, "NSE changed its trading holidays for 2027: added 04 May (Election), 17 Jun (Muharram); no longer a holiday: 16 Jun (Muharram)."))
        days = self.on('2027-05-04')
        self.assertFalse(is_market_session(at('2027-05-04T10:30:00'), days))
        self.assertTrue(is_market_session(at('2027-06-16T10:30:00'), days))

    def test_an_answer_that_makes_no_sense_is_thrown_away(self):
        good = H.BUILT_IN['2027']['nse']
        wrong_day = json.loads(answer(good))
        wrong_day['CM'][0]['weekDay'] = 'Monday'
        few = {d: good[d] for d in ('2027-01-26', '2027-12-25')}
        bad = [b'<html>', b'[]', json.dumps(wrong_day).encode(), answer(few), answer({d: n for d, n in good.items() if d != '2027-01-26'}), answer(Y28), json.dumps(dict(CM=[{}])).encode()]
        for raw in bad:
            with self.assertRaises(ValueError):
                H.parse(raw, 2027)
        H.refresh(at('2027-02-01T09:00:00'), lambda url: answer(few))
        self.assertEqual(len(H.year_list(2027)['nse']), 19)
        H.path().write_text('{broken', 'utf-8')
        self.assertEqual(len(H.year_list(2027)['nse']), 19)

    def test_the_built_in_list_is_a_sound_one(self):
        d = H.BUILT_IN['2027']
        self.assertEqual(H.parse(answer(d['nse'], d['mcx']), 2027), dict(nse=d['nse'], mcx=d['mcx']))

    def test_the_users_own_file_still_adds_days_and_an_old_one_does_no_harm(self):
        p = self.root/'h.json'
        with patch.dict(os.environ, INSIGHTS_HOLIDAY_FILE=str(p)):
            p.write_text(json.dumps(dict(year=2027, holidays=['2027-07-01'])), 'utf-8')
            self.assertTrue({'2027-07-01', '2027-01-26'} <= self.on('2027-01-04'))
            p.write_text(json.dumps(dict(year=2026, holidays=['2026-11-10'])), 'utf-8')
            self.assertIn('2027-01-26', service._holiday_set())

    def test_diwali_evening_is_a_short_session(self):
        self.assertEqual(special_sessions()['2027-10-29'], 'SHORT')
        self.assertEqual(session_kind(date(2027, 10, 29), H.calendar(2027)), 'SHORT')
        self.assertFalse(is_market_session(at('2027-10-29T10:30:00'), H.calendar(2027)))
        self.assertEqual({d for d, k in special_sessions().items() if d < '2027' and k == 'SHORT' and d > '2026'}, {'2026-11-08'})

    def test_the_loop_tells_the_user_and_survives_errors(self):
        stop, told = threading.Event(), []
        with patch.object(H, 'refresh', side_effect=[OSError('disk full'), [(2028, 'loaded')]]):
            stop.wait = lambda s: told and stop.set()
            H.keep(stop, lambda uid, title, text, tab: told.append((title, text, tab)))
        self.assertEqual(told, [('Trading holidays 2028', 'loaded', 'Dashboard')])


class Crude(Base):
    def test_new_years_evening_is_closed(self):
        for t, want in (('10:30', True), ('16:59', True), ('17:00', False), ('21:00', False)):
            self.assertEqual(DA.market_open(at(f'2027-01-01T{t}:00'), (), CRUDE), want, t)
        self.assertEqual(DA.mcx_close(date(2027, 1, 1)), 17*60)
        self.assertEqual(H.name(date(2027, 1, 1), 'MCX'), 'Exchange holiday')
        self.assertIsNone(H.name(date(2027, 1, 1)))                                     # NSE trades that day

    def test_most_holidays_close_only_the_morning(self):
        self.assertFalse(DA.market_open(at('2027-03-10T10:30:00'), (), CRUDE))
        self.assertTrue(DA.market_open(at('2027-03-10T19:00:00'), (), CRUDE))
        self.assertFalse(DA.market_open(at('2027-03-26T19:00:00'), (), CRUDE))          # Good Friday: closed all day
        self.assertTrue(DA.market_open(at('2027-03-11T10:30:00'), (), CRUDE))

    def test_weekly_levels_know_a_full_holiday(self):
        from insights import levels as LV
        self.assertEqual(LV.session_kind(date(2027, 3, 26), None, True), 'CLOSED')
        self.assertEqual(LV.session_kind(date(2027, 3, 10), None, True), 'REGULAR')
        self.assertEqual(LV.session_kind(date(2027, 3, 10)), 'CLOSED')


if __name__ == '__main__':
    unittest.main()
