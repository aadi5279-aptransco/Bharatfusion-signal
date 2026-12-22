"""Read-only levels and candles for the AI Chart Reader (insights/chart_link.py and its two routes)."""
import tempfile
import unittest
from datetime import datetime
from unittest.mock import Mock

import numpy as np
import pandas as pd

from insights.chart_link import ChartLink
from insights.config import IST
from insights.tests.test_expiry import Broker, service

NOW = datetime(2026, 12, 17, 11, 2, tzinfo=IST)            # Thursday, market open


class Real(Broker):
    """Daily candles of real calendar sessions (with the NSE holidays) and five-minute candles of today."""
    def daily(self, item, now, days, oi=False):
        from insights.exchange_calendar import session_kind
        days_ = [d for d in pd.bdate_range('2026-06-01', '2026-12-16') if session_kind(d.date(), ()) != 'CLOSED']
        idx = pd.DatetimeIndex(days_).tz_localize(IST)
        i = np.arange(len(idx), dtype=float)
        c = 25000+10*i
        return pd.DataFrame(dict(open=c-5, high=c+40, low=c-40, close=c, volume=0.), index=idx)


class ChartLinkTests(unittest.TestCase):
    def link(self, broker=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        return ChartLink(service(self.tmp.name, broker or Real()), clock=lambda: NOW)

    def test_levels_for_nifty(self):
        r = self.link().levels('NIFTY', 15, now=NOW)
        self.assertTrue(r['ok'])
        self.assertEqual((r['kind'], r['exchange']), ('index', 'NSE'))
        g = {x['id']: x for x in r['groups']}
        pw = g['previous_week']
        self.assertEqual(pw['status'], 'READ')
        self.assertEqual((pw['first'], pw['last']), ('2026-12-07', '2026-12-11'))
        self.assertEqual({x['key'] for x in pw['levels']}, {'PWO', 'PWH', 'PWL', 'PWC', 'PWE'})
        self.assertEqual(g['previous_day']['last'], '2026-12-16')
        self.assertIn('ORH', r['flat'])
        self.assertEqual(r['opening_minutes'], 15)

    def test_wrong_opening_and_names(self):
        link = self.link()
        with self.assertRaises(ValueError):
            link.levels('NIFTY', 10, now=NOW)
        for bad in ('NIFTY 24500 CE', 'NIFTY26DEC24500PE', 'NIFTY-Dec2026-FUT', ''):
            with self.assertRaises(ValueError, msg=bad):
                link.levels(bad, 15, now=NOW)
        for bad_tf in ('30s', '13h', '2D'):
            with self.assertRaises(ValueError, msg=bad_tf):
                link.candles('NIFTY', bad_tf, now=NOW)

    def test_names_ending_in_ce_are_shares_not_options(self):
        link = self.link()
        link.service._lookup = lambda n: dict(segment='NSE_EQ', id='2885', kind='stock', symbol='RELIANCE') if n.upper() == 'RELIANCE' else None
        self.assertTrue(link.levels('RELIANCE', 15, now=NOW)['ok'])

    def test_hours_have_the_short_last_bar_like_every_broker_chart(self):
        # Fixed 21 Dec 2026: Dhan's 60-minute series has no 15:15-15:30 bar (6 bars a day where NSE charts and TradingView
        # draw 7), so a 1-hour chart could not be matched. Hours are built from 15-minute candles from the session open.
        from insights.chart_link import tf_spec
        self.assertEqual(tf_spec('1h'), ('built', '15m', 60))
        self.assertEqual(tf_spec('2h'), ('built', '15m', 120))
        link = self.link()
        rows = link.candles('NIFTY', '1h', 300, now=NOW)['candles']
        days = {}
        for c in rows:
            t = pd.Timestamp(c['t'], unit='s', tz='UTC').tz_convert(IST)
            days.setdefault(t.date(), []).append(t.strftime('%H:%M'))
        full = [v for d, v in days.items() if d < NOW.date()]
        self.assertTrue(full)
        for bars in full:
            self.assertEqual(bars, ['09:15', '10:15', '11:15', '12:15', '13:15', '14:15', '15:15'])
        self.assertIn(15, {r[2] for r in link.service.broker.reads if r[0] == 'history'})
        self.assertNotIn(60, {r[2] for r in link.service.broker.reads if r[0] == 'history'})

    def test_candles_on_every_timeframe(self):
        link = self.link()
        for tf in ('1m', '2m', '3m', '5m', '10m', '15m', '30m', '45m', '75m', '1h', '2h', '4h', '1D', '1W', '1Mo'):
            r = link.candles('NIFTY', tf, 50, now=NOW)
            self.assertTrue(r['ok'], tf)
            self.assertLessEqual(r['count'], 50)
            ts = [c['t'] for c in r['candles']]
            self.assertEqual(ts, sorted(ts), tf)
            self.assertTrue(all(c['l'] <= min(c['o'], c['c']) and c['h'] >= max(c['o'], c['c']) for c in r['candles']), tf)
        w = link.candles('NIFTY', '1W', 50, now=NOW)
        self.assertTrue(w['last_forming'])                                   # the week of 14 Dec is still running
        self.assertEqual(pd.Timestamp(w['candles'][-1]['t'], unit='s', tz='UTC').tz_convert(IST).date().isoformat(), '2026-12-14')
        day = link.candles('NIFTY', '1D', 50, now=NOW)
        self.assertTrue(day['last_forming'])                              # today's candle, built from today's 5m candles
        self.assertEqual(pd.Timestamp(day['candles'][-1]['t'], unit='s', tz='UTC').tz_convert(IST).date(), NOW.date())
        five = link.service.broker.history(link._item('NIFTY', NOW), NOW, minutes=5, lookback_days=5)
        five = five[five.index.date == NOW.date()]
        self.assertEqual(day['candles'][-1]['h'], round(float(five['high'].max()), 2))
        self.assertEqual(day['candles'][-1]['o'], round(float(five['open'].iloc[0]), 2))
        self.assertEqual(link.candles('NIFTY', '5m', 50, now=NOW)['volume'], 'own')
        ten = link.candles('NIFTY', '10m', 400, now=NOW)['candles']
        five = link.candles('NIFTY', '5m', 400, now=NOW)['candles']
        first10 = [c for c in five if ten[-3]['t'] <= c['t'] < ten[-3]['t']+600]
        self.assertEqual(len(first10), 2)                                 # a 10m candle is two 5m candles
        self.assertEqual(ten[-3]['h'], max(c['h'] for c in first10))
        self.assertEqual(ten[-3]['o'], first10[0]['o'])

    def test_drawings_and_guide(self):
        link = self.link()
        r = link.drawings('NIFTY', '5m', now=NOW)
        self.assertTrue(r['ok'])
        self.assertEqual((r['status'], r['tf'], r['kind']), ('READ', '5m', 'index'))
        self.assertIn('summary', r['guide'])
        self.assertEqual(r['last_completed']['back'], 0)
        self.assertTrue(link.drawings('NIFTY', '10m', now=NOW)['ok'])
        with self.assertRaises(ValueError):
            link.drawings('NIFTY', '30s', now=NOW)

    def test_timeframes_kept_in_step(self):
        from insights.chart_link import higher
        self.assertEqual(higher('5m'), ['15m', '1h', '1D'])
        self.assertEqual(higher('2m'), ['5m', '15m', '1h'])
        self.assertEqual(higher('15m'), ['1h', '1D'])
        self.assertEqual(higher('1h'), ['1D', '1W'])
        self.assertEqual(higher('1D'), ['1W', '1Mo'])
        self.assertEqual(higher('1Mo'), [])
        r = self.link().mtf('NIFTY', '5m', now=NOW)
        self.assertTrue(r['ok'])
        self.assertEqual([f['tf'] for f in r['frames']], ['5m', '15m', '1h', '1D'])
        own, *up = r['frames']
        self.assertNotIn('drawings', own)                                  # the chart's own drawings come separately
        for f in up:
            if f['status'] == 'READ':
                self.assertTrue(f['times'])
                self.assertTrue(all(d['layer'] in ('zones', 'trendlines', 'channels', 'fibonacci') for d in f['drawings']))
            else:
                self.assertIn('needed', f['reason'])                         # too few candles: says so, no guess
        self.assertEqual(set(r['alignment']['trends']), {f['tf'] for f in r['frames'] if f['status'] == 'READ'})
        self.assertIn('Timeframes in step', r['alignment']['text'])
        with self.assertRaises(ValueError):
            self.link().mtf('NIFTY', '30s', now=NOW)

    def test_back_test_verdicts_are_attached(self):
        from unittest import mock
        from insights import chart_link as CL
        study = dict(tf='15m', instruments=129, verdicts={
            'zones BREAKOUT': dict(works=False, why='lost after costs on the earlier period',
                                   earlier=dict(n=900, win=40., avg_net=-.05, avg_r=-.1, pf=.8), later=dict(n=400)),
            'trendlines RETEST': dict(works=True, why='works on the earlier period',
                                      earlier=dict(n=300, win=55., avg_net=.03, avg_r=.1, pf=1.2), later=dict(n=100))})
        with mock.patch.object(CL, '_study', return_value=study):
            r = self.link().drawings('NIFTY', '5m', now=NOW)
        for d in r['drawings']:
            self.assertIn('tested', d)
            if d['layer'] == 'zones':
                self.assertFalse(d['tested']['BREAKOUT']['works'])
                self.assertEqual(d['tested']['BREAKOUT']['earlier']['n'], 900)
                self.assertIsNone(d['tested']['RETEST'])                  # not in the study: not tested
        self.assertIn('worked on the earlier period: trendlines RETEST', r['guide']['tested'])
        with mock.patch.object(CL, '_study', return_value={}):
            r2 = ChartLink(self.link().service, clock=lambda: NOW).drawings('NIFTY', '15m', now=NOW)
        self.assertEqual(r2['guide']['tested'], 'Alerts not back-tested yet.')

    def test_answers_are_cached(self):
        b = Real()
        link = self.link(b)
        link.candles('NIFTY', '5m', 100, now=NOW)
        n = len(b.reads)
        link.candles('NIFTY', '5m', 100, now=NOW)
        self.assertEqual(len(b.reads), n)

    def test_routes_are_read_only_and_local(self):
        from insights.api import create_app
        svc = Mock()
        svc.chart_link.levels.return_value = dict(ok=True, groups=[])
        svc.chart_link.candles.side_effect = ValueError('tf must be one of 1m')
        client = create_app(svc).test_client()
        r = client.get('/api/v1/chart-link/levels/NIFTY?opening=30')
        self.assertEqual(r.status_code, 200)
        svc.chart_link.levels.assert_called_with('NIFTY', '30')
        self.assertEqual(client.get('/api/v1/chart-link/candles/NIFTY?tf=2m').status_code, 400)
        svc.chart_link.drawings.return_value = dict(ok=True, status='READ', drawings=[], guide=None)
        r = client.get('/api/v1/chart-link/drawings/NIFTY?tf=10m&count=300')
        self.assertEqual(r.status_code, 200)
        svc.chart_link.drawings.assert_called_with('NIFTY', '10m', '300')
        self.assertEqual(client.get('/api/v1/chart-link/drawings/NIFTY', environ_base={'REMOTE_ADDR': '10.0.0.2'}).status_code, 403)
        self.assertEqual(client.post('/api/v1/chart-link/drawings/NIFTY').status_code, 405)
        svc.chart_link.mtf.return_value = dict(ok=True, frames=[], alignment={})
        self.assertEqual(client.get('/api/v1/chart-link/mtf/NIFTY?tf=5m').status_code, 200)
        svc.chart_link.mtf.assert_called_with('NIFTY', '5m')
        self.assertEqual(client.get('/api/v1/chart-link/mtf/NIFTY', environ_base={'REMOTE_ADDR': '10.0.0.2'}).status_code, 403)
        self.assertEqual(client.post('/api/v1/chart-link/levels/NIFTY').status_code, 405)
        r = client.get('/api/v1/chart-link/levels/NIFTY', environ_base={'REMOTE_ADDR': '192.168.1.5'})
        self.assertEqual(r.status_code, 403)


if __name__ == '__main__':
    unittest.main()
