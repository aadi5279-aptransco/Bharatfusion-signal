"""The six engines of the Expiry tool (insights/expiry/intel.py, breadth.py, risk.py, history.py) on made-up figures. No real prices, no Dhan calls."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import breadth as BR, chain as CH, history as HI, intel as IN, risk as RK, timing as TM
from insights.expiry.store import Store
from insights.tests import test_expiry as X

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=IST)                       # a Thursday, in the index's signal time
SPOT = 25500.
YEARS = 5/365


def candles(volume=True, s=1):
    """Forty five-minute candles drifting with side s, the last but one on three times the volume."""
    idx = pd.date_range('2026-12-16 15:10', periods=4, freq='5min', tz=IST).append(pd.date_range('2026-12-17 09:15', periods=9, freq='5min', tz=IST))
    idx = pd.date_range(end='2026-12-17 09:55', periods=40, freq='5min', tz=IST)
    c = SPOT+s*np.linspace(-60, 0, 40)
    v = np.full(40, 1000.)
    v[-2] = 3000.
    f = pd.DataFrame(dict(open=c-s*2, high=c+4, low=c-4, close=c, volume=v if volume else 0.), index=idx)
    return f.assign(atr=20., ema9=c-s*2, ema21=c-s*8, ema50=c-s*20)


def good(s=1):
    """Everything the guide asks for on side s: a sweep, a CHoCH after it, a retest, the trend, VWAP."""
    up, word = s > 0, 'bullish' if s > 0 else 'bearish'
    f = candles(s=s)
    sm = dict(trend=s, internal=s, sweeps=[dict(side=word, took='sell-side' if up else 'buy-side', level=SPOT-s*60, extreme=SPOT-s*70, bars_ago=8, state='CONFIRMED')],
              events=[dict(kind='CHoCH', dir='up' if up else 'down', level=SPOT-s*30, bars_ago=5, scope='internal')],
              fvgs=[dict(type='FVG', side=word, low=SPOT-40, high=SPOT-20, state='Rejected (price tapped it and closed back out)', bars_ago=6, ce=SPOT)] if up else
              [dict(type='FVG', side=word, low=SPOT+20, high=SPOT+40, state='Rejected (price tapped it and closed back out)', bars_ago=6, ce=SPOT)], blocks=[], range=dict(zone='Discount' if up else 'Premium'))
    r = dict(label='Bullish trend' if up else 'Bearish trend', score=50*s, adx=28., rsi14=60.)
    levels = dict(PDH=SPOT+150, PDL=SPOT-150)
    liq = [dict(name='PDH', level=SPOT+150, side='BSL', distance_pct=.6), dict(name='PDL', level=SPOT-150, side='SSL', distance_pct=-.6), dict(name='PWH', level=SPOT+260, side='BSL', distance_pct=1.),
           dict(name='PWL', level=SPOT-260, side='SSL', distance_pct=-1.)]
    return dict(available=True, price=SPOT, regimes={'5m': r, '15m': dict(r)}, htf=55*s, htf_word='Bullish' if up else 'Bearish', exec=45*s, exec_word='Bullish' if up else 'Bearish', smc5=sm,
                smc15=dict(sm, events=[dict(sm['events'][0], bars_ago=2)], sweeps=[]), levels=levels, liquidity=liq, breakouts=[], vwap=dict(vwap=SPOT-s*25, above=up), frames=dict(A={'5m': dict(f=f)}))


def chain(s=1):
    from insights.technical.options import chain_rows
    raw = X.make_chain(SPOT, YEARS)
    if s < 0:                                                         # the mirror: calls written above, puts cut below
        raw = X.make_chain(SPOT, YEARS)
        for k, r in raw['oc'].items():
            r['ce'].update(previous_close_price=round(r['ce']['last_price']*1.15, 2), oi=r['ce']['previous_oi']*1.3)
            r['pe'].update(previous_close_price=round(r['pe']['last_price']*.85, 2), oi=r['pe']['previous_oi']*.9)
    tab = CH.table(chain_rows(raw), SPOT, YEARS)
    walls = CH.walls(tab['rows'], SPOT, tab['step'])
    return dict(table=tab, walls=walls, pcr=dict(CH.pcr(tab['rows'], tab['atm'], tab['step'])), bias=CH.bias(tab['rows'], tab['atm'], tab['step']), atm=CH.atm_view(tab, SPOT, YEARS), gamma={},
                iv_rank=dict(percentile=40.), migration=dict(support_shift=50.*s, resistance_shift=None, text='the walls moved'), pinning=None)


def earlier(tab, s=1, kept=1.):
    """A snapshot half an hour old: the underlying 40 points back, the options priced with their deltas (kept: part of it)."""
    rows = []
    for r in tab['rows']:
        d = lambda l: round(l['ltp']-kept*(l['delta'] or 0)*40*s, 2) if l['ltp'] and l['ltp'] > 60 else l['ltp']
        rows.append([r['strike'], r['ce']['oi'], r['pe']['oi'], d(r['ce']), d(r['pe']), 1., 1., 12., 12.])
    return dict(ts=int(NOW.timestamp())-1800, spot=SPOT-40*s, rows=rows, straddle=300., pcr=1.)


def read(s=1, P=None, ch=None, fut=None, **more):
    ch = ch or chain(s)
    b = dict(label='Long build-up' if s > 0 else 'Short build-up', bias=1.*s)
    built = dict(hour=dict(side='BULLISH' if s > 0 else 'BEARISH', ce_added=-2e5*s, pe_added=5e5*s))
    ctx = dict(name='NIFTY', kind='index', now=NOW, live=True, spot=SPOT, opt_spot=SPOT, years=YEARS, lot=75, exchange='NSE', expiry='2026-12-22', expiries=['2026-12-22', '2026-12-29'], expiry_day=False,
               data=dict(chain_fresh=True, candles_fresh=True), past=[earlier(ch['table'], s)], vol=candles(s=s), breadth=dict(up_pct=80. if s > 0 else 20., text='40 of 50 shares are up', sectors=[]),
               vix=dict(change=-1., text='India VIX 12'), close=930)
    ctx.update(more)
    return IN.read(P or good(s), ch, fut or dict(available=True, day=b, recent=b), [], {}, [], built, ctx)


class Decision(unittest.TestCase):
    def test_the_guides_weights_and_bands(self):
        self.assertEqual(sum(IN.WEIGHTS.values()), 100)
        self.assertEqual((IN.WEIGHTS['positioning'], IN.WEIGHTS['smc'], IN.WEIGHTS['price'], IN.WEIGHTS['greeks'], IN.WEIGHTS['regime'], IN.WEIGHTS['trap']), (20, 20, 20, 15, 10, 15))
        self.assertEqual(sum(IN.QUALITY.values()), 100)
        self.assertEqual([IN.band(x) for x in (80, 79, 70, 69, 60, 59)], ['Strong candidate', 'Candidate, half size', 'Candidate, half size', 'Watch only', 'Watch only', 'No trade'])

    def test_a_complete_setup_is_a_candidate_on_either_side(self):
        for s, opt in ((1, 'CE'), (-1, 'PE')):
            x = read(s)
            self.assertEqual((x['decision'], x['side'], x['gates']), (opt, opt, []), (x['scores'], x['core']))
            self.assertGreaterEqual(x['scores'][opt], 80)
            self.assertLess(x['scores']['PE' if s > 0 else 'CE'], 40)
            self.assertEqual([c['state'] for c in x['core']], ['YES']*6)
            lv = x['levels']
            self.assertTrue(lv['sl2'] < lv['sl1'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
            self.assertEqual(x['regime']['name'], 'Trending up' if s > 0 else 'Trending down')
            self.assertTrue(x['contract']['sid'].startswith('C' if s > 0 else 'P'))

    def test_every_gate_beats_the_score(self):
        weak = chain()
        cases = {'market is closed': dict(live=False), 'missing data': dict(data=dict(chain_fresh=True, candles_fresh=False)), 'Expiry day': dict(expiry_day=True), 'Event at': dict(event='Event at 10:30: made up'),
                 'Loss limit': dict(risk_gates=['Loss limit of the day reached']), 'Before 09:45': dict(now=NOW.replace(hour=9, minute=40)), 'After 15:00': dict(now=NOW.replace(hour=15, minute=5)),
                 'Quiet time': dict(now=NOW.replace(hour=12)), 'does not follow': dict(past=[earlier(weak['table'], kept=.1)])}
        for text, more in cases.items():
            x = read(**more)
            self.assertEqual(x['decision'], 'NO TRADE', text)
            self.assertTrue(any(text in g for g in x['gates']), (text, x['gates']))
        P = good()
        P['smc5']['events'].append(dict(kind='CHoCH', dir='down', level=SPOT-5, bars_ago=1, scope='internal'))
        self.assertEqual(read(P=P)['decision'], 'NO TRADE')
        inflated = dict(chain(), iv_rank=dict(percentile=97.))
        self.assertTrue(any('inflated' in g for g in read(ch=inflated)['gates']))

    def test_without_a_trigger_or_a_regime_there_is_no_trade(self):
        P = good()
        P['smc5'].update(fvgs=[], sweeps=[])
        x = read(P=P)
        self.assertEqual((x['decision'], x['levels']), ('NO TRADE', None))
        self.assertEqual(x['core'][5]['state'], 'NO DATA')
        P = good()
        P.update(htf=0, vwap=dict(vwap=SPOT+5, above=False))
        P['smc15']['trend'] = 0
        x = read(P=P, breadth=dict(up_pct=50., text='25 of 50'), fut=dict(available=False))
        self.assertEqual((x['regime']['name'], x['decision']), ('Unclear', 'NO TRADE'))

    def test_what_is_missing_is_named_and_counts_for_nobody(self):
        x = read(fut=dict(available=False), breadth=None, vix=None, past=[], vol=None)
        self.assertIn('futures open interest', x['missing'])
        self.assertIn('breadth of the index members', x['missing'])
        self.assertEqual([c['state'] for c in x['core']][3:5], ['NO DATA', 'NO DATA'])
        self.assertEqual(x['decision'], 'NO TRADE')                              # two blind steps are too many
        self.assertTrue(any('Too much is not known: volume behind it' in g for g in x['gates']), x['gates'])
        full = next(e for e in x['engines'] if e['key'] == 'positioning')['CE']
        self.assertGreater(full['points'], 12)
        self.assertFalse(IN.read(dict(available=False, reason='no candles'), {}, {}, [], {}, [], {}, {})['available'])

    def test_neutral_is_neither_for_nor_against(self):
        P = good()
        P.update(htf=5, htf_word='Neutral', exec=3, exec_word='Neutral')
        x = read(P=P)
        both = ' '.join(x['pro']+x['con']+[t for e in x['engines'] for s in ('CE', 'PE') for t in e[s]['pro']+e[s]['con']])
        self.assertNotIn('neutral', both.lower())
        self.assertNotIn('India VIX', ' '.join(x['pro']))
        y = read(-1, P=good(1), ch=chain(1), fut=dict(available=True, day=dict(label='Long build-up', bias=1.), recent=dict(label='Long build-up', bias=1.)))
        pe = {e['key']: e['PE']['con'] for e in y['engines']}
        self.assertTrue(any('long build-up' in t for t in pe['positioning']))
        self.assertTrue(any('15m and 60m bullish' in t for t in pe['price']))

    def test_traps_take_points_and_say_what_ends_them(self):
        P = good()
        P['breakouts'] = [dict(name='PDH', level=SPOT+10, direction='up', verdict=-1, bars_ago=3)]
        a, b = read(), read(P=P)
        t = next(t for t in b['traps'] if t['name'] == 'Bull trap')
        self.assertTrue(t['seen'] and t['open'] and t['ends'])
        pts = lambda x: next(e for e in x['engines'] if e['key'] == 'trap')['CE']['points']
        self.assertEqual(pts(a)-pts(b), 6)


class LastWord(unittest.TestCase):
    def test_the_record_is_the_one_of_the_study(self):
        from insights.expiry import intel_study
        self.assertEqual((IN.CORE_NEED, len(IN.RESULT['rows'])), (4, 6))
        for r in IN.RESULT['rows']:
            self.assertIn(f"{r['avg']:+.2f}% ({r['trades']}" if 'after' in r['name'] else f"({r['avg']:+.2f}%, {r['trades']}", intel_study.__doc__)
        for kind, name in (('index', 'NIFTY'), ('index', 'SENSEX'), ('share', 'X')):
            self.assertTrue(IN.settle(dict(read(), kind=kind, name=name), None)['tested'])

    def test_an_index_needs_the_plan_and_a_share_has_none(self):
        x = read()
        plan = dict(available=True, confirmed=True, side='CE', status='CONFIRMED', agree=4, of=4)
        self.assertEqual(IN.settle(x, plan)['decision'], 'CE')
        for bad in (None, dict(plan, confirmed=False, agree=2), dict(plan, side='PE')):
            y = IN.settle(x, bad)
            self.assertEqual((y['decision'], y['candidate'], len(y['gates'])), ('NO TRADE', 'CE', 1))
            self.assertEqual(IN.settle(y, plan)['gates'], [])                        # the plan's line goes when it confirms
        self.assertEqual(IN.settle(dict(x, kind='share'), None)['decision'], 'CE')
        self.assertEqual(IN.settle(read(live=False), plan)['decision'], 'NO TRADE')


class Pieces(unittest.TestCase):
    def test_the_strike_by_quality(self):
        tab = chain()['table']
        got = IN.contracts(tab, 1, 'index', 75)
        self.assertEqual(len(got), 5)
        self.assertEqual(got, sorted(got, key=lambda x: -x['quality']))
        atm = next(r for r in tab['rows'] if r['strike'] == tab['atm'])['ce']
        atm.update(spread_pct=4., vol=0)
        again = IN.contracts(tab, 1, 'index', 75)
        self.assertNotEqual(again[0]['strike'], tab['atm'])
        self.assertEqual(again[-1]['strike'], tab['atm'])
        self.assertEqual(len(again[-1]['refused']), 2)
        self.assertEqual({x['where'] for x in again}, {'at the money', '1 out of the money', '2 out of the money', '1 in the money', '2 in the money'})

    def test_the_options_answer(self):
        tab, ts = chain()['table'], NOW.timestamp()
        row = next(r for r in tab['rows'] if r['strike'] == tab['atm'])
        full = IN.response([earlier(tab)], tab['atm'], 1, SPOT, row['ce'], ts)
        half = IN.response([earlier(tab, kept=.3)], tab['atm'], 1, SPOT, row['ce'], ts)
        self.assertGreater(full['ratio'], .9)
        self.assertLess(half['ratio'], .35)
        self.assertEqual(full['minutes'], 30)
        self.assertIsNone(IN.response([], tab['atm'], 1, SPOT, row['ce'], ts))
        self.assertIsNone(IN.response([dict(earlier(tab), ts=ts-100)], tab['atm'], 1, SPOT, row['ce'], ts))     # too fresh to judge

    def test_open_interest_that_was_built_and_cut_again(self):
        tab = chain()['table']
        rows = [r for r in tab['rows'] if r['strike'] == tab['atm']]
        rows[0]['ce']['oi'] = 1.05e6
        past = [dict(ts=1000+600*i, spot=SPOT, rows=[[tab['atm'], oi, 1e6, 1, 1, 1, 1, 1, 1]]) for i, oi in enumerate((1e6, 1.5e6, 2e6, 1.2e6))]
        got = IN.oi_trap(past, rows, tab['atm'], 50.)
        self.assertEqual([a for a, _ in got], [-1])                                # call writers leaving speaks against a put
        self.assertIn('was cut again', got[0][1])
        rows[0]['ce']['oi'] = 1.9e6
        self.assertEqual(IN.oi_trap(past, rows, tab['atm'], 50.), [])

    def test_slippage_time_left_and_the_expiry(self):
        self.assertEqual(IN.slippage(dict(mid=100., spread=1., bid_qty=750, ask_qty=900), 75), dict(per_unit=1., rupees=75, pct=1.))
        self.assertEqual(IN.slippage(dict(mid=100., spread=1., bid_qty=25, ask_qty=900), 75)['per_unit'], 3.)
        self.assertIsNone(IN.slippage(dict(mid=100.), 75))
        crude = dict(mid=295., spread=3., bid_qty=13, ask_qty=1)                     # MCX: lots, not barrels
        self.assertEqual((IN.book(crude, 'commodity', 100), IN.slippage(crude, 100, 'commodity')['per_unit']), (100, 3.))
        self.assertAlmostEqual(IN.session_move(25000, 16., 375), 25000*.16/252**.5, places=6)
        self.assertEqual(IN.expiry_type('2026-12-22', ['2026-12-22', '2026-12-29']), 'weekly')
        self.assertEqual(IN.expiry_type('2026-12-29', ['2026-12-22', '2026-12-29', '2027-01-05']), 'monthly')
        names = [IN.phase(m)['name'] for m in (500, 556, 575, 600, 700, 800, 850, 880, 910, 1000)]
        self.assertEqual(len(set(names)), 10)
        self.assertEqual(names[-1], 'Market closed')


class Levels(unittest.TestCase):
    def test_the_levels_of_the_guide(self):
        f = candles()
        d = pd.DataFrame(dict(open=1., high=[25600., 25700.], low=[25300., 25200.], close=1.), index=pd.DatetimeIndex(['2026-12-15', '2026-12-16'], tz=IST))
        w = pd.DataFrame(dict(close=[25450.]), index=pd.DatetimeIndex(['2026-12-07'], tz=IST))
        got = {x['name']: x['level'] for x in IN.key_levels(dict(good(), price=SPOT), {'5m': f, 'daily': d, 'weekly': w}, NOW, '2026-12-15')}
        self.assertEqual((got['High of the last expiry day, 2026-12-15'], got["Last week's close"], got["Yesterday's high"], got['VWAP']), (25600., 25450., SPOT+150, SPOT-25))
        self.assertIn("Today's open", got)
        self.assertFalse(any('expiry' in k for k in {x['name'] for x in IN.key_levels(dict(good(), price=SPOT), {'daily': d}, NOW)}))


class Limits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.trades = []
        self.r = RK.Risk(self.tmp.name, lambda: self.trades, lambda: NOW)

    def trade(self, net, at='09:50'):
        self.trades.append(dict(status='closed', opened='2026-12-17T09:46:00+05:30', closed=f'2026-12-17T{at}:00+05:30', pnl_net=net))

    def test_the_lots_are_rounded_down_and_need_a_capital(self):
        self.assertIsNone(self.r.lots(100., 85., 75, 60.))
        self.r.save(dict(capital=1_000_000))
        x = self.r.lots(100., 85., 75, 60.)                                         # one lot loses 15 x 75 + 60 = 1,185; 5,000 is allowed
        self.assertEqual((x['lots'], x['units'], x['risk'], x['needs']), (4, 300, 4740, 30000))
        self.assertEqual(self.r.lots(100., 85., 75, 60., half=True)['lots'], 2)
        self.r.save(dict(capital=100_000))
        x = self.r.lots(100., 85., 75, 60.)
        self.assertEqual(x['lots'], 0)
        self.assertIn('more than', x['text'])

    def test_day_limit_trade_limit_and_pause(self):
        self.r.save(dict(capital=100_000, max_trades=5))
        self.trade(-600)
        self.assertEqual(self.r.state()['gates'], [])
        self.trade(-500, '09:55')
        g = self.r.state()['gates']
        self.assertEqual(len(g), 2)
        self.assertIn('Loss limit', g[0])
        self.assertIn('pause until 10:55', g[1])
        self.assertEqual(len(self.r.state(NOW+timedelta(hours=1))['gates']), 1)      # the pause is over, the loss of the day is not
        self.assertEqual(self.r.state(NOW+timedelta(days=1))['gates'], [])
        self.trade(2000, '09:58')
        self.assertEqual(self.r.state()['gates'], [])
        for _ in range(2):
            self.trade(10)
        self.assertIn('your limit is 5', self.r.state()['gates'][0])

    def test_only_sensible_limits_are_kept(self):
        for bad in (dict(capital='much'), dict(capital=5), dict(trade_pct=50), dict(trade_pct=2., day_pct=1.), dict(orders=1), dict(day_pct=float('nan')), []):
            with self.assertRaises(ValueError):
                self.r.save(bad)
        self.r.save(dict(capital='250000', trade_pct='0.4'))
        self.assertEqual((self.r.settings()['capital'], self.r.settings()['trade_pct'], self.r.state()['per_trade']), (250000., .4, 1000))
        self.r.save(dict(capital=''))
        self.assertIsNone(self.r.settings()['capital'])


class Members(unittest.TestCase):
    def csv(self, n, name='ALPHA'):
        return 'Company Name,Industry,Symbol,Series,ISIN Code\n'+''.join(f'{name} {i} Ltd.,{"Banks" if i % 2 else "Oil"},{name}{i},EQ,INE{i:03d}A01{i:03d}\n' for i in range(n))

    def test_breadth_and_sectors(self):
        asked = []

        def fetch(name):
            asked.append(name)
            if name == 'FINNIFTY':
                raise OSError('made up')
            return self.csv(dict(NIFTY=50, BANKNIFTY=14, NIFTY100=100).get(name, 25))
        q = dict(checked=NOW.isoformat(), day='2026-12-17', rows=[dict(symbol=f'ALPHA{i}', change=1. if i < 30 else -1.) for i in range(48)])
        with tempfile.TemporaryDirectory() as root:
            b = BR.Breadth(root, lambda: q, lambda: NOW, fetch)
            x = b.read('NIFTY')
            self.assertEqual((x['up'], x['of'], x['up_pct'], len(x['sectors'])), (30, 48, 62.5, 2))
            self.assertIn('stands in', b.read('SENSEX')['text'])
            self.assertIsNone(b.read('FINNIFTY'))
            self.assertIsNone(b.read('CRUDEOIL', 'commodity'))
            self.assertEqual(b.read('ALPHA3', 'share')['own_sector']['name'], 'Banks')
            self.assertEqual(len(asked), len(BR.FILES))                              # a list that failed is asked for again only after six hours
            q['rows'] = q['rows'][:20]
            self.assertIsNone(b.read('NIFTY'))                                       # too few quotes to speak for the index
            q.update(checked=(NOW-timedelta(minutes=20)).isoformat())
            self.assertIsNone(b.read('MIDCPNIFTY'))
            again = BR.Breadth(root, lambda: q, lambda: NOW, fetch)
            again.lists()
            self.assertEqual(asked[len(BR.FILES):], ['FINNIFTY'])                                # the others were saved


class Past(unittest.TestCase):
    def snaps(self):
        t0, out = int(datetime(2026, 12, 17, 9, 25, tzinfo=IST).timestamp()), []
        for i in range(20):
            wall = 25400. if i < 8 else 25450.
            rows = [[k, 9e5 if k == 25600 else 1e5, 9e5 if k == wall else 1e5+(4e4*i if k == 25500 else 0), 50., 60., 1., 1., 12., 12.] for k in np.arange(25300., 25750., 50.)]
            out.append(dict(ts=t0+300*i, spot=25500.+i, rows=rows, straddle=200.-4*i, iv=12., pcr=1.+.02*i))
        return out

    def test_the_timeline_tells_walls_ratio_straddle_and_candidates(self):
        s = self.snaps()
        r = lambda i, d, reg, traps=(): dict(ts=s[i]['ts'], spot=s[i]['spot'], ce=80, pe=20, steps_ce=5, steps_pe=0, decision=d, regime=reg, gates=['made up'], traps=list(traps))
        reads = [r(0, 'NO TRADE', 'Unclear'), r(5, 'CE', 'Trending up'), r(6, 'NO TRADE', 'Trending up', ['Bull trap: seen'])]
        got = HI.timeline(s, reads)
        kinds = {x['kind'] for x in got}
        self.assertEqual(kinds, {'Start', 'Walls', 'Put-call ratio', 'Straddle', 'Positions', 'Regime', 'Candidate', 'Trap'})
        self.assertEqual(got[-1]['kind'], 'Start')                                   # the newest first
        wall = next(x for x in got if x['kind'] == 'Walls')
        self.assertEqual((wall['side'], wall['at']), (1, '10:10'))                   # after the second snapshot with the new wall
        again = HI.replay(s, reads)
        self.assertEqual((again[0]['at'], again[0]['hour'], again[1]['decision'], again[0]['resistance']), ('09:25', .05, 'CE', 25600.))

    def test_readings_are_kept_and_found_again(self):
        with tempfile.TemporaryDirectory() as root:
            st, s = Store(root), self.snaps()
            for x in s:
                st.save('NIFTY', '2026-12-22', x['ts'], '2026-12-17', x['spot'], 25500., x['straddle'], 12., x['pcr'], None, None, x['rows'])
                st.save_read('NIFTY', '2026-12-22', x['ts'], '2026-12-17', x['spot'], dict(ce=1, pe=2, decision='NO TRADE'))
            self.assertFalse(st.save_read('NIFTY', '2026-12-22', s[-1]['ts']+30, '2026-12-17', 1., {}))
            self.assertEqual((len(st.day_of('NIFTY', '2026-12-22', '2026-12-17')), st.read_days('NIFTY')), (20, [('2026-12-17', '2026-12-22', 20)]))
            self.assertEqual(st.reads('NIFTY', '2026-12-22', '2026-12-17')[0]['pe'], 2)
            self.assertEqual(st.first('NIFTY', '2026-12-22', '2026-12-17', s[3]['ts'])['ts'], s[3]['ts'])          # from the open only
            self.assertIsNone(st.first('NIFTY', '2026-12-22', '2026-12-17', s[-1]['ts']+1))
            self.assertEqual((st.last_expiry('NIFTY', '2026-12-25'), st.last_expiry('NIFTY', '2026-12-22')), ('2026-12-22', None))


class InTheEngine(unittest.TestCase):
    def engine(self, root, now=X.NOW):
        svc = X.service(root)
        e = X.ExpiryEngine(svc, clock=lambda: now)
        svc.expiry = e
        e.breadth.fetch = lambda name: 1/0
        return e, svc

    def test_nifty_end_to_end(self):
        with tempfile.TemporaryDirectory() as root:
            e, svc = self.engine(root)
            r = e.analyse('NIFTY')
            x = r['intel']
            self.assertTrue(x['available'], x)
            self.assertEqual(x['decision'], 'NO TRADE')                              # 11:02 is a quiet time
            self.assertTrue(any(g.startswith('Quiet time') for g in x['gates']))
            self.assertIn('breadth of the index members', x['missing'])
            self.assertEqual(x['contract']['lot'], r['lot'])
            self.assertEqual((x['expiry_type'], x['settlement']), ('weekly', 'cash'))
            json.dumps(r)
            self.assertEqual(len(e.store.reads('NIFTY', r['expiry'], '2026-12-17')), 1)
            top = e.candidates()
            self.assertEqual((top['rows'][0]['name'], top['trades'], e.candidates(stocks=True)['rows']), ('NIFTY', 0, []))
            h = e.history('NIFTY')
            self.assertEqual((h['day'], len(h['replay']), h['timeline'][-1]['kind']), ('2026-12-17', 1, 'Start'))
            self.assertEqual(e.short(r)['side'], x['side'])
            p = e.performance()
            self.assertEqual(p['six']['issued'], 0)

    def test_a_candidate_goes_into_its_own_record_and_a_failure_stops_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            e, svc = self.engine(root)
            with mock.patch.object(IN, 'read', return_value=dict(read(), name='NIFTY')):
                r = e.analyse('NIFTY')
            self.assertEqual((r['intel']['candidate'], r['intel']['decision']), ('CE', 'NO TRADE'))         # the plan of the four tools is not worked out yet
            self.assertTrue(r['intel']['gates'][0].startswith(IN.PLAN))
            sig = e.store.open_signals()[0][3]
            self.assertEqual((e.performance()['six']['issued'], sig['rule'], sig['confirmed']), (1, 'six', False))
            plan = dict(available=True, confirmed=True, side='CE', status='CONFIRMED', agree=4, of=4, tools=[dict(name=n, state='YES', side='CE', text='') for n in 'abcd'])
            e.nearest['NIFTY'] = r
            with mock.patch('insights.expiry.engine.AG.view', return_value=plan), mock.patch('insights.expiry.engine.AG.others_agree', return_value=False), mock.patch.object(e.desk, 'give'):
                e.agree('NIFTY', X.NOW)
            self.assertEqual((r['intel']['decision'], r['intel']['gates'], r['intel']['plan']['agree']), ('CE', [], 4))
            e.cache.clear()
            with mock.patch.object(IN, 'read', side_effect=ZeroDivisionError()), self.assertLogs('insights.expiry.engine', 'ERROR'):
                r = e.analyse('NIFTY', refresh=True, now=X.NOW+timedelta(minutes=5))
            self.assertFalse(r['intel']['available'])
            self.assertTrue(r['card']['score'] is not None)

    def test_an_event_close_by_is_a_gate(self):
        with tempfile.TemporaryDirectory() as root:
            e, svc = self.engine(root)
            at = X.NOW.timestamp()
            row = lambda left, **k: dict(dict(title='Repo rate (made up)', at=at+left, source='BLS calendar', tag='Rates / inflation'), **k)
            for left, said in ((1800, True), (-600, True), (4000, False), (-1200, False)):
                e._events = (-1e9, [])
                svc.event_center = SimpleNamespace(snapshot=lambda: dict(events=[row(left)]), publish=lambda *a, **k: None)
                self.assertEqual(bool(e._event_soon(X.NOW)), said, left)

    def test_the_paper_trade_needs_a_candidate(self):
        from insights.technical.tab import TechnicalTab
        x = dict(read(), candidate=None, gates=['made up reason'])
        r = dict(intel=x, kind='index', exchange='NSE', expiry='2026-12-22', built=NOW.isoformat(), name='NIFTY', underlying_id='13', underlying_segment='IDX_I', card={})
        opened = []
        tab = SimpleNamespace(service=SimpleNamespace(expiry=SimpleNamespace(analyse=lambda *a, **k: r)), _square_off=TechnicalTab._square_off, paper=SimpleNamespace(open=lambda rep, style, now: opened.append(rep) or rep))
        with self.assertRaisesRegex(ValueError, 'made up reason'):
            TechnicalTab.expiry_paper(tab, 'NIFTY', six=True)
        r['intel'] = copy.deepcopy(read())
        r['intel']['contract']['symbol'] = 'NIFTY 22 DEC 25500 CE'
        TechnicalTab.expiry_paper(tab, 'NIFTY', six=True)
        card = opened[0]['options'][0]
        self.assertEqual((card['side'], card['lot'], card['security_id']), ('CE', 75, r['intel']['contract']['sid']))

    def test_the_addresses(self):
        from insights.api import create_app
        with tempfile.TemporaryDirectory() as root:
            e, svc = self.engine(root)
            app = create_app()
            app.extensions['insights_service'].expiry.risk = e.risk
            c = app.test_client()
            self.assertEqual(c.get('/api/v1/expiry/risk').get_json()['trade_pct'], .5)
            self.assertEqual(c.post('/api/v1/expiry/risk', json=dict(capital=5)).status_code, 400)
            self.assertEqual(c.post('/api/v1/expiry/risk', json=dict(capital=200000)).get_json()['per_day'], 2000)
            self.assertEqual(c.post('/api/v1/expiry/risk', json=dict(capital=200000), headers={'Origin': 'https://elsewhere.test'}).status_code, 403)
            self.assertEqual(c.get('/api/v1/expiry/candidates?kind=stocks').status_code, 200)
            self.assertEqual(c.get('/api/v1/expiry/history?name=NIFTY&day=../x').status_code, 400)
            self.assertEqual(c.get('/api/v1/expiry/history?name=NIFTY').status_code, 200)


class Screen(unittest.TestCase):
    def test_the_tool_and_the_stocks_tab_are_connected(self):
        src = Path(IN.__file__).parents[2]/'web'/'src'
        intel, tool, movers, compact, main = ((src/n).read_text('utf-8') for n in ('expiry_intel.jsx', 'expiry.jsx', 'fno_movers.jsx', 'compact.jsx', 'main.js'))
        self.assertIn("new CustomEvent('open-tool'", intel)
        self.assertIn("addEventListener('open-tool'", compact)
        self.assertIn('<InTool x={o?.six} symbol={x.symbol}/>', movers)
        self.assertIn("share=>e(Expiry,{tab:'stocks',start:share})", main)
        self.assertIn("view==='intel'&&<Intel", tool)
        self.assertIn('No order is placed.', intel)
        self.assertIn("useState('intel')", tool)


if __name__ == '__main__':
    unittest.main()
