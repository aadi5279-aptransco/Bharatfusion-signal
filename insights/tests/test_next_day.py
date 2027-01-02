"""The next-session analysis of NIFTY and SENSEX on Premarket analysis (insights/nextday). All prices are made up."""
import json
import math
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.nextday import desk as D, levels as L, model as M, report as R, world as W

FRIDAY, MONDAY = date(2026, 12, 18), date(2026, 12, 21)
HOLIDAYS = {date(2026, 12, 25)}


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def candles(seed=1, end=FRIDAY, n=420, level=25_000., vol=.008, step='B'):
    """Made-up daily candles to `end`."""
    r = np.random.default_rng(seed)
    days = pd.date_range(end=pd.Timestamp(end), periods=n, freq=step)
    c = level*np.exp(np.cumsum(r.normal(0, vol, n)))
    c *= level/c[-1]
    o = np.r_[c[0], c[:-1]]*np.exp(r.normal(0, vol/3, n))
    h, l = np.maximum(o, c)*(1+abs(r.normal(0, vol/2, n))), np.minimum(o, c)*(1-abs(r.normal(0, vol/2, n)))
    return pd.DataFrame(dict(open=o, high=h, low=l, close=c), index=days)


def markets(us=0., asia=0., us_day=True):
    """Friday's close in India; `us`: what New York did on Friday, %; `asia`: how Tokyo and Hong Kong opened on Monday, % (None: not open yet)."""
    out = {k: candles(i+2, level=100.*(i+1)) for i, k in enumerate(W.CODES)}
    out.update(NIFTY=candles(1), SENSEX=candles(1, level=82_000.), BANKNIFTY=candles(1, level=60_000.), VIX=candles(3, level=13., vol=.04))
    for k in ('SPX', 'NASDAQ'):
        x = out[k].copy()
        if us_day:
            x.iloc[-1] = x.close.iloc[-2]*(1+us/100)
        else:
            x = x.iloc[:-1]
        out[k] = x
    if not us_day:
        for k in ('USVIX', 'US10Y', 'CRUDE', 'GOLD', 'USDINR', 'DXY'):
            out[k] = out[k].iloc[:-1]
    if asia is not None:
        for k in ('NIKKEI', 'HANGSENG'):
            p = out[k].close.iloc[-1]*(1+asia/100)
            out[k] = pd.concat([out[k], pd.DataFrame(dict(open=p, high=p, low=p, close=p), index=[pd.Timestamp(MONDAY)])])
    return out


class WorldTest(unittest.TestCase):
    def test_only_news_after_our_close_counts(self):
        m = markets(us=-2., asia=-1.)
        self.assertAlmostEqual(W.since_close(m['SPX'], FRIDAY, MONDAY), -2., 6)                  # New York's Friday ended after ours
        self.assertAlmostEqual(W.asia_open(m['HANGSENG'], MONDAY), -1., 6)
        self.assertTrue(math.isnan(W.since_close(markets(us_day=False)['SPX'], FRIDAY, MONDAY)))   # a holiday there: nothing new
        self.assertTrue(math.isnan(W.asia_open(markets(asia=None)['NIKKEI'], MONDAY)))
        self.assertTrue(math.isnan(W.since_close(None, FRIDAY, MONDAY)))

    def test_the_answer_of_the_source_becomes_clean_candles(self):
        t = [1_766_000_000+86400*k for k in range(3)]
        d = dict(timestamp=t, meta=dict(exchangeTimezoneName='Asia/Kolkata', regularMarketTime=t[-1]), indicators=dict(quote=[dict(open=[1, None, 3], high=[2, 2, 4], low=[1, 1, 2], close=[1.5, 1.5, 0])]))
        x = W.frame(d)
        self.assertEqual(len(x), 1)                                                            # a missing and a zero price are not candles
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = json.dumps(dict(chart=dict(result=[d]))).encode()
        self.assertEqual(len(W.fetch('NIFTY', opener=lambda *a, **k: answer)), 1)
        with self.assertRaises(OSError):
            W.fetch('NIFTY', opener=mock.Mock(side_effect=OSError('down')))
        got, bad = W.gather(('NIFTY', 'SPX'), get=lambda k, s: x if k == 'NIFTY' else (_ for _ in ()).throw(OSError('SPX: down')))
        self.assertEqual((list(got), list(bad)), (['NIFTY'], ['SPX']))

    def test_a_running_day_is_not_a_candle(self):
        m = markets()
        before = R.finished(m, at(FRIDAY, 15))
        self.assertEqual(before['NIFTY'].index[-1].date(), FRIDAY-timedelta(days=1))
        after = R.finished(m, at(FRIDAY, 15, 40))
        self.assertEqual((after['NIFTY'].index[-1].date(), after['SPX'].index[-1].date()), (FRIDAY, FRIDAY-timedelta(days=1)))
        self.assertEqual(R.finished(m, at(FRIDAY+timedelta(days=1), 3))['SPX'].index[-1].date(), FRIDAY)
        self.assertEqual(R.finished(m, at(MONDAY, 7, 40))['HANGSENG'].index[-1].date(), MONDAY)       # its opening price is used

    def test_own_candles_stand_over_the_public_ones(self):
        x, own = candles().iloc[:-1], candles(seed=9, n=3)
        own.index = own.index.tz_localize(IST)
        got = R.patch(x, own)
        self.assertEqual((got.index[-1].date(), len(got)), (FRIDAY, len(x)+1))
        self.assertEqual(got.close.iloc[-2], own.close.iloc[-2])
        self.assertIs(R.patch(x, None), x)


class ModelTest(unittest.TestCase):
    def test_the_file_holds_what_the_page_needs(self):
        m = M.load()
        for name in ('NIFTY', 'SENSEX'):
            i = m['index'][name]
            for when in ('EVENING', 'NIGHT', 'MORNING'):
                for target in M.TARGETS:
                    p = i[when][target]
                    self.assertEqual(len(p['w']), len(p['names'])+1)
                    self.assertTrue(set(p['names']) <= set(M.TEXT))
            self.assertFalse(set(M.ASIA) & set(i['NIGHT']['cc']['names']))                       # Asia is not open then
            self.assertEqual(set(i['gaps']), {f'{a} {b}' for a in ('up', 'down') for b in ('small', 'middle', 'large')})
            above = i['size']['above']
            self.assertTrue(all(a >= b for a, b in zip(above, above[1:])) and above[0] > .8)     # a further level is touched less often

    def test_the_fits_find_what_is_there(self):
        r = np.random.default_rng(0)
        a = r.normal(size=(4000, 2))
        y = (r.random(4000) < 1/(1+np.exp(-(.3+1.2*a[:, 0])))).astype(float)
        w = M.fit_way(a, y, 1)
        self.assertTrue(abs(w[0]-.3) < .15 and abs(w[1]-1.2) < .15 and abs(w[2]) < .12)
        self.assertLess(abs(M.fit_way(a, y, 1e6)[1]), .01)
        v, lo, hi = M.fit_open(a, .5*a[:, 1]+r.normal(0, .1, 4000), 1)
        self.assertTrue(abs(v[2]-.5) < .02 and -.16 < lo < -.1 < .1 < hi < .16)

    def test_features_use_nothing_of_the_day_to_come(self):
        m = markets()
        f = M.technical(m['NIFTY'], m['VIX'], m['BANKNIFTY'])
        cut = {k: x.iloc[:-5] for k, x in m.items()}
        g = M.technical(cut['NIFTY'], cut['VIX'], cut['BANKNIFTY'])
        pd.testing.assert_series_equal(f.iloc[-6], g.iloc[-1], check_names=False)
        t = M.rows('NIFTY', m)
        self.assertEqual(t.index[-1].date(), FRIDAY)
        self.assertEqual(set(M.calendar(MONDAY, FRIDAY).items()), {('monday', 1.), ('turn', 0.)})
        self.assertEqual(M.calendar(date(2026, 12, 30), date(2026, 12, 29))['turn'], 1.)

    def test_touch_chances_and_gaps(self):
        size = M.load()['index']['NIFTY']['size']
        self.assertGreater(M.touched(size, .002, .006), M.touched(size, .006, .006))
        self.assertEqual([M.gap_name(x, .01) for x in (.001, .003, .008, .02, -.003, -.02)], [None, 'up small', 'up middle', 'up large', 'down small', 'down large'])


class ForecastTest(unittest.TestCase):
    def go(self, name='NIFTY', **k):
        m = markets(**k)
        return R.forecast(name, m, MONDAY, us_over=True)[0]

    def test_the_evening_calls_no_direction(self):
        e = self.go(us_day=False, asia=None)
        self.assertEqual((e['reading'], e['call']['side'], e['call']['chance'], e['open'], e['days']['usual']), ('EVENING', None, None, None, True))
        self.assertIn('holiday', e['call']['text'])
        self.assertEqual(sum(e['days'][k] for k in ('up', 'side', 'down')), 100)
        self.assertIn('2:30', R.forecast('NIFTY', markets(us_day=False, asia=None), MONDAY)[0]['call']['text'])

    def test_the_night_and_the_morning_follow_the_world(self):
        for name in ('NIFTY', 'SENSEX'):
            good, bad = self.go(name, us=1.5, asia=1.5), self.go(name, us=-1.5, asia=-1.5)
            self.assertEqual((good['reading'], good['call']['side'], bad['call']['side']), ('MORNING', 1, -1))
            self.assertTrue(good['open']['low'] < good['open']['price'] < good['open']['high'])
            self.assertTrue(good['open']['price'] > good['close'] > bad['open']['price'])
            self.assertTrue(good['days']['up'] > good['days']['down'] and bad['days']['up'] < bad['days']['down'])
            self.assertTrue(good['gap']['name'].startswith('up') and bad['gap']['name'].startswith('down'))
            self.assertTrue(good['why'] and any(w['push'] > 0 for w in good['why']))
            night = self.go(name, us=1.5, asia=None)
            self.assertEqual((night['reading'], night['call']['chance'] > 50), ('NIGHT', True))
            self.assertTrue(good['range']['low'] < good['close'] < good['range']['high'])

    def test_without_india_vix_the_range_comes_from_the_candles(self):
        m = markets()
        m.pop('VIX')
        self.assertTrue(.002 < R.forecast('NIFTY', m, MONDAY)[0]['size'] < .03)


class LevelTest(unittest.TestCase):
    size = M.load()['index']['NIFTY']['size']

    def test_pivots(self):
        p = L.pivots(110., 90., 105.)
        self.assertEqual([round(p[k], 2) for k in ('P', 'BC', 'TC', 'R1', 'S1', 'R2', 'S2')], [101.67, 100., 103.33, 113.33, 93.33, 121.67, 81.67])

    def test_levels_that_fall_together_are_one_line(self):
        above, below = L.ladder(25_000., .006, self.size, [(25_100., 'R1', 'pivot'), (25_105., "last session's high", 'PDH'), (25_300., 'far pivot', 'pivot'), (24_900., 'S1', 'pivot'), (30_000., 'no use', 'PWH'), (float('nan'), 'x', 'pivot')])
        self.assertEqual([x['names'] for x in above], [["last session's high", 'R1'], ['far pivot']])
        self.assertEqual((above[0]['strength'], below[0]['names']), (3, ['S1']))
        self.assertGreater(above[0]['chance'], above[1]['chance'])
        self.assertEqual(L.key(above, .006)['strength'], 3)
        self.assertIsNone(L.key([], .006))

    def test_the_deciding_level_is_more_than_noise(self):
        rows = [dict(price=1, names=['a'], strength=5, distance_pct=.05, chance=80), dict(price=2, names=['b'], strength=2, distance_pct=.3, chance=60), dict(price=3, names=['c'], strength=3, distance_pct=.5, chance=40), dict(price=4, names=['d'], strength=9, distance_pct=2., chance=1)]
        self.assertEqual(L.key(rows, .006)['names'], ['c'])
        self.assertEqual(L.key(rows[:2], .006)['names'], ['b'])
        self.assertEqual(L.thin([dict(strength=k, n=k) for k in range(9)], 3), [dict(strength=k, n=k) for k in (6, 7, 8)])


def drawing(**k):
    return dict(dict(type='trendline', name='Rising trendline (3 touches)', status='INTACT', direction=-1, next_value=24_950.), **k)


class ReportTest(unittest.TestCase):
    def build(self, name='NIFTY', own=None, **k):
        m = markets(**dict(dict(us=1.5, asia=1.), **k))
        return R.build(SimpleNamespace(), name, MONDAY, at(MONDAY, 8, 30), m, m, own, full=False)

    def test_the_plan_is_whole_and_can_be_saved(self):
        for name in ('NIFTY', 'SENSEX'):
            p = self.build(name)
            json.dumps(D.clean(p), allow_nan=False)
            self.assertEqual((p['day_text'], [s['key'] for s in p['scenarios']]), ('Monday 21 December', ['up', 'side', 'down']))
            self.assertEqual(sum(s['share'] for s in p['scenarios']), 100)
            up, down = p['scenarios'][0], p['scenarios'][2]
            self.assertTrue(down['level'] < p['last']['close'] < up['level'])
            self.assertTrue(all(t['price'] > up['level'] for t in up['targets']) and all(t['price'] < down['level'] for t in down['targets']))
            self.assertEqual(sum(p['votes'].values()), len(p['looks']))
            self.assertIn('CONFIRMED', ' '.join(p['steps']))
            self.assertIn('no edge', json.dumps(p['tested']))

    def test_every_engine_speaks_and_a_missing_one_is_named(self):
        technical = dict(timeframes=[dict(tf=t, trend='Down', outlook='x', support=1., resistance=2.) for t in ('monthly', 'weekly', 'daily', '4h', '1h')], smc=dict(daily=dict(structure=dict(external='Down', internal='Down', events=[dict(kind='BOS', dir='down', level=25_100., when='2026-12-17')]), liquidity=dict(bsl=[25_300.], ssl=[24_700.]))),
                         zones={'Buy zone': dict(low=24_600., high=24_700., kind='Bullish order block')}, phase=dict(phase='Markdown', bullish=False), breakouts=dict(daily=dict(type='Bear trap', side=-1, failed=True, level=24_800., bars_ago=1)),
                         indicators=dict(daily=dict(rows=[dict(name='EMA 21', value=25_200., read='price below'), dict(name='EMA 50', value=25_300., read='price below'), dict(name='EMA 200', value=25_400., read='price below'), dict(name='RSI 14', value=38., read='weak'), dict(name='MACD 12/26/9', value=dict(hist=-5.), read='below')])),
                         divergences=[dict(kind='Regular bullish', indicator='RSI', timeframe='1h', bullish=True)])
        options = dict(expiry=str(MONDAY), spot=25_000., chain=dict(available=True, walls=dict(max_call_oi=[dict(strike=25_300.)], max_put_oi=[dict(strike=24_800.)]), pcr=dict(oi=1.1), bias=dict(score=.3), max_pain=25_050., atm_view=dict(available=True, move_straddle=200., days=1., iv=12.)),
                       futures=dict(available=True, day=dict(label='Short build-up', bias=-1., price_pct=-.5, oi_pct=3.), basis=40.))
        lines = dict(drawings=[drawing(), drawing(name='Falling trendline', status='BROKEN UP', direction=1, next_value=25_050.), drawing(next_value=40_000.), dict(type='channel', name='Rising channel', status='INSIDE', breakout_level=dict(up=25_200., down=24_700.)), dict(type='fibonacci', direction=1, levels=[dict(price=24_850., label='38.2%')])])
        p = self.build(own=dict(technical=technical, options=options, lines1d=lines))
        side = {v['key']: v['side'] for v in p['looks']}
        self.assertEqual({k: side[k] for k in ('trend', 'smc', 'phase', 'averages', 'momentum', 'divergence', 'breakout', 'options', 'futures', 'lines-daily')}, dict(trend=-1, smc=-1, phase=-1, averages=-1, momentum=-1, divergence=1, breakout=1, options=1, futures=-1, **{'lines-daily': 1}))
        text = next(v['text'] for v in p['looks'] if v['key'] == 'lines-daily')
        self.assertIn('Rising trendline at 24,950 (intact)', text)
        self.assertNotIn('40,000', text)                                                     # a line that far says nothing about tomorrow
        self.assertTrue(p['expiry_today'] and 'no option is bought' in ' '.join(p['steps']))
        names = ' '.join(n for x in p['above']+p['below'] for n in x['names'])
        for word in ('most calls written', 'most puts written', 'daily rising trendline'):
            self.assertIn(word, names)
        m = markets()
        bare = R.build(SimpleNamespace(), 'NIFTY', MONDAY, at(MONDAY, 8), m, m, {}, full=True)
        self.assertEqual(bare['missing'], ['the technical analysis', 'trendlines', 'the option chain'])

    def test_the_last_candle_in_words(self):
        c = lambda o, h, l, k: dict(open=o, high=h, low=l, close=k)
        old = c(100, 104, 96, 98)
        self.assertEqual([R.candle(x, old)['side'] for x in (c(97, 106, 96.5, 105), c(99, 101, 98, 100), c(100, 106, 95, 100.2), c(110, 111, 95, 96))], [1, 0, 0, -1])
        self.assertIn('inside day', R.candle(c(99, 101, 98, 100), old)['text'])


class DeskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.told, self.m = [], markets(us=1.5, asia=None)
        self.d = D.NextDay(SimpleNamespace(root=tmp.name), lambda: HOLIDAYS, tell=lambda *a: self.told.append(a), gather=lambda since: (self.m, {}))
        self.d.sessions = lambda symbol, now: self.m[{'INDIA VIX': 'VIX'}.get(symbol, symbol)].iloc[-3:]
        self.d.own = lambda name, now: {}

    def test_it_works_from_the_close_to_nine(self):
        c = lambda *a: D.clock(at(*a), HOLIDAYS)
        self.assertEqual([c(FRIDAY, 9), c(FRIDAY, 15, 39)], [(FRIDAY, False)]*2)                       # the plan of the day stands while it trades
        self.assertEqual([c(FRIDAY, 15, 40), c(FRIDAY, 23), c(FRIDAY+timedelta(days=1), 12), c(MONDAY, 8, 59)], [(MONDAY, True)]*4)      # evening, night, Saturday, Monday morning
        self.assertEqual(c(MONDAY, 9), (MONDAY, False))
        self.assertEqual([c(date(2026, 12, 24), 16)[0], c(date(2026, 12, 25), 11)[0]], [date(2026, 12, 28)]*2)     # Christmas on a Friday

    def test_a_round_makes_both_plans_and_tells_once(self):
        saturday = at(FRIDAY+timedelta(days=1), 11)
        self.assertTrue(self.d.due(saturday))
        self.assertTrue(self.d.tick(saturday))
        s = self.d.snapshot(saturday)
        self.assertEqual((s['status'], sorted(s['plans']), s['plans']['NIFTY']['reading'], s['day'], s['working']), ('OK', ['NIFTY', 'SENSEX'], 'NIGHT', str(MONDAY), True))
        self.assertEqual([a[0] for a in self.told], [f'nextday:{n}:{MONDAY}:NIGHT' for n in D.NAMES])
        self.assertFalse(self.d.due(saturday+timedelta(minutes=10)))
        self.assertTrue(self.d.due(saturday+timedelta(minutes=31)))
        self.d.tick(saturday+timedelta(minutes=31))
        self.assertEqual(len(self.told), 2)                                                    # the same reading is told once
        self.m = markets(us=1.5, asia=1.)
        self.d._world = (-1e9, None, None)
        self.assertTrue(self.d.tick(at(MONDAY, 7, 30)))
        self.assertEqual((self.d.plan('NIFTY', MONDAY)['reading'], len(self.told), self.told[-1][3]), ('MORNING', 4, 'Premarket analysis'))
        self.assertFalse(self.d.due(at(MONDAY, 9, 1)))
        self.assertFalse(self.d.snapshot(at(MONDAY, 11))['working'])

    def test_it_looks_again_when_more_of_the_night_is_known(self):
        self.d.tick(at(MONDAY, 7, 15))
        self.assertFalse(self.d.due(at(MONDAY, 7, 19)))
        self.assertTrue(self.d.due(at(MONDAY, 7, 20)))                                          # Hong Kong has opened

    def test_old_candles_make_no_plan_and_the_reason_is_said(self):
        self.m = {k: x.iloc[:-1] for k, x in self.m.items()}
        now = at(FRIDAY, 16)
        self.assertFalse(self.d.tick(now))
        self.assertIn('is not there yet', self.d.state)
        self.assertEqual(self.d.snapshot(now)['status'], 'WAITING')
        self.assertFalse(self.d.due(now))                                                      # asked again after some minutes, not at once

    def test_the_record_compares_the_last_plan_with_the_day(self):
        self.d.tick(at(FRIDAY, 16))
        p = self.d.plan('NIFTY', MONDAY)
        close = p['last']['close']
        row = pd.DataFrame(dict(open=close*1.002, high=close*1.004, low=close*.999, close=close*1.003), index=[pd.Timestamp(MONDAY)])
        self.d.sessions = lambda symbol, now: pd.concat([self.m[symbol], row*(1 if symbol == 'NIFTY' else 82/25)])
        self.assertEqual(self.d.settle(at(MONDAY, 12)), 0)
        self.assertEqual(self.d.settle(at(MONDAY, 15, 41)), 2)
        r = self.d.record('NIFTY')
        self.assertEqual((r['days'], r['held'], r['rows'][0]['did']['change_pct']), (1, 1, .3))
        self.assertEqual(r['called'], 0 if p['call']['side'] in (None, 0) else 1)
        self.assertEqual(self.d.settle(at(MONDAY, 16)), 0)

    def test_numbers_that_json_cannot_hold(self):
        self.assertEqual(D.clean(dict(a=np.float64('nan'), b=np.int64(3), c=[float('inf'), (1,)], d=MONDAY, e=np.bool_(True))), dict(a=None, b=3, c=[None, [1]], d='2026-12-21', e=True))


if __name__ == '__main__':
    unittest.main()
