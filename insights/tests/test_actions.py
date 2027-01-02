"""Splits and bonuses announced by NSE (28 Dec 2026): a 1:4 bonus opens 20% lower, like a share at its lower circuit.
All shares and prices are made up; nothing is downloaded."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np

from insights.config import IST
from insights.smart_money import actions as A, engine as G, footprints as F, live as V, panel as P, splits as X, stretch as ST, swing_edge as SE
from insights.tests.test_smart_money import bhav_csv, made_up
from insights.tests.test_splits import flat, row, scale


def item(symbol, day, subject, series='EQ'):
    return dict(symbol=symbol, series=series, exDate=date.fromisoformat(str(day)).strftime('%d-%b-%Y'), subject=subject, isin='X', faceVal='10')


class Nse:
    """Answers like the exchange: only the rows between the two dates asked for."""
    def __init__(self, *rows):
        self.rows, self.asked = rows, []

    def __call__(self, url):
        q = {k: datetime.strptime(v[0], '%d-%m-%Y').date() for k, v in parse_qs(urlsplit(url).query).items() if k.endswith('_date')}
        self.asked.append((q['from_date'], q['to_date']))
        return json.dumps([r for r in self.rows if q['from_date'] <= datetime.strptime(r['exDate'], '%d-%b-%Y').date() <= q['to_date']]).encode()


def failing(url):
    raise A.N.SourceError('NSE could not be reached.')


class ListTests(unittest.TestCase):
    def test_what_each_description_does_to_the_price(self):
        for text, want in (('Bonus 1:4', .8), ('Bonus 3:1', .25), ('Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share', .2),
                           ('Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share', 10.), ('Demerger', X.DEMERGER)):
            self.assertAlmostEqual(A.ratio(text), want, msg=text)
        for text in ('Dividend - Rs 5 Per Share', 'Rights 1:4 @ Premium Rs 10/-', 'Scheme Of Arrangement - Bonus Ncrps 4:1', 'Bonus', None):
            self.assertIsNone(A.ratio(text), text)

    def test_the_list_is_saved_merged_and_an_ex_date_can_move(self):
        today = date(2026, 12, 28)
        with tempfile.TemporaryDirectory() as home:
            nse = Nse(item('AAA', '2026-10-05', 'Bonus 1:1'), item('BBB', '2027-01-08', 'Bonus 1:4'), item('BBB', '2027-01-08', 'Dividend - Rs 2 Per Share'),
                      item('GOVT', '2026-12-29', 'Bonus 1:1', series='GS'))
            A.refresh(home, today, get=nse)
            self.assertEqual([(e['symbol'], e['ratio']) for e in A.load(home)['events']], [('AAA', .5), ('BBB', .8)])
            self.assertTrue(all((b-a).days < A.SPAN for a, b in nse.asked))
            self.assertEqual(nse.asked[0][0], today-timedelta(days=A.FIRST))
            A.refresh(home, today, get=Nse(item('BBB', '2027-01-15', 'Bonus 1:4')))
            self.assertEqual([(e['symbol'], e['day']) for e in A.load(home)['events']], [('AAA', '2026-10-05'), ('BBB', '2027-01-15')])
            self.assertEqual(A.today(home, '2027-01-14', '2027-01-15'), dict(BBB=.8))
            self.assertEqual(A.today(home, '2027-01-15', '2027-01-16'), {})
            with self.assertRaises(A.N.SourceError):
                A.refresh(home, today, get=failing)
            self.assertEqual(len(A.load(home)['events']), 2)          # a failed request leaves the saved list alone
        self.assertEqual(A.today(home, '2026-01-01', '2027-12-31'), {})

    def test_a_split_and_a_bonus_on_one_day_multiply(self):
        got = A.between([dict(symbol='A', day='2026-12-23', ratio=.25), dict(symbol='A', day='2026-12-23', ratio=.2), dict(symbol='A', day='2026-12-24', ratio=.5)],
                        '2026-12-22', '2026-12-23')
        self.assertAlmostEqual(got['A'], .05)

    def test_unreadable_answers_are_refused(self):
        for raw in (b'<html>', b'{"a": 1}'):
            with self.assertRaises(A.N.SourceError):
                A.parse(raw, date(2026, 1, 1), date(2026, 2, 1))


class RuleTests(unittest.TestCase):
    def test_the_announced_ratio_against_the_opening(self):
        self.assertAlmostEqual(X.announced(.8, .83), .8)
        self.assertAlmostEqual(X.announced(1/1.1, 1.), 1/1.1)
        self.assertEqual(X.announced(.8, 1.), 1.)                     # the price did not follow: the ex-date moved
        self.assertAlmostEqual(X.announced(.5, .1), .1)               # the list left a 1-for-5 split out
        self.assertEqual(X.announced(.8, None), .8)
        self.assertEqual((X.announced(X.DEMERGER, .85), X.announced(X.DEMERGER, 1.02), X.announced(X.DEMERGER, None)), (.85, 1., 1.))
        self.assertEqual((X.announced(None, .8), X.announced(None, .5)), (1., .5))


class TableTests(unittest.TestCase):
    def test_a_small_bonus_is_scaled_and_the_same_fall_without_one_is_not(self):
        pn = flat(shares=4)
        day = date.fromisoformat(str(pn.days[-1]))+timedelta(days=3)
        rows = dict(S000=row(80., 100., 1250.), S001=row(80., 100.), S002=row(85., 100.), S003=row(100., 100.))
        events = [dict(symbol='S000', day=str(day), ratio=.8), dict(symbol='S002', day=str(day), ratio=X.DEMERGER), dict(symbol='S003', day=str(day), ratio=.8)]
        out, adjusted = P.add_day(pn, day, rows, events)
        self.assertEqual(dict(adjusted), dict(S000=.8, S002=.85))
        np.testing.assert_allclose(out.close[:, 0], 80.)
        np.testing.assert_allclose(out.volume[:, 0], 1250.)
        np.testing.assert_allclose(out.close[:-1, 1], 100.)
        np.testing.assert_allclose(out.close[:-1, 3], 100.)

    def test_an_ex_date_on_which_the_share_did_not_trade_still_counts_once(self):
        pn = flat()
        first = date.fromisoformat(str(pn.days[-1]))+timedelta(days=3)
        events = [dict(symbol='S000', day=str(first), ratio=.8)]
        out, _ = P.add_day(pn, first, dict(S001=row(100., 100.)), events)
        out, adjusted = P.add_day(out, first+timedelta(days=1), dict(S000=row(80., 100.)), events)
        self.assertEqual(dict(adjusted), dict(S000=.8))
        out, adjusted = P.add_day(out, first+timedelta(days=2), dict(S000=row(66., 80.)), events)
        self.assertEqual(adjusted, [])                                # the next fall is a fall
        np.testing.assert_allclose(out.close[:30, 0], 80.)

    def test_the_first_list_catches_up_what_a_saved_table_missed(self):
        pn = flat(shares=4)
        scale(pn, 0, 20, .8)
        scale(pn, 1, 20, .8)
        events = [dict(symbol='S000', day=str(pn.days[20]), ratio=.8), dict(symbol='S002', day=str(pn.days[20]), ratio=.8),
                  dict(symbol='S003', day=str(pn.days[20]), ratio=X.DEMERGER), dict(symbol='GONE', day=str(pn.days[20]), ratio=.5)]
        out, found = P.catch_up(pn, events)
        self.assertEqual(found, [(str(pn.days[20]), 'S000', .8)])
        np.testing.assert_allclose(out.close[:, 0], 80.)
        np.testing.assert_allclose(out.close[:, 1:], pn.close[:, 1:])  # a real fall, and one Dhan had adjusted already
        self.assertEqual(P.catch_up(out, events)[1], [])

    def test_the_evening_build_reads_the_list_and_works_without_it(self):
        pn = made_up(shares=260, days=300)
        day = date.fromisoformat(str(pn.days[-1]))+timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        last = {str(s): round(float(pn.close[-1, j]), 2) for j, s in enumerate(pn.symbols)}
        rows = [(s, x, round(x*(.8 if s in ('S005', 'S006') else 1.), 2)) for s, x in last.items()]+[(f'X{k:03d}', 10., 10.) for k in range(300)]
        now = datetime.combine(day, datetime.min.time(), IST).replace(hour=19)

        def bhav(d):
            if d == day:
                return bhav_csv(d, rows)
            raise P.SourceError('not published')
        for notices, scaled in ((Nse(item('S005', day, 'Bonus 1:4')), True), (failing, False)):
            with tempfile.TemporaryDirectory() as root:
                home, said = G.folder(root), []
                pn.save(home/'panel.npz')
                self.assertEqual(G.build(root, now, log=said.append, fetch=bhav, pause=0, with_model=False, notices=notices)['asof'], str(day))
                back = P.Panel.load(home/'panel.npz')
                j = [str(s) for s in back.symbols].index('S005')
                self.assertAlmostEqual(back.close[-2, j]/last['S005'], .8 if scaled else 1., places=3)
                self.assertAlmostEqual(back.close[-2, j+1]/last['S006'], 1., places=3)
                self.assertEqual(any('not updated' in x for x in said), not scaled)


class LiveTests(unittest.TestCase):
    NOW = datetime(2027, 1, 8, 11, 0, tzinfo=IST)
    QUOTE = dict(previous_close=100., day_open=81., day_high=83., day_low=79., last_price=82., change_pct=-18., average_price=81.)

    def test_a_small_bonus_day_is_no_fall_and_no_huge_volume(self):
        usual = V.usual_fraction(self.NOW)
        watch = dict(strong=[], weak=[dict(symbol='A', id='1', close=100., volume20=1000., rs=5)])
        quotes = {'1': dict(self.QUOTE, volume=1250*usual)}
        rows, _ = V.judge(watch, quotes, self.NOW, dict(A=.8))
        self.assertEqual((rows[0]['pace'], rows[0]['change']), (1., 2.5))
        self.assertEqual(V.judge(watch, quotes, self.NOW)[0][0]['change'], -18.)
        got = F.on_today([dict(symbol='A', id='1', close=100., volume20=1000.), dict(symbol='B', id='2', close=100., volume20=1000.)], quotes, dict(A=.8, B=.8))
        self.assertEqual([x['volume20'] for x in got], [1250., 1000.])

    def test_a_swing_setup_moves_to_the_new_scale(self):
        r = dict(symbol='A', id='1', setup='reclaim', state='IN TRADE', trigger=98., entry=99., stop=92., target=113., close=100., last=100., left=9, risk_notes=[])
        got = SE.live_step(SE.on_scale(r, self.QUOTE, .8), self.QUOTE)
        self.assertEqual((got['state'], got['stop'], got['entry']), ('IN TRADE', 73.6, 79.2))
        self.assertEqual(SE.live_step(SE.on_scale(r, self.QUOTE), self.QUOTE)['state'], 'STOP')      # what it showed before

    def test_the_25_percent_list_measures_from_the_new_average(self):
        r = dict(symbol='A', id='1', ma20=108., close=100., value20=20.)
        q = {'1': dict(self.QUOTE, last_price=80.)}
        self.assertEqual([x['side'] for x in ST.pick([r], q)], ['BUY'])
        self.assertEqual(ST.pick([dict(r, notice=.8)], q), [])

    def test_a_week_long_trade_is_followed_through_a_small_bonus(self):
        pn = flat(days=12, price=100.)
        day, ex = str(pn.days[8]), str(pn.days[9])
        new = lambda: dict(symbol='S000', id='1', side='BUY', day=day, entry=100., stop=92., target=130., state='OPEN', last=100., last_day=day, seen=1, net=-.5)
        with tempfile.TemporaryDirectory() as home:
            seen = new()                                              # settled on the evening of the entry day ...
            pn.upto(day).save(Path(home)/'panel.npz')
            ST.settle([seen], home)
            scale(pn, 0, 9, .8)
            out, _ = P.catch_up(pn, [dict(symbol='S000', day=ex, ratio=.8)])
            out.save(Path(home)/'panel.npz')
            ST.settle([seen], home)
            late = new()                                              # ... and only after the bonus, from the saved list
            (Path(home)/'corporate_actions.json').write_text(json.dumps(dict(checked=ex, events=[dict(symbol='S000', day=ex, ratio=.8)])), 'utf-8')
            ST.settle([late], home)
        for t in (seen, late):
            self.assertEqual((t['state'], t['seen'], round(t['last'], 1)), ('OPEN', 4, 100.))

    def test_a_saved_report_counts_a_small_bonus(self):
        from insights.fundamentals.service import Fundamentals
        pn = flat(days=12, price=80.)
        with tempfile.TemporaryDirectory() as root:
            home = G.folder(root)
            pn.save(home/'panel.npz')
            (home/'corporate_actions.json').write_text(json.dumps(dict(checked='x', events=[dict(symbol='S000', day=str(pn.days[9]), ratio=.8)])), 'utf-8')
            fa = Fundamentals.__new__(Fundamentals)
            fa.root = Path(root)
            path = Path(root)/'journal.json'
            fa._path = lambda *a: path
            path.write_text(json.dumps([dict(symbol='S000', day=str(pn.days[5]), price=100.)]), 'utf-8')
            self.assertEqual(fa.saved()['rows'][0]['since'], 0.)


if __name__ == '__main__':
    unittest.main()
