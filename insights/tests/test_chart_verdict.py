"""The app's answer to the AI Chart Reader's STRONG BUY / STRONG SELL / NO TRADE (insights/service.chart_verdict, 21 Dec 2026):
today's tested lists that include one share, each with passes=True only when its back-test had PF >= 1.1 on both periods."""
from datetime import datetime
import unittest

from insights.config import IST
from insights.service import InsightsService


class Fake:
    def __init__(self, day):
        self.day = day

    def opening_top5(self):
        pick = dict(symbol='HAL', side='BUY', entry=5942., stop=5845.19, target1=6038.81, target2=6135.62, target=2., state='IN TRADE')
        late = dict(symbol='HAL', side='BUY', entry=5990., stop=5800., target1=6180., target2=6370., target=1., state='WAITING')
        return dict(day=self.day, picks=[late, dict(late, symbol='CUB', side='SELL')], early=dict(day=self.day, picks=[pick]))

    def stretch_0930(self):
        return dict(day=self.day, rows=[dict(symbol='QUICKHEAL', side='SELL', entry=286.52, net=-.1, fno=False, circuit='OK'),
                                         dict(symbol='EMUDHRA', side='SELL', entry=641.9, net=None, fno=False, circuit='DO NOT TRADE', circuit_text='At its upper circuit: you may not be able to buy it back.')])


class ChartVerdictTests(unittest.TestCase):
    def test_todays_tested_lists_for_one_share(self):
        today = datetime.now(IST).date().isoformat()
        got = InsightsService.chart_verdict(Fake(today), 'hal')
        self.assertEqual([r['rule'] for r in got['rules']], ['Big money footprints at 09:30', 'Big money footprints at 09:40'])
        first, second = got['rules']
        self.assertEqual((first['side'], first['target'], first['state'], first['passes']), ('BUY', 6135.62, 'IN TRADE', True))
        self.assertEqual((second['target'], second['passes']), (6180., True))            # the 09:40 read exits at 1R
        self.assertIn('PF 1.11', first['tested'])
        st = InsightsService.chart_verdict(Fake(today), 'QUICKHEAL')['rules']
        self.assertEqual((st[0]['side'], st[0]['stop'], st[0]['state'], st[0]['passes']), ('SELL', None, 'OPEN', True))
        stuck = InsightsService.chart_verdict(Fake(today), 'EMUDHRA')['rules'][0]                # at its circuit: never a STRONG call
        self.assertEqual((stuck['state'], stuck['passes']), ('DO NOT TRADE', False))
        self.assertIn('buy it back', stuck['exit_rule'])
        self.assertEqual(InsightsService.chart_verdict(Fake(today), 'RELIANCE')['rules'], [])
        self.assertEqual(InsightsService.chart_verdict(Fake('2026-12-18'), 'HAL')['rules'], [])   # another day's list is not today's


if __name__ == '__main__':
    unittest.main()


class ResolveAnyShareTests(unittest.TestCase):
    def test_a_share_outside_the_mapped_lists_is_found_in_the_evening_list(self):
        # Fixed 21 Dec 2026: QUICKHEAL (44% above its 20-day average) could not be opened by the Chart Reader link or the
        # Technical Analysis tab, because it is neither in the mapped Dhan list nor in the NIFTY 500.
        import json
        import tempfile
        from pathlib import Path
        from insights.technical.report import resolve
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)/'research'/'gap_study'
            d.mkdir(parents=True)
            (d/'shares.json').write_text(json.dumps([dict(symbol='QUICKHEAL', id='12345')]), 'utf-8')
            svc = type('S', (), {'root': Path(tmp), 'nifty500': None, '_lookup': lambda self, n: None})()
            item = resolve(svc, 'quickheal', None, lambda s: ''.join(c for c in str(s).upper() if c.isalnum()))
            self.assertEqual((item['segment'], item['id'], item['kind'], item['symbol']), ('NSE_EQ', '12345', 'stock', 'QUICKHEAL'))
            with self.assertRaises(ValueError):
                resolve(svc, 'NOSUCHSHARE', None, lambda s: str(s).upper())
