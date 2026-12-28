"""STRONG BUY / STRONG SELL / NO TRADE on every chart (engine/verdict.py, the user's request of 21 Dec 2026): STRONG only
from a rule that passed its back-test after costs on both periods, never from the chart's own watch-only checks."""
import unittest

from engine import overlay
from engine.verdict import decide, picture_stretch


def reading(closes=None, signals=None, scale=True):
    closes = closes or [100.] * 25
    items = [dict(i=i, x=10. + 8 * i, dir='up', o=c, h=c + 1, l=c - 1, c=c, w_px=5,
                  y=dict(h=200 - c, l=202 - c, top=200 - c, bottom=201 - c)) for i, c in enumerate(closes)]
    r = dict(candles=dict(items=items, count=len(items), pitch_px=8), size=[900, 500],
             layout=dict(price_pane=[0, 0, 820, 480]), signals=dict(items=signals or []))
    if scale:
        r['price_scale'] = dict(map=dict(kind='linear', a=300., b=-1.))     # price = 300 - y
    return r


def pick(side='BUY', state='WAITING', passes=True, rule='Big money footprints at 09:30'):
    return dict(rule=rule, side=side, entry=105., stop=101., target=113., state=state, passes=passes,
                exit_rule='Enter only on the break of the opening range by 11:15.', tested='EARLIER: +0.06% a trade, PF 1.11')


class VerdictTests(unittest.TestCase):
    def test_no_tested_rule_is_no_trade_with_the_reason(self):
        v = decide(reading(), {'rules': []}, '5m', {'kind': 'equity'})
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertIn('No tested rule picks this chart now.', v['why'])
        v = decide(reading(), None, '5m', {'kind': 'equity'}, why_no_app='The app is not running.')
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertIn('The app is not running.', v['why'])

    def test_a_passing_open_pick_is_strong_with_its_levels(self):
        v = decide(reading(), {'rules': [pick()]}, '5m', {'kind': 'equity'})
        self.assertEqual((v['call'], v['entry'], v['stop'], v['target'], v['waiting']), ('STRONG BUY', 105., 101., 113., True))
        v = decide(reading(), {'rules': [pick('SELL', 'IN TRADE')]}, '15m', {'kind': 'equity'})
        self.assertEqual((v['call'], v['waiting']), ('STRONG SELL', False))

    def test_failed_finished_or_disagreeing_rules_are_no_trade(self):
        self.assertEqual(decide(reading(), {'rules': [pick(passes=False)]}, '5m')['call'], 'NO TRADE')
        v = decide(reading(), {'rules': [pick(state='STOP')]}, '5m')
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertTrue(any('stop' in w for w in v['why']))
        v = decide(reading(), {'rules': [pick('BUY'), pick('SELL', rule='Stretched 25% from the 20-day average at 09:30')]}, '5m')
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertIn('disagree', v['why'][0])

    def test_the_charts_own_checks_never_make_a_strong_call(self):
        sig = [dict(kind='BEAR TRAP', dir=1, candles_ago=1), dict(kind='SWEEP LOW', dir=1, candles_ago=3)]
        v = decide(reading(signals=sig), {'rules': []}, '1D', {'kind': 'equity'})
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertEqual(v['lean'][0], 'BEAR TRAP (up, 1 candles ago)')
        self.assertIn('Watch-only', v['lean_note'])

    def test_the_stretch_rule_on_a_daily_chart_of_a_share(self):
        up = [100.] * 24 + [130.]                               # 30% above the 20 closes before it
        v = decide(reading(up), None, '1D', {'kind': 'equity'})
        self.assertEqual((v['call'], v['entry']), ('STRONG SELL', 130.))
        self.assertIsNone(v['stop'])
        self.assertEqual(decide(reading([100.] * 24 + [72.]), None, '1D', {'kind': 'equity'})['call'], 'STRONG BUY')
        self.assertIsNone(picture_stretch(reading(up), '5m', {'kind': 'equity'}))           # daily only: the rule was tested so
        self.assertIsNone(picture_stretch(reading(up), '1D', {'kind': 'index'}))            # shares only
        self.assertIsNone(picture_stretch(reading([100.] * 24 + [120.]), '1D', {'kind': 'equity'}))   # only 20% away

    def test_a_share_at_its_circuit_is_no_trade_whatever_the_rule_says(self):
        up = [100.] * 23 + [124., 130.2]                        # +5.0% on the day, 28% above its average
        r = reading(up)
        self.assertEqual(decide(r, None, '1D', {'kind': 'equity'})['call'], 'STRONG SELL')      # it traded above its close
        r['candles']['items'][-1]['h'] = 130.2                  # closed on its high: locked
        v = decide(r, None, '1D', {'kind': 'equity'})
        self.assertEqual(v['call'], 'NO TRADE')
        self.assertIn('upper circuit', v['why'][0])
        app = {'rules': [dict(pick('SELL', 'DO NOT TRADE', False), exit_rule='At its upper circuit: you may not be able to buy it back.')]}
        v = decide(reading([100.] * 24 + [130.]), app, '1D', {'kind': 'equity'})
        self.assertEqual(v['call'], 'NO TRADE')                 # the app's circuit mark also stops the picture's own rule
        self.assertIn('buy it back', v['why'][0])

    def test_a_strong_call_is_drawn_and_no_trade_draws_nothing(self):
        r = reading()
        r['verdict'] = decide(r, {'rules': [pick()]}, '5m', {'kind': 'equity'})
        shapes = [s for s in overlay.build(r)['shapes'] if s['layer'] == 'verdict']
        self.assertEqual([round(s['y1']) for s in shapes], [195, 199, 187])              # entry 105, stop 101, target 113
        self.assertTrue(shapes[0]['label'].startswith('STRONG BUY · BUY above'))
        self.assertEqual(overlay.payload(r)['verdict']['call'], 'STRONG BUY')
        r['verdict'] = decide(r, {'rules': []}, '5m')
        self.assertFalse([s for s in overlay.build(r)['shapes'] if s['layer'] == 'verdict'])


if __name__ == '__main__':
    unittest.main()
