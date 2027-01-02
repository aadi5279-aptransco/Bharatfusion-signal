"""Strong stocks (30 Dec 2026): fundamentals and technicals together, one row a share. Every company and price is made up."""
import json
import os
import tempfile
import unittest
from unittest import mock
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from insights import strong as ST
from insights.config import IST
from insights.fundamentals import book as BK, strength as X
from insights.smart_money import panel as P, results as R, scans as S, strong_tech as T
from insights.tests.test_smart_money import made_up

YEARS = [f'Mar {y}' for y in range(2017, 2027)]
QUARTERS = ['Sep 2025', 'Dec 2025', 'Mar 2026', 'Jun 2026', 'Sep 2026']


def company(sales=1.2, profit=1.25, roce=25., debt=.1, cash=1., quarter=1.3, years=YEARS, promoters=(60., 60.), **top):
    """A made-up company page: sales and profit grow by a fixed factor a year."""
    n = len(years)
    s, p = [100*sales**k for k in range(n)], [10*profit**k for k in range(n)]
    eq = [50*1.2**k for k in range(n)]
    return dict(symbol='MADEUP', name='Made Up Ltd', sector='Things', top=dict({'Market Cap': 5000., 'Stock P/E': 20., 'Current Price': 100.}, **top),
                profit_loss=dict(columns=years+['TTM'], rows={'Sales': s+[s[-1]], 'Operating Profit': [x*.2 for x in s]+[1.], 'OPM %': [20.]*n+[20.], 'Interest': [1.]*n+[1.],
                                                             'Profit before tax': [x*1.3 for x in p]+[1.], 'Net Profit': p+[p[-1]], 'EPS in Rs': p+[p[-1]]}),
                balance_sheet=dict(columns=years, rows={'Equity Capital': [5.]*n, 'Reserves': eq, 'Borrowings': [debt*(5+x) for x in eq], 'Total Assets': [3*x for x in eq]}),
                cash_flow=dict(columns=years, rows={'Cash from Operating Activity': [cash*x for x in p]}), ratios=dict(columns=years, rows={'ROCE %': [roce]*n}),
                quarters=dict(columns=QUARTERS, rows={'Sales': [30., 31., 32., 33., 36.], 'Net Profit': [10., 11., 12., 12., 10*quarter]}),
                shareholding=dict(columns=QUARTERS, rows={'Promoters': [promoters[0]]*4+[promoters[1]]}))


NOW = date(2026, 12, 30)


class StrengthTests(unittest.TestCase):
    def test_a_strong_a_mixed_and_a_weak_company(self):
        good = X.judge(X.measure(company(), NOW))
        self.assertEqual((good['verdict'], good['met'], good['of']), ('STRONG', 8, 8))
        self.assertEqual(X.judge(X.measure(company(sales=1.02, profit=1.03, quarter=.9), NOW))['verdict'], 'MIXED')
        self.assertEqual(X.judge(X.measure(company(sales=1., profit=.9, roce=5., debt=2., cash=.2, quarter=.5), NOW))['verdict'], 'WEAK')
        self.assertEqual(X.judge(None)['verdict'], 'UNKNOWN')

    def test_never_strong_with_little_return_or_no_cash_behind_the_profit(self):
        for bad in (dict(roce=8.), dict(cash=-1.)):
            got = X.judge(X.measure(company(**bad), NOW))
            self.assertEqual((got['verdict'], got['met']), ('MIXED', 7), bad)

    def test_only_what_was_public_on_the_day_is_used(self):
        st = company()
        m = X.measure(st, date(2025, 6, 1))                  # the year to March 2025 is published by mid June
        self.assertEqual((m['year'], m['quarter']), ('Mar 2024', None))
        self.assertEqual(X.measure(st, date(2025, 6, 20))['year'], 'Mar 2025')
        self.assertEqual(X.measure(st, date(2026, 11, 13))['quarter'], 'Jun 2026')
        self.assertEqual(X.measure(st, date(2026, 11, 15))['quarter'], 'Sep 2026')
        self.assertIsNone(X.measure(st, date(2018, 7, 1)))   # too few years

    def test_years_marked_standalone_count(self):
        st = company(years=[y+(' (S)' if y < 'Mar 2024' else '') for y in YEARS])
        self.assertEqual(X.measure(st, NOW)['sales3'], X.measure(company(), NOW)['sales3'])

    def test_a_missing_figure_is_unknown_not_failed(self):
        st = company()
        st['shareholding'] = {}
        got = X.judge(X.measure(st, NOW))
        self.assertEqual((got['met'], got['of']), (7, 7))
        self.assertIsNone(got['checks'][-1]['ok'])

    def test_the_multibagger_rule(self):
        self.assertTrue(X.compounder(X.measure(company(), NOW), 1.2))
        for bad, peg in ((dict(roce=17.), 1.), (dict(sales=1.05), 1.), (dict(cash=.5), 1.), ({}, 3.), ({}, -1.)):
            self.assertFalse(X.compounder(X.measure(company(**bad), NOW), peg), (bad, peg))


class Pages:
    """A stand-in for the Fundamental Analysis service: its folder, and pages that arrive when asked for."""
    def __init__(self, home, answer=None):
        self.home, self.asked, self.answer = Path(home), [], answer

    def statements(self, symbol, now, refresh=False, max_age=0):
        self.asked.append(symbol)
        if isinstance(self.answer, Exception):
            raise self.answer
        put(self.home, symbol, company(), str(now.date()))


def put(home, symbol, st, day='2026-12-29'):
    f = Path(home)/'pages'
    f.mkdir(parents=True, exist_ok=True)
    (f/f'{symbol}.json').write_text(json.dumps(dict(day=day, url='u', statements=dict(st, symbol=symbol))), 'utf-8')


class BookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = datetime(2026, 12, 30, 10, tzinfo=IST)

    def book(self, answer=None):
        self.waits = []
        return BK.Book(Pages(self.tmp.name, answer), sleep=self.waits.append, clock=lambda: self.now)

    def done(self, b):
        if b._worker:
            b._worker.join(10)

    def test_the_figures_are_kept_for_the_next_start_and_made_again_after_a_change(self):
        put(self.tmp.name, 'ACME', company())
        put(self.tmp.name, 'BETA', company(roce=8.))
        first = self.book().rows()
        with mock.patch.object(BK.Book, '_row', side_effect=AssertionError('worked out again')):
            self.assertEqual(self.book().rows(), first)
        put(self.tmp.name, 'BETA', company(roce=31.), day='2026-12-30')
        os.utime(Path(self.tmp.name)/'pages'/'BETA.json', ns=(5, 5))
        again = self.book().rows()
        self.assertEqual((again['ACME'], again['BETA']['read']), (first['ACME'], '2026-12-30'))
        with mock.patch.object(BK.Book, '_rules', staticmethod(lambda: 'newer code')), mock.patch.object(BK.Book, '_row', side_effect=ValueError()) as made:
            self.assertEqual(self.book().rows(), {})                          # an update of the app never shows old figures
            self.assertEqual(made.call_count, 2)
        (Path(self.tmp.name)/'pages_figures.json').write_text('{"half', 'utf-8')
        self.assertEqual(set(self.book().rows()), {'ACME', 'BETA'})

    def test_missing_pages_are_read_once_and_kept(self):
        b = self.book()
        put(self.tmp.name, 'HAVE', company())
        self.assertEqual(b.ask(['HAVE', 'NEW1', 'NEW2', 'NEW1']), 2)
        self.done(b)
        self.assertEqual((b.fa.asked, self.waits), (['NEW1', 'NEW2'], [BK.GAP, BK.GAP]))
        self.assertEqual(b.ask(['HAVE', 'NEW1', 'NEW2']), 0)
        self.assertEqual(b.rows()['NEW1']['verdict'], 'STRONG')

    def test_a_refusal_pauses_and_a_share_without_a_page_is_left_alone(self):
        b = self.book(PermissionError('no'))
        b.ask(['A', 'B'])
        self.done(b)
        self.assertEqual(b.fa.asked, ['A'])
        self.assertIn('paused', b.note)
        b.ask(['A', 'B'])
        self.assertEqual(b.fa.asked, ['A'])
        c = self.book(ValueError('No company page'))
        c.ask(['ETF'])
        self.done(c)
        self.assertEqual(c.missing(['ETF', 'B']), ['B'])

    def test_a_page_is_read_again_when_the_next_quarter_is_out(self):
        self.assertFalse(BK.stale('2026-12-01', 'Sep 2026', date(2026, 12, 30)))
        self.assertTrue(BK.stale('2026-12-01', 'Sep 2026', date(2027, 2, 14)))
        self.assertFalse(BK.stale('2027-02-10', 'Dec 2026', date(2027, 2, 20)))
        self.assertTrue(BK.stale('2026-09-01', None, NOW))

    def test_a_broken_page_is_skipped(self):
        b = self.book()
        put(self.tmp.name, 'GOOD', company())
        (Path(self.tmp.name)/'pages'/'BAD.json').write_text('{', 'utf-8')
        self.assertEqual(list(b.rows()), ['GOOD'])


def tech(symbol, **kw):
    return dict(dict(symbol=symbol, id=symbol, lists=['near'], close=100., change=1., rs=90., stage=2., checks=7., rsi=55., atr=3., sma50=95., sma200=80., off_high=-3., value_cr=50.,
                     updown=1.5, age=40., ma20=97., range20=2.), **kw)


def funds(st=None, **kw):
    m = X.measure(st or company(), NOW)
    return dict(symbol='x', figures=m, compounder=X.compounder(m, 1.), **X.judge(m), **kw)


class PickTests(unittest.TestCase):
    def test_both_checks_are_needed_and_a_share_is_shown_once(self):
        fine = funds(company(roce=17.))                        # strong, but not a compounder
        table = [tech('BOTH'), tech('HOT', rsi=75.), tech('DOWN', stage=4., rs=20.), tech('POOR'), tech('UNREAD'), tech('GROW')]
        got = ST.pick(table, dict(BOTH=fine, HOT=fine, DOWN=fine, POOR=funds(company(roce=5., cash=.1, debt=3.)), GROW=funds()))
        self.assertEqual({t: [x['symbol'] for x in got[t]['rows']] for t in got}, dict(multibagger=['GROW'], swing=['BOTH'], positional=['HOT']))
        self.assertEqual({(o['symbol'], o['tab']) for o in got['positional']['other']}, {('GROW', 'multibagger'), ('BOTH', 'swing')})
        everywhere = [x['symbol'] for t in got.values() for x in t['rows']]
        self.assertEqual(len(everywhere), len(set(everywhere)))

    def test_the_best_come_first_and_the_list_stays_short(self):
        fine = funds(company(roce=17.))
        table = [tech(f'S{k:02d}', rs=70.+k) for k in range(25)]
        got = ST.pick(table, {r['symbol']: fine for r in table})
        self.assertEqual(got['swing']['rows'][0]['symbol'], 'S24')
        self.assertEqual((len(got['swing']['rows']), len(got['positional']['rows'])), (ST.SHOWN['swing'], ST.SHOWN['positional']))

    def test_levels_follow_the_shares_own_range(self):
        p = ST.plan('swing', tech('A'))
        self.assertEqual((p['entry'], p['stop'], p['target1'], p['target2'], p['target3'], p['risk_pct']), (100., 94., 106., 112., 118., 6.))
        self.assertEqual((ST.plan('multibagger', tech('A')), ST.plan('swing', tech('A', atr=None)), ST.plan('swing', tech('A', atr=60.))), ({}, {}, {}))


RULE = dict(BUY=dict(lead=.5, rvol=1.5, strong=False), SELL=dict(lead=.5, rvol=1.5, strong=False))
STRICT = dict(RULE, BUY=dict(lead=.5, rvol=1.5, strong=True))


def quotes(**moves):
    """Forty quiet shares and the named ones: symbol -> (change %, volume against usual, price, VWAP)."""
    rows = [dict(symbol=f'Q{k}', id=str(k), price=100., change=0., rvol=1., quote_vwap=100., upper=120., lower=80.) for k in range(40)]
    return rows+[dict(symbol=s, id=s, price=p, change=c, rvol=v, quote_vwap=w, upper=120., lower=80.) for s, (c, v, p, w) in moves.items()]


class MomentumTests(unittest.TestCase):
    NOW = datetime(2026, 12, 30, 10, 0, tzinfo=IST)

    def test_only_force_with_volume_on_the_right_side_of_vwap(self):
        rows = quotes(UP=(3., 3., 103., 102.), QUIET=(3., 1., 103., 102.), UNDER=(3., 3., 103., 104.), SMALL=(.5, 3., 100.5, 100.2), DROP=(-3., 2., 97., 98.))
        t = {r['symbol']: tech(r['symbol'], ma20=100.) for r in rows}
        got = ST.momentum(rows, t, {}, self.NOW, RULE)
        self.assertEqual({k: [x['symbol'] for x in v] for k, v in got.items()}, dict(BUY=['UP'], SELL=['DROP']))
        up = got['BUY'][0]
        self.assertEqual((up['lead'], up['verdict'], up['stop']), (1.5, 'UNKNOWN', 102.))
        self.assertEqual((up['target1'], up['target2'], up['target3']), (104., 105., 106.))
        drop = got['SELL'][0]
        self.assertTrue(drop['target3'] < drop['target2'] < drop['target1'] < drop['price'] < drop['stop'])

    def test_a_buy_needs_a_strong_business_and_an_unread_one_is_marked(self):
        rows = quotes(WEAKUP=(3., 3., 103., 102.), GOODUP=(3., 3., 103., 102.), NEWUP=(3., 3., 103., 102.), GOODDOWN=(-3., 3., 97., 98.))
        t = {r['symbol']: tech(r['symbol'], ma20=100.) for r in rows}
        book = dict(WEAKUP=dict(verdict='WEAK'), GOODUP=dict(verdict='STRONG'), GOODDOWN=dict(verdict='STRONG'))
        got = ST.momentum(rows, t, book, self.NOW, STRICT)
        self.assertEqual({x['symbol']: x['verdict'] for x in got['BUY']}, dict(GOODUP='STRONG', NEWUP='UNKNOWN'))
        self.assertEqual([x['symbol'] for x in got['SELL']], ['GOODDOWN'])

    def test_the_live_rule_is_the_tested_one(self):
        r = R.STRONG_INTRADAY['rule']
        self.assertEqual((r['BUY'], r['SELL']), (dict(lead=1., rvol=1.5, strong=True), dict(lead=1., rvol=3., strong=False)))
        self.assertEqual([c.strftime('%H:%M') for c in ST.CHECKS], ['10:30'])

    def test_stretched_and_circuit_shares_are_left_out(self):
        rows = quotes(FAR=(3., 3., 103., 102.), LOCKED=(3., 3., 119.9, 118.))
        t = {r['symbol']: tech(r['symbol'], ma20=100.) for r in rows}
        t['FAR']['ma20'] = 80.
        self.assertEqual(ST.momentum(rows, t, {}, self.NOW, RULE)['BUY'], [])
        self.assertEqual(ST.momentum(rows[:20], t, {}, self.NOW, RULE), dict(BUY=[], SELL=[]))        # too few quotes to know the market


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.round = None
        self.book = BK.Book(Pages(self.home), sleep=lambda s: None, clock=lambda: datetime(2026, 12, 30, 10, tzinfo=IST))
        self.st = ST.Strong(self.home, self.home, self.book, live=lambda: self.round, extra=lambda: [('UP', 'BUY', '09:30 footprint')], fno=lambda: {'UP'})

    def test_the_table_is_made_from_the_evening_build(self):
        pn = made_up(shares=60, days=420)
        t = S.everything(pn)
        out = T.build(t, pn.days[-1], {'S059': '9'}, self.home, dict(near=['S059'], leaders=['S059', 'S001']))
        row = {r['symbol']: r for r in out['rows']}['S059']
        self.assertEqual((row['id'], row['lists']), ('9', ['near', 'leaders']))
        self.assertAlmostEqual(row['close'], round(float(pn.close[-1, 59]), 2))
        self.assertTrue(0 <= row['rsi'] <= 100 and row['atr'] > 0)
        self.assertEqual(self.st.table()['asof'], str(pn.days[-1]))

    def test_age_counts_sessions_in_the_present_stage(self):
        import pandas as pd
        self.assertEqual(list(T.age(pd.DataFrame(dict(a=[1., 2., 2.], b=[2., 2., 2.], c=[2., 2., np.nan], d=[2., 2., 4.])))), [2, 3, 0, 1])

    def test_a_tab_lists_records_and_follows_its_picks(self):
        pn = made_up(shares=3, days=60)
        pn.data['close'][-1] = pn.data['close'][-2]*np.array([1.1, 1., 1.])
        pn.save(self.home/'panel.npz')
        put(self.home, 'S000', company(roce=17.))
        day = str(pn.days[-2])
        (self.home/'strong_tech.json').write_text(json.dumps(dict(asof=day, market=dict(up=True), rows=[tech('S000')])), 'utf-8')
        out = self.st.tab('swing')
        self.assertEqual([(r['symbol'], r['facts']['verdict'], r['stop']) for r in out['rows']], [('S000', 'STRONG', 94.)])
        self.assertEqual(out['record']['n'], 1)
        self.assertAlmostEqual(out['record']['mean'], 10., places=1)
        self.st.tab('swing')
        self.assertEqual(len(json.loads((self.home/'strong_journal.json').read_text('utf-8'))), 1)        # shown again, written once
        self.assertEqual(self.st.tab('multibagger')['rows'], [])
        with self.assertRaises(ValueError):
            self.st.tab('intraday')

    def test_without_the_evening_table_it_says_so(self):
        self.assertEqual(self.st.tab('positional')['status'], 'WAITING')

    def test_intraday_picks_are_taken_at_the_tested_time_and_followed(self):
        rows = quotes(UP=(3., 3., 103., 102.), UNREAD=(4., 3., 104., 103.))
        put(self.home, 'UP', company())
        self.book.fa.answer = ValueError('no page')                    # UNREAD stays unread
        (self.home/'strong_tech.json').write_text(json.dumps(dict(asof='2026-12-29', rows=[tech(r['symbol'], ma20=100.) for r in rows])), 'utf-8')
        at = lambda h, m: datetime(2026, 12, 30, h, m, tzinfo=IST)
        self.round = dict(day='2026-12-30', rows=rows, checked='x')
        self.st.tick(at(10, 1))
        early = self.st.intraday(at(10, 1))
        self.assertEqual((early['picks'], {x['symbol'] for x in early['now']['BUY']}), ([], {'UP', 'UNREAD'}))
        self.st.tick(at(10, 31))
        got = self.st.intraday(at(10, 31))
        self.assertEqual([(x['symbol'], x['entry'], x['state'], x['lists']) for x in got['picks']], [('UP', 103., 'OPEN', ['09:30 footprint'])])
        self.assertEqual([x['symbol'] for x in got['now']['BUY']], ['UNREAD'])       # a pick is not repeated under "moving now"
        up = next(r for r in rows if r['symbol'] == 'UP')
        up['price'] = 104.03
        self.st.tick(at(10, 41))
        self.assertAlmostEqual(self.st.intraday(at(10, 41))['picks'][0]['net'], .9)
        up['price'] = 101.9
        self.st.tick(at(11, 0))
        x = self.st.intraday(at(11, 0))['picks'][0]
        self.assertEqual((x['state'], x['net'] < -1), ('STOPPED', True))
        self.assertEqual(len(self.st.intraday(at(11, 0))['picks']), 1)

    def test_a_pick_saved_without_targets_still_shows_three(self):
        pick = dict(symbol='OLD', side='SELL', entry=100., stop=101., state='OPEN', last=99.)
        (self.home/'strong_day.json').write_text(json.dumps(dict(day='2026-12-30', checks=['10:30'], picks=[pick, dict(pick, symbol='NEW', target1=98.5)])), 'utf-8')
        old, new = self.st.intraday(datetime(2026, 12, 30, 21, 0, tzinfo=IST))['picks']
        self.assertEqual((old['target1'], old['target2'], old['target3']), (99., 98., 97.))
        self.assertEqual(new['target1'], 98.5)

    def test_yesterdays_quotes_make_no_picks(self):
        self.round = dict(day='2026-12-29', rows=quotes(UP=(3., 3., 103., 102.)))
        self.st.tick(datetime(2026, 12, 30, 10, 1, tzinfo=IST))
        self.assertFalse((self.home/'strong_day.json').exists())
        self.assertEqual(self.st.intraday(datetime(2026, 12, 30, 10, 1, tzinfo=IST))['status'], 'WAITING')


class TextTests(unittest.TestCase):
    def test_every_tab_says_its_rule_and_what_was_measured(self):
        for tab in ('intraday', 'swing', 'positional', 'multibagger'):
            t = R.STRONG_TEXT[tab]
            self.assertTrue(len(t['rule']) > 60 and len(t['result']) > 60 and isinstance(t['watch'], bool), tab)


if __name__ == '__main__':
    unittest.main()
