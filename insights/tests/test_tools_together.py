"""The plan of Index Options: every tool on one side, in a movement time (agree.py, timing.py), and the strike reading of Crude Oil. Made-up data only."""
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import agree as AG, reasons as RE, stops as ST, timing as TM
from insights.expiry.engine import ExpiryEngine
from insights.technical import strike_oi as SO

AT = datetime(2026, 12, 17, 10, 2, tzinfo=IST)


def analysis(**over):
    levels = ST.two(ST.small(dict(entry=120., stop=95., targets=[150., 175., 200.], lot=65, cost_per_lot=70., risk_per_lot=1., underlying_entry=25540., underlying_stop=25500.,
                                  underlying_targets=[dict(price=25600.), dict(price=25650.), dict(price=25700.)], no_chase=129.)))
    checks = [dict(name=n, state=s, text='') for n, s in (('Market direction', 'YES'), ('Option chain', 'YES'), ('FII and PRO', 'WAIT'), ('Price action', 'YES'))]
    r = dict(ok=True, name='NIFTY', market='LIVE', built=AT.isoformat(timespec='seconds'), expiry='2026-12-22', expiries=['2026-12-22', '2026-12-29'], spot=25540., lot=65,
             card=dict(side='CE', trigger='FVG retest', gates=[], levels=levels, option=dict(strike=25550., symbol='NIFTY 22 DEC 25550 CE', security_id='5001', lot=65)),
             buildup=dict(available=True, side='BULLISH', buildup='PUT BUILDUP HEAVY'), entry_check=dict(available=True, sides=dict(CE=dict(checks=checks), PE=dict(checks=[]))))
    for k, v in over.items():
        r[k] = dict(r[k], **v) if isinstance(v, dict) else v
    return r


class Together(unittest.TestCase):
    def test_confirmed_only_when_all_four_agree_in_a_movement_time(self):
        v = AG.view(analysis(), ['CE']*3, AT)
        self.assertEqual((v['status'], v['agree'], v['confirmed']), ('CONFIRMED', 4, True))
        lv = v['levels']
        self.assertTrue(lv['sl2'] < lv['sl1'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
        later = AG.view(analysis(), ['CE']*3, AT.replace(hour=12))
        self.assertEqual((later['status'], later['agree'], later['confirmed']), ('WAIT FOR THE TIME', 4, False))

    def test_one_tool_against_is_enough_for_no_entry(self):
        for r, sides in ((analysis(), ['CE', 'CE', 'PE']), (analysis(), ['PE', 'CE', 'CE']), (analysis(), None), (analysis(buildup=dict(side='BEARISH')), ['CE']*3),
                         (analysis(card=dict(gates=['The market is choppy'])), ['CE']*3), (analysis(card=dict(trigger=None, levels=None)), ['CE']*3),
                         (analysis(entry_check=dict(sides=dict(CE=dict(checks=[dict(name='Volatility', state='NO', text='')]*4)))), ['CE']*3)):
            v = AG.view(r, sides, AT)
            self.assertFalse(v['confirmed'], v)
            self.assertEqual(v['status'], 'DO NOT ENTER')

    def test_a_faint_change_in_open_interest_is_no_agreement(self):
        v = AG.view(analysis(buildup=dict(buildup='NO CLEAR BUILDUP')), ['CE']*3, AT)              # seen live on Crude Oil, 1 January 2027, seven minutes after the open
        self.assertEqual((v['tools'][2]['state'], v['tools'][2]['side'], v['confirmed']), ('WAIT', None, False))
        from insights.expiry import entry_check as EC
        got = lambda side, word: EC.chain(dict(available=True, side=side, buildup=word), 1)['state']
        self.assertEqual([got('BULLISH', 'PUT BUILDUP HEAVY'), got('BULLISH', 'NO CLEAR BUILDUP'), got('BEARISH', 'NO CLEAR BUILDUP')], [EC.YES, EC.WAIT, EC.WAIT])

    def test_a_stop_that_ordinary_swings_reach_is_no_entry(self):
        near = analysis(card=dict(levels=dict(analysis()['card']['levels'], entry=301.6, stop=293.1, chart_stop=293.1, sl1=293.1, sl2=288., targets=[320.55, 326.05, 334.55])))      # Crude Oil live, 1 January 2027
        v = AG.view(near, ['CE']*3, AT)
        self.assertEqual((v['confirmed'], v['tools'][0]['state'], v['agree']), (False, 'WAIT', 3))
        self.assertIn('only 2.8% away', v['tools'][0]['text'])
        far = analysis(card=dict(levels=dict(analysis()['card']['levels'], entry=100., stop=91.9, chart_stop=91.9, targets=[120., 140., 160.])))
        self.assertTrue(AG.view(far, ['CE']*3, AT)['confirmed'])

    def test_closed_market_and_expiry_day_never_confirm(self):
        self.assertEqual(AG.view(analysis(market='CLOSED'), ['CE']*3, AT)['status'], 'MARKET CLOSED')
        v = AG.view(analysis(expiries=['2026-12-17', '2026-12-22']), ['CE']*3, AT)
        self.assertEqual((v['status'], v['confirmed']), ('EXPIRY DAY', False))

    def test_levels_are_shown_even_without_a_trigger(self):
        r = analysis(card=dict(trigger=None, levels=None))
        r['entry_check']['sides']['CE']['levels'] = ST.small(dict(entry=100., stop=70., targets=[120., 140., 160.], lot=65, cost_per_lot=60., risk_per_lot=1., strike=25550.))
        v = AG.view(r, ['CE']*3, AT)
        self.assertEqual((v['status'], v['levels']['sl1'], v['levels']['sl2']), ('DO NOT ENTER', 85., 75.))

    def test_two_stops(self):
        for entry, chart in ((100., 60.), (100., 80.), (100., 84.98), (100., 92.), (3., 2.9), (.2, .1)):
            lv = ST.two(ST.small(dict(entry=entry, stop=chart, targets=[entry*1.2, entry*1.4, entry*1.6], lot=10, cost_per_lot=5., risk_per_lot=1.)))
            self.assertTrue(0 < lv['sl2'] < lv['sl1'] < entry, lv)
            self.assertEqual(lv['sl1'], lv['stop'])
            self.assertGreaterEqual(lv['sl2'], min(entry*.75, lv['sl1'])-.1)


class Times(unittest.TestCase):
    def test_two_stops_are_never_a_few_rupees_apart(self):
        sl1, sl2 = ST.pair(871.25, 736.7)                       # BANKNIFTY, live on 1 January 2027: 740.55 and 736.70
        self.assertEqual(sl1, 740.55)
        self.assertLess(sl2, 871.25-1.29*(871.25-740.55))
        self.assertGreaterEqual(sl2, 871.25*.75-.05)
        self.assertEqual(ST.pair(100., 78.), (85., 78.))        # a stop of the setup that is far enough stays

    def test_signal_times(self):
        at = lambda h, m: datetime(2026, 12, 17, h, m, tzinfo=IST)
        self.assertEqual([TM.signal_time('NIFTY', at(*t)) for t in ((9, 20), (9, 45), (10, 44), (10, 45), (12, 0), (14, 50))], [False, True, True, False, False, False])
        self.assertEqual([TM.signal_time('CRUDEOIL', at(*t)) for t in ((9, 20), (14, 10), (15, 10), (19, 0), (22, 29), (23, 0))], [False, True, False, True, True, False])
        self.assertEqual([TM.moving('NIFTY', at(*t)) for t in ((9, 20), (10, 44), (12, 0), (14, 50))], [True, True, False, True])
        self.assertEqual(TM.state('NIFTY', at(9, 20))['word'], 'MOVING')
        self.assertEqual(TM.state('NIFTY', at(12, 0))['word'], 'QUIET TIME')
        self.assertEqual(TM.state('CRUDEOIL', at(15, 10))['next'], '18:30')

    def test_an_early_close_ends_the_times(self):
        self.assertEqual((TM.profile('CRUDEOIL', 1020)[-1]['at'], len(TM.profile('CRUDEOIL')), len(TM.profile('NIFTY'))), ('16:30', 29, 13))
        s = TM.state('CRUDEOIL', datetime(2027, 1, 1, 15, 10, tzinfo=IST), 17*60)
        self.assertIsNone(s['next'])
        self.assertIn('No more calls today', s['text'])

    def test_the_times_are_the_ones_that_move_in_both_periods(self):
        for name in TM.PROFILE:
            rows = TM.profile(name)
            for p, (a, b, _) in zip(rows, TM.PROFILE[name]):
                if p['moving'] and name != 'CRUDEOIL':
                    self.assertGreater((a+b)/2, 1., (name, p))
            moving, quiet = [p['size'] for p in rows if p['moving']], [p['size'] for p in rows if not p['moving']]
            self.assertGreater(np.mean(moving), 1.2*np.mean(quiet), name)


def option(start, step, oi0, oi_step, day='2026-12-17', n=12):
    idx = pd.date_range(f'{day} 09:15', periods=n, freq='5min', tz=IST)
    c = start+step*np.arange(n)
    return pd.DataFrame(dict(open=c-step/2, high=c+abs(step), low=c-abs(step), close=c, volume=1000., oi=oi0+oi_step*np.arange(n)), index=idx)


class Held(unittest.TestCase):
    def test_the_last_three_readings_match_the_back_test(self):
        from insights.technical import strike_oi_study as ST_
        ce, pe = option(100., 1.5, 6e5, -5e3), option(110., -1.5, 6e5, 2e4)
        before = ((98., 6.2e5), (112., 5.5e5))
        day = ce.index[0].date()
        got = SO.held_sides(ce, pe, before, day)
        self.assertEqual(got, ['CE']*3)
        a, b = ce.assign(strike=25500., spot=25500., iv=12.), pe.assign(strike=25500., spot=25500., iv=12.)
        study = ST_.day_signals(day, a, b, {25500.: before})
        self.assertEqual([ST_.decide(p, ST_.VARIANTS[0]) for t, k, p, *_ in study][-2:], got[-3:-1])        # the study reads candle t at t + 5 minutes
        self.assertEqual(SO.held_sides(ce, pe, ((None, 1.), (1., 1.)), day), [])

    def test_crude_oil_strike(self):
        now = datetime(2026, 12, 17, 10, 32, tzinfo=IST)
        fut = dict(id='77', segment='MCX_COMM', instrument='FUTCOM', symbol='CRUDEOIL', kind='commodity', expiry='2027-01-19')
        asked = []

        def history(item, at, minutes, days, oi=False):
            asked.append((item['segment'], item['instrument']))
            return option(7000., 1., 0, 0, n=15) if item is fut else option(200., 2., 6e3, -50, n=15) if item['id'].startswith('1') else option(220., -2., 6e3, 200, n=15)
        leg = lambda sid, last, prev, oi, poi: dict(security_id=sid, last_price=last, previous_close_price=prev, oi=oi, previous_oi=poi, top_bid_price=last-1, top_ask_price=last+1, implied_volatility=40.)
        oc = {f'{k}.0': dict(ce=leg(str(1000+k//50), 228., 200., 5e3, 6e3), pe=leg(str(2000+k//50), 190., 220., 9e3, 6e3)) for k in range(6700, 7400, 50)}
        broker = SimpleNamespace(history=history, expiry_list=lambda i: ['2027-01-15'], option_chain=lambda i, e: dict(last_price=7300., oc=oc))        # the chain quotes another month
        with tempfile.TemporaryDirectory() as root:
            so = SO.StrikeOI(SimpleNamespace(root=root, broker=broker), SimpleNamespace(analyse=lambda s: {}), lambda item, at: True, clock=lambda: now)
            with mock.patch('insights.expiry.engine.mcx_item', return_value=(fut, None)):
                r = so.analyse('CRUDEOIL')
        self.assertEqual((r['symbol'], r['atm'], r['side'], r['lot'], r['underlying_segment']), ('CRUDEOIL', 7000., 'CE', 100, 'MCX_COMM'))
        self.assertIn(('MCX_COMM', 'OPTFUT'), asked)
        c = r['card']
        self.assertEqual((c['kind'], c['exchange'], c['segment'], c['square_off']), ('commodity', 'MCX', 'MCX_COMM', '23:40'))
        lv = c['levels']
        self.assertTrue(lv['sl2'] < lv['sl1'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
        self.assertIn('Not', c['tested'].replace('not', 'Not'))
        self.assertEqual(r['held'], ['CE']*3)


class Reasons(unittest.TestCase):
    """Every state of every tool is explained, and the words never say the opposite of the state."""
    built = dict(available=True, side='BULLISH', buildup='PUT BUILDUP HEAVY', day=dict(ce_added=-120000., pe_added=940000., who={'Put writing (short puts)': 900000., 'Call short covering': -130000., 'Long puts (put buying)': 40000.}))

    def test_smart_money(self):
        self.assertEqual(RE.smart_money('CE', self.built, False), 'Near the money since yesterday: calls -1.2 lakh, puts +9.4 lakh. Mostly put writing and call sellers leaving, which supports a rise.')
        self.assertIn('so it is against the PE', RE.smart_money('PE', self.built, False))
        self.assertIn('too small to read', RE.smart_money('CE', self.built, True))
        two = RE.seven_checks('CE', [dict(name='A', state='YES', text=''), dict(name='B', state='NO', text='falling'), dict(name='C', state='NO', text='thin'), dict(name='D', state='NO', text='x')], 3)
        self.assertEqual(two, '1 of 4 back the CE: A. Against it: B (falling). C (thin). Also against it: D.')
        self.assertEqual([RE.count(x) for x in (14460000., 720., -1250., None)], ['+1.45 crore', '+720', '-1,250', '—'])
        self.assertIn('Neither side leads', RE.smart_money('CE', dict(self.built, side='SIDEWAYS'), False))
        self.assertIn('different ways', RE.smart_money('CE', dict(self.built, side='MIXED', agree='since yesterday bullish'), False))
        self.assertEqual(RE.smart_money('CE', dict(available=False, reason='No data'), False), 'No data.')

    def test_strike_reading(self):
        say = lambda *s: RE.strike_reading('CE', list(s), 25250.)
        self.assertIn('on all of the last 3', say('CE', 'CE', 'CE'))
        self.assertIn('only on 2 of the last 3', say('PE', 'CE', 'CE'))
        self.assertIn('opposite of the CE', say('CE', 'CE', 'PE'))
        self.assertIn('neither side', say('CE', 'CE', None))
        self.assertIn('Too few candles', say())

    def test_the_plan_says_why_and_what_to_do(self):
        ok = AG.view(analysis(), ['CE']*3, AT, None, 25550.)
        self.assertEqual(ok['why'], 'All four tools point to the CE in a movement time.')
        self.assertIn('price came back to a fair value gap', ok['tools'][0]['text'])
        late = AG.view(analysis(), ['CE']*3, AT.replace(hour=12))
        self.assertIn('not a signal time', late['why'])
        no = AG.view(analysis(buildup=dict(side='BEARISH'), card=dict(trigger=None, levels=None)), ['CE']*3, AT.replace(hour=12))
        self.assertEqual(no['why'], '2 of 4 tools back the CE. Against it: Smart money. Not yet: Expiry tool. It is also not a signal time any more today.')
        self.assertIn('Do not buy now', no['todo'])
        bad = AG.view(analysis(card=dict(gates=['The market is choppy', 'The CE spread is 3% of the premium'])), ['CE']*3, AT)
        self.assertEqual(bad['tools'][0]['text'], 'It blocks the CE: The market is choppy. Also: The CE spread is 3% of the premium.')
        for v in (ok, late, no, bad):
            self.assertTrue(all(x['text'] and x['text'][0].isupper() or x['text'][0].isdigit() for x in v['tools']))


class Calls(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.told, self.now = [], AT
        service = SimpleNamespace(root=self.tmp.name, broker=SimpleNamespace(configured=lambda: True), event_center=SimpleNamespace(publish=lambda *a: self.told.append(a)),
                                  technical=SimpleNamespace(strike=SimpleNamespace(analyse=lambda n, now=None: dict(held=['CE']*3, strike=25550., side='CE', score=60, verdict='Leans CE'))))
        self.e = ExpiryEngine(service, clock=lambda: self.now)
        self.e.resolve = lambda name, now, expiry=None: (dict(id='13', segment='IDX_I', symbol='NIFTY'), 'index', 'NIFTY', 'NSE', None, None)
        self.e._open_now = lambda name, now: name == 'NIFTY'
        self.e.nearest['NIFTY'] = analysis()

    def test_one_call_when_all_agree_and_out_at_sl1_with_everything(self):
        v = self.e.agree('NIFTY', self.now)
        self.assertTrue(v['confirmed'])
        self.e.agree('NIFTY', self.now+timedelta(minutes=1))
        calls = self.e.desk.calls['NIFTY']
        self.assertEqual(len(calls), 1)
        c = calls[0]
        self.assertEqual((c['source'], c['status'], c['sl1'], c['entry']), ('tools', 'OPEN', 102., 120.))
        self.assertEqual(len([t for t in self.told if t[0].endswith(':given')]), 1)
        self.e.desk._follow(c, dict(bid=101., last=101.), dict(last=25530.), self.now+timedelta(minutes=5))
        self.assertEqual((c['status'], c['why'], c['left']), ('CLOSED', 'SL1', 0.))
        self.assertLess(c['result_pct'], -14)

    def test_only_the_price_of_the_option_ends_it_as_in_the_back_test(self):
        self.e.agree('NIFTY', self.now)
        c = self.e.desk.calls['NIFTY'][0]
        self.e.desk._follow(c, dict(bid=110.), dict(last=c['underlying']['sl2']-50), self.now+timedelta(minutes=5))
        self.assertEqual(c['status'], 'OPEN')
        c['underlying']['sl2'] = None                          # a setup without a level on the index still can be followed
        self.e.desk._follow(c, dict(bid=110.), dict(last=25000.), self.now+timedelta(minutes=6))
        self.assertEqual(c['status'], 'OPEN')

    def test_the_stop_steps_up_and_nothing_is_sold_before_target_3(self):
        self.e.agree('NIFTY', self.now)
        c = self.e.desk.calls['NIFTY'][0]
        for px, stage in ((151., 1), (176., 2)):
            self.e.desk._follow(c, dict(bid=px), dict(last=25600.), self.now+timedelta(minutes=5*stage))
            self.assertEqual((c['stage'], c['left'], c['status']), (stage, 1., 'OPEN'))
        self.e.desk._follow(c, dict(bid=149.), dict(last=25600.), self.now+timedelta(minutes=20))
        self.assertEqual((c['status'], c['why']), ('CLOSED', 'TRAIL'))
        self.assertGreater(c['result_pct'], 20)

    def test_a_strike_without_candles_of_today_says_so(self):
        self.e.service.technical.strike.analyse = lambda n, now=None: dict(held=[], strike=25550., side=None, score=0, verdict='Wait')
        v = self.e.agree('NIFTY', self.now)
        self.assertEqual((v['confirmed'], v['tools'][1]['state'], v['tools'][1]['text'][:53]), (False, 'WAIT', 'Too few candles of today at the 25550 strike to read '))

    def test_other_tools_send_a_message_only_when_the_plan_backs_them(self):
        # 1 January 2027, 10:14: the bell announced a NIFTY CE and a SENSEX CE of an older rule while the plan said there is no call.
        self.assertFalse(self.e.backs('NIFTY', 'CE', self.now))
        self.e.agree('NIFTY', self.now)
        self.assertEqual([self.e.backs(n, s, self.now) for n, s in (('NIFTY', 'CE'), ('NIFTY 50', 'LONG'), ('NIFTY', 'PE'), ('SENSEX', 'CE'), ('NIFTY', ''))], [True, True, False, False, False])
        self.assertFalse(self.e.backs('NIFTY', 'CE', self.now+timedelta(minutes=12)))                     # an old reading backs nothing
        from insights.event_center import EventCenter
        row = dict(underlying='NIFTY', strategy='Opening range', state='READY', side='CE', level_basis='OPTION PREMIUM', entry=139.7, sl=120., t1=169.25, t2=188.95, strike=25250)
        for side, want in (('CE', 1), ('PE', 0)):
            with tempfile.TemporaryDirectory() as root:
                page = dict(updated_at=self.now.isoformat(), premium_setups=[dict(row, side=side)], opening_setups=[dict(row, side=side, state='DIRECTION_READY', spot_entry=1, spot_sl=1, spot_t1=1, spot_t2=1)])
                self.e.clock = lambda: self.now
                center = EventCenter(root, SimpleNamespace(snapshot=lambda m: page if m == 'index-options' else {}, expiry=self.e))
                center.collect(self.now.timestamp())
                self.assertEqual(min(1, len(center.notifications()['alerts'])), want, side)

    def test_an_index_just_chosen_is_read_in_the_background(self):
        # 1 January 2027: a local name hid first(), the thread died and that index was never read again until the next five minutes.
        import time
        read, self.e.nearest = [], {}
        self.e.analyse = lambda name, **k: read.append(name) or self.e.nearest.update({name: analysis()})
        self.e.desk.resting = lambda: False
        self.assertIsNone(self.e.agreement('NIFTY', self.now))
        for _ in range(100):
            if not self.e._agreeing:
                break
            time.sleep(.02)
        self.assertEqual((read, self.e._agreeing), (['NIFTY'], set()))
        v = self.e.agreement('NIFTY', self.now)
        self.assertEqual((v['status'], v['tools'][1]['state']), ('CONFIRMED', 'YES'))

    def test_one_radar_message_a_share_and_direction_a_day(self):
        x = lambda name, side, state: dict(name=name, side=side, state=state, evidence=['why'])
        send = lambda *radar: self.e._alerts(dict(kind='share', name='POLYCAB', card={}, radar=list(radar)), self.now)
        send(x('FVG retest', 'bullish', 'INVALIDATED'))                                                    # its start was never told
        send(x('Breakdown', 'bearish', 'CONFIRMED'), x('VWAP rejection', 'bearish', 'CONFIRMED'))
        send(x('Breakdown', 'bearish', 'CONFIRMED'), x('VWAP rejection', 'bearish', 'INVALIDATED'))
        send(x('Breakdown', 'bearish', 'INVALIDATED'), x('Sweep', 'bullish', 'CONFIRMED'))
        send(x('Breakdown', 'bearish', 'INVALIDATED'))
        self.assertEqual([t[1].split('POLYCAB ')[1] for t in self.told], ['Breakdown (bearish) CONFIRMED', 'Breakdown (bearish) INVALIDATED', 'Sweep (bullish) CONFIRMED'])

    def test_the_strike_is_read_only_when_it_matters(self):
        self.e.nearest['NIFTY'] = analysis(buildup=dict(side='BEARISH'))
        self.e.service.technical.strike.analyse = mock.Mock(side_effect=AssertionError('not asked'))
        v = self.e.agree('NIFTY', self.now)
        self.assertEqual(v['status'], 'DO NOT ENTER')
        self.assertNotIn('NIFTY', self.e.desk.calls)

    def test_the_screen_carries_the_plan_and_the_times(self):
        self.e.agree('NIFTY', self.now)
        row = next(r for r in self.e.desk.board('NIFTY', self.now)['rows'] if r['name'] == 'NIFTY')
        self.assertEqual((row['word'], row['call']['source'], row['together']['status'], row['timing']['word']), ('CE', 'tools', 'CONFIRMED', 'SIGNAL TIME'))
        self.assertEqual(len(row['profile']), 13)

    def test_just_after_the_open_the_plan_does_not_say_closed(self):
        self.e.nearest['NIFTY'] = analysis(market='CLOSED')
        self.e.agreed['NIFTY'] = dict(AG.view(self.e.nearest['NIFTY'], ['CE']*3, self.now), asked=True)
        plan = next(r for r in self.e.desk.board('NIFTY', self.now)['rows'] if r['name'] == 'NIFTY')['together']
        self.assertEqual((plan['status'], plan['confirmed']), ('FIRST READ', False))


if __name__ == '__main__':
    unittest.main()
