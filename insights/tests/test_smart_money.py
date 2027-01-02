"""Smart money engine: price table, rules, trades, daily build, live intraday check and tab view. All prices are made up."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights.config import IST
from insights.smart_money import engine as G, live as L, panel as P, scans as S, trades as T, view as V


def made_up(shares=260, days=420, seed=3):
    """A random walk per share; share k drifts up more the higher k is, so RS should rank them in that order."""
    rng = np.random.default_rng(seed)
    start = date(2025, 1, 1)
    d, out = start, []
    while len(out) < days:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    drift = np.linspace(-.001, .002, shares)
    r = rng.normal(drift, .015, size=(days, shares))
    c = 100*np.exp(np.cumsum(r, axis=0))
    o = c*(1+rng.normal(0, .003, c.shape))
    h = np.maximum(o, c)*(1+np.abs(rng.normal(0, .005, c.shape)))
    lo = np.minimum(o, c)*(1-np.abs(rng.normal(0, .005, c.shape)))
    v = np.full(c.shape, 2e5)*(1+np.abs(rng.normal(0, .3, c.shape)))
    data = dict(open=o, high=h, low=lo, close=c, volume=v, delivery=np.full(c.shape, np.nan))
    return P.Panel(np.array(out, dtype='U10'), np.array([f'S{k:03d}' for k in range(shares)], dtype='U32'), data)


def bhav_csv(day, rows):
    head = 'SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER'
    stamp = day.strftime('%d-%b-%Y')
    lines = [head]+[f'{s}, EQ, {stamp}, {p}, {c}, {c*1.01:.2f}, {c*.99:.2f}, {c}, {c}, {c}, 300000, 1, 1, 150000, 50.00' for s, p, c in rows]
    return ('\n'.join(lines)+'\n').encode()


class PanelTest(unittest.TestCase):
    def test_bhavcopy_is_read_and_checked(self):
        day = date(2026, 12, 14)
        rows = [(f'S{k:03d}', 100., 101.) for k in range(600)]
        got = P.parse_bhavcopy(bhav_csv(day, rows), day)
        self.assertEqual(got['S001']['close'], 101.)
        self.assertEqual(got['S001']['delivery'], 50.)
        with self.assertRaises(P.SourceError):
            P.parse_bhavcopy(bhav_csv(day, rows), date(2026, 12, 15))
        with self.assertRaises(P.SourceError):
            P.parse_bhavcopy(bhav_csv(day, rows[:10]), day)
        with self.assertRaises(P.SourceError):
            P.parse_bhavcopy(b'<html>blocked</html>', day)

    def test_a_split_scales_older_prices(self):
        pn = made_up(shares=3, days=30)
        last = pn.close[-1].copy()
        day = date.fromisoformat(pn.days[-1])+timedelta(days=3)
        rows = {s: dict(open=last[j], high=last[j], low=last[j], close=last[j], volume=1., delivery=40., previous=last[j]) for j, s in enumerate(pn.symbols)}
        rows['S001'].update({k: last[1]/2 for k in ('open', 'high', 'low', 'close')})
        rows['S001']['previous'] = last[1]/2                       # A two-for-one split.
        out, adjusted = P.add_day(pn, day, rows)
        self.assertEqual([s for s, _ in adjusted], ['S001'])
        self.assertAlmostEqual(out.close[-2, 1], last[1]/2)
        self.assertAlmostEqual(out.close[-2, 0], last[0])
        self.assertEqual(out.days[-1], day.isoformat())
        self.assertEqual(out.delivery[-1, 0], 40.)
        again, none = P.add_day(out, day, rows)
        self.assertEqual(len(again.days), len(out.days))

    def test_save_and_load(self):
        pn = made_up(shares=4, days=20)
        with tempfile.TemporaryDirectory() as d:
            pn.save(Path(d)/'p.npz')
            back = P.Panel.load(Path(d)/'p.npz')
        self.assertEqual(list(back.days), list(pn.days))
        np.testing.assert_allclose(back.close, pn.close, rtol=1e-6)


class RulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pn = made_up()
        cls.t = S.everything(cls.pn)

    def test_rs_rating_follows_the_returns(self):
        rs = self.t['rs'].iloc[-1].dropna()
        self.assertGreater(len(rs), 200)
        self.assertTrue(rs.between(1, 99).all())
        top, bottom = rs.sort_values().index[-20:], rs.sort_values().index[:20]
        self.assertGreater(np.mean([int(s[1:]) for s in top]), np.mean([int(s[1:]) for s in bottom]))

    def test_stage_needs_five_sessions_to_change(self):
        idx = pd.Index(range(300))
        m = pd.Series(np.r_[np.linspace(100, 80, 200), np.linspace(80, 120, 100)], index=idx)
        c = m*1.03
        x = dict(sma150=m.to_frame('A'), c=c.to_frame('A'))
        st = S.stages(x)['A']
        self.assertEqual(st.iloc[-1], 2)
        self.assertTrue(st.iloc[150:190].isin([1, 4]).all())

    def test_template_counts_eight_points(self):
        score = self.t['template'].iloc[-1]
        self.assertTrue(score.between(0, 8).all())
        self.assertTrue((self.t['price_checks'].iloc[-1] <= 7).all())

    def test_lists_are_liquid_and_strong(self):
        lists = S.simple_lists(self.t, self.pn.days[-1])
        rs = self.t['rs'].iloc[-1]
        for s in lists['leaders'][lists['leaders']].index:
            self.assertGreaterEqual(rs[s], 80)
            self.assertEqual(self.t['template'].iloc[-1][s], 8)

    def test_vcp_found_on_a_drawn_base(self):
        up = np.linspace(50, 100, 80)
        legs = [(100, 80, 15), (80, 97, 15), (97, 88, 12), (88, 96, 12), (96, 92, 8), (92, 95.5, 8)]
        c = list(up)
        for a, b, n in legs:
            c += list(np.linspace(a, b, n))[1:]
        c = np.array(c)
        h, l = c*1.003, c*.997
        v = np.r_[np.full(len(c)-10, 1e6), np.full(10, 4e5)]
        got = S.vcp_at(h, l, c, v, len(c)-1)
        self.assertIsNotNone(got)
        self.assertEqual(got['state'], 'VCP')
        self.assertEqual(len(got['pullbacks']), 3)
        self.assertGreater(got['pullbacks'][0], got['pullbacks'][-1])

    def test_darvas_box_and_breakout(self):
        c = np.r_[np.linspace(50, 100, 60), [99, 98, 96, 95, 97, 96, 97, 98, 99, 104]]
        h, l = c+.5, c-.5
        box = S.darvas_at(h, l, c, np.maximum.accumulate(h), len(c)-1)
        self.assertIsNotNone(box)
        self.assertAlmostEqual(box['top'], 100.5)
        self.assertLess(box['bottom'], box['top'])

    def test_pocket_pivot_needs_the_biggest_volume(self):
        n = 80
        c = pd.DataFrame({'A': np.linspace(100, 130, n)})
        v = pd.DataFrame({'A': np.full(n, 1e5)})
        c.iloc[70, 0] = c.iloc[69, 0]-1
        v.iloc[70, 0] = 5e5
        v.iloc[-1, 0] = 6e5
        x = dict(c=c, v=v, sma50=c.rolling(50).mean())
        p = S.pocket(x)['A']
        self.assertTrue(p.iloc[-1])
        v.iloc[-1, 0] = 4e5
        self.assertFalse(S.pocket(dict(c=c, v=v, sma50=c.rolling(50).mean()))['A'].iloc[-1])


class TradeTest(unittest.TestCase):
    def test_stop_trail_and_time(self):
        c = np.array([100, 101, 102, 103, 104, 103, 99.] + [99.]*5)
        o, h, l = c.copy(), c+.5, c-.5
        line = np.full(len(c), 100.)
        tr = T.follow(o, h, l, c, line, 1, 90., 'darvas')
        self.assertEqual(tr['why'], 'Closed under the trailing average')
        self.assertEqual(tr['exit_i'], 7)
        tr = T.follow(o, h, l, c, line, 1, 99., 'darvas')
        self.assertEqual(tr['why'], 'Stopped')
        tr = T.follow(o, h, l, c, None, 1, 50., 'x', longest=3)
        self.assertEqual(tr['why'], 'Time limit')
        self.assertAlmostEqual(T.net(dict(entry=100., exit=110.)), 9.5)
        self.assertIsNone(T.follow(o, h, l, c, line, 1, 200., 'darvas'))


class BuildTest(unittest.TestCase):
    def test_daily_build_adds_the_bhavcopy_and_writes_every_list(self):
        pn = made_up(shares=260, days=420)
        last = date.fromisoformat(pn.days[-1])
        nxt = last+timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        rows = [(s, round(float(pn.close[-1, j]), 2), round(float(pn.close[-1, j])*1.01, 2)) for j, s in enumerate(pn.symbols)]
        rows += [(f'X{k:03d}', 10., 10.) for k in range(300)]
        fetched = []

        def fetch(day):
            fetched.append(day)
            if day == nxt:
                return bhav_csv(day, rows)
            raise P.SourceError('not published')
        with tempfile.TemporaryDirectory() as root:
            home = G.folder(root)
            pn.save(home/'panel.npz')
            now = datetime.combine(nxt, datetime.min.time(), IST).replace(hour=19)
            out = G.build(root, now, log=lambda m: None, fetch=fetch, pause=0, with_model=True)
            saved = json.loads((home/'daily.json').read_text('utf-8'))
            self.assertTrue((home/'model.txt').exists())
        self.assertEqual(out['asof'], nxt.isoformat())
        self.assertEqual(saved['asof'], nxt.isoformat())
        self.assertEqual(set(saved['lists']), set(V.LISTS))
        self.assertEqual(len(saved['lists']['ai']), 30)
        self.assertTrue(all(0 <= r['ai'] <= 100 for r in saved['lists']['ai']))
        self.assertIn('up', saved['market'])
        self.assertTrue(saved['watch']['strong'])
        self.assertTrue(all(r['rs'] >= 70 for r in saved['watch']['strong']))
        self.assertIn(nxt, fetched)

    def test_no_history_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as root:
            out = G.build(root, datetime(2026, 12, 15, 19, tzinfo=IST), log=lambda m: None)
        self.assertEqual(out['status'], 'NO PRICE HISTORY')


class Broker:
    def __init__(self, quotes):
        self.quotes, self.calls = quotes, 0

    def market_quotes(self, items, now=None):
        self.calls += 1
        return self.quotes


HOLIDAYS = {'year': 2026, 'holidays': []}


class LiveTest(unittest.TestCase):
    def watch(self):
        return dict(strong=[dict(symbol='AAA', id='1', rs=95, stage=2, volume20=1e6), dict(symbol='BBB', id='2', rs=80, stage=2, volume20=1e6)],
                    weak=[dict(symbol='ZZZ', id='9', rs=5, stage=4, volume20=1e6)])

    def quotes(self, a=102., z=97.):
        q = lambda price, change, vwap, vol, lo, hi: dict(last_price=price, change_pct=change, average_price=vwap, volume=vol, day_low=lo, day_high=hi)
        return {'1': q(a, 2.0, 101., 9e5, 99., a), '2': q(100., 0., 100.5, 9e5, 99., 101.), '9': q(z, -3., 98., 9e5, z, 100.)}

    def test_usual_fraction(self):
        self.assertAlmostEqual(L.usual_fraction(datetime(2026, 12, 15, 11, 15, tzinfo=IST)), .365)
        self.assertIsNone(L.usual_fraction(datetime(2026, 12, 15, 9, 0, tzinfo=IST)))
        self.assertEqual(L.usual_fraction(datetime(2026, 12, 15, 15, 40, tzinfo=IST)), 1.0)

    def test_rule_and_what_is_missing(self):
        rows, market = L.judge(self.watch(), self.quotes(), datetime(2026, 12, 15, 11, 15, tzinfo=IST))
        by = {r['symbol']: r for r in rows}
        self.assertTrue(by['AAA']['meets'])
        self.assertTrue(by['ZZZ']['meets'])
        self.assertFalse(by['BBB']['meets'])
        self.assertTrue(any('VWAP' in w for w in by['BBB']['missing']))
        self.assertAlmostEqual(market, round((2-3+0)/3, 2))

    def test_signals_only_in_the_window_and_stops_follow(self):
        with tempfile.TemporaryDirectory() as root:
            sm = L.SmartMoney(Broker({}), root)
            sm.update_live(self.watch(), self.quotes(), datetime(2026, 12, 15, 10, 30, tzinfo=IST))
            self.assertEqual(sm.live()['signals'] if sm._live.get('day') else [], [])
            sm.update_live(self.watch(), self.quotes(), datetime(2026, 12, 15, 11, 20, tzinfo=IST))
            sig = {s['symbol']: s for s in sm._live['signals']}
            self.assertEqual(set(sig), {'AAA', 'ZZZ'})
            self.assertEqual(sig['AAA']['side'], 'BUY')
            self.assertEqual(sig['AAA']['stop'], 99.)
            sm.update_live(self.watch(), self.quotes(a=98.5), datetime(2026, 12, 15, 12, 0, tzinfo=IST))
            sig = {s['symbol']: s for s in sm._live['signals']}
            self.assertEqual(sig['AAA']['state'], 'STOPPED')
            self.assertEqual(len(sm._live['signals']), 2)
            again = L.SmartMoney(Broker({}), root, clock=lambda: datetime(2026, 12, 15, 12, 5, tzinfo=IST))
            self.assertEqual(len(again.live()['signals']), 2)

    def test_quotes_once_every_five_minutes_in_session_only(self):
        with tempfile.TemporaryDirectory() as root, patch.object(L, 'is_market_session', side_effect=lambda now, cal: cal is not None and 9 <= now.hour < 16):
            home = Path(root)/'smart_money'
            home.mkdir()
            (home/'daily.json').write_text(json.dumps(dict(status='OK', asof='2026-12-14', watch=self.watch())), 'utf-8')
            b = Broker(self.quotes())
            sm = L.SmartMoney(b, root, holidays=lambda: HOLIDAYS)
            sm.tick_live(datetime(2026, 12, 15, 11, 15, tzinfo=IST))
            sm.tick_live(datetime(2026, 12, 15, 11, 16, tzinfo=IST))
            self.assertEqual(b.calls, 1)
            sm2 = L.SmartMoney(b, root, holidays=lambda: None)
            sm2.tick_live(datetime(2026, 12, 15, 11, 15, tzinfo=IST))
            self.assertEqual(b.calls, 1)

    def test_build_is_due_only_with_history_and_old_lists(self):
        with tempfile.TemporaryDirectory() as root:
            sm = L.SmartMoney(Broker({}), root, spawn=lambda: None)
            evening = datetime(2026, 12, 15, 19, 0, tzinfo=IST)
            self.assertFalse(sm.build_due(evening))
            home = Path(root)/'smart_money'
            home.mkdir()
            made_up(shares=3, days=10).save(home/'panel.npz')
            self.assertTrue(sm.build_due(evening))
            (home/'daily.json').write_text(json.dumps(dict(status='OK', asof='2026-12-15')), 'utf-8')
            self.assertFalse(sm.build_due(evening))
            self.assertFalse(sm.build_due(datetime(2026, 12, 16, 10, 0, tzinfo=IST)))
            self.assertTrue(sm.build_due(datetime(2026, 12, 16, 19, 0, tzinfo=IST)))
            with patch.dict('os.environ', BHARATSIGNAL_SMART_MONEY='0'):
                self.assertFalse(sm.build_due(datetime(2026, 12, 16, 19, 0, tzinfo=IST)))


class ViewTest(unittest.TestCase):
    def daily(self, up=True):
        row = lambda s: dict(symbol=s, rs=90, stage=2, template=8, setup=dict(state='Forming', pivot=10, stop=9))
        return dict(status='OK', asof='2026-12-14', market=dict(up=up, breadth50=40), lists={k: [row('AAA'), row('BBB')] for k in V.LISTS})

    def test_tab_lists_order_and_weak_marks(self):
        out = V.tab(self.daily(), 'swing')
        keys = [l['key'] for l in out['lists']]
        self.assertEqual(sorted(keys), sorted(V.TABS['swing']))
        order = [(l['lost'], -l['rank']) for l in out['lists']]
        self.assertEqual(order, sorted(order))
        self.assertFalse(out['lists'][0]['lost'])
        vcp = next(l for l in out['lists'] if l['key'] == 'vcp')
        self.assertTrue(vcp['lost'])
        self.assertTrue(any('lost money' in w for w in vcp['rows'][0]['weak']))
        self.assertTrue(any('forming' in w.lower() for w in vcp['rows'][0]['weak']))
        down = V.tab(self.daily(up=False), 'positional')
        self.assertTrue(all(V.MARKET_WEAK in r['weak'] for l in down['lists'] for r in l['rows']))
        self.assertEqual(down['lists'][-1]['key'], 'ai')
        self.assertIn('not approved', down['lists'][-1]['tested'])

    def test_fno_and_waiting(self):
        out = V.tab(self.daily(), 'fno', fno={'AAA'}, live=dict(rows=[dict(symbol='AAA'), dict(symbol='BBB')], signals=[dict(symbol='BBB')]))
        self.assertTrue(all(r['symbol'] == 'AAA' for l in out['lists'] for r in l['rows']))
        self.assertEqual([r['symbol'] for r in out['live']['rows']], ['AAA'])
        self.assertEqual(out['live']['signals'], [])
        self.assertEqual(V.tab({}, 'swing')['status'], 'WAITING FOR FIRST BUILD')


if __name__ == '__main__':
    unittest.main()
