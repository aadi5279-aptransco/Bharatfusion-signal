"""Phase 9: the combined technical and fundamental assessment (insights/combined.py), on made-up reports."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from insights import combined as C
from insights.config import IST

NOW = datetime(2026, 12, 19, 11, 0, tzinfo=IST)


def tech(direction='Bullish', group='Markup', phase='Markup', price=1000.0, intraday='No trade', swing='Developing', swing_side=1,
         positional='Watchlist', pos_side=1, inside=False):
    def plan(style, status, side, entry, stop, zone):
        return dict(style=style, status=status, side=side, direction='Buy' if side > 0 else 'Sell', entry=entry, stop=stop,
                    targets=[dict(price=entry*1.05), dict(price=entry*1.1)], confidence=60, reason='A higher timeframe points the other way'
                    if status == 'No trade' else None, how='from the pullback zone', zone=dict(name='Bullish pullback zone', low=zone[0], high=zone[1]))
    return dict(symbol='ACME', name='Acme Ltd', built='2026-12-19T10:30:00+05:30', timeframes=[dict(tf='daily'), dict(tf='weekly')],
                overview=dict(available=True, price=price, session='2026-12-18', direction=direction, direction_why=['Daily: up-trend']),
                phase=dict(group=group, phase=phase, evidence=['higher lows'], confirm='close above 1020', invalidation=900.0),
                decision=dict(primary='Swing Buy', classification=group, zone='Neutral Zone',
                              key_levels=dict(immediate_support=980.0, major_support=930.0, immediate_resistance=1030.0, major_resistance=1100.0)),
                plans=[plan('intraday', intraday, 1, 1001.0, 995.0, (998.0, 1002.0)),
                       plan('swing', swing, swing_side, 985.0, 960.0, (975.0, 990.0)),
                       plan('positional', positional, pos_side, 950.0, 905.0, (930.0, 960.0) if not inside else (990.0, 1010.0))],
                zones={'Buy zone': dict(low=900.0, high=930.0, side=1, inside=False, points=5, entry=915.0, stop=890.0)},
                divergences=[], tested=dict(intraday=dict(label='Not back-tested.', watch_only=True),
                                            swing=dict(label='WATCH-ONLY. Lost money after costs.', watch_only=True),
                                            positional=dict(label='WATCH-ONLY. Lost money after costs.', watch_only=True)))


def fund(rating='BUY', quality=80, intrinsic=1300.0, price=1000.0, **metrics):
    m = dict(debt_equity=.05, interest_cover=40.0, cash_conversion=1.0, piotroski=7, sales_cagr5=14.0, profit_cagr5=15.0, profit_cagr3=12.0,
             financial=False, roe_avg5=20.0)
    m.update(metrics)
    sh = dict(promoters=60.0, promoters_change4q=metrics.pop('promoters_change4q', 0.0) if 'promoters_change4q' in metrics else 0.0)
    return dict(symbol='ACME', name='Acme Ltd', asof='2026-12-19', version='20261219-100000', price=price, rating=rating,
                rating_why=f'{rating} by the rules.', industry_rating='BUY', quality=quality, metrics=m, shareholding=sh,
                valuation=dict(intrinsic=intrinsic, upside=round(100*(intrinsic/price-1), 1)), risks=['Moves more than the market.'],
                scenarios=dict(cases=dict(bear=dict(intrinsic=intrinsic*.7), bull=dict(intrinsic=intrinsic*1.3)), weighted=intrinsic),
                conviction=dict(level='MEDIUM'))


def line(r, label):
    return next(x['value'] for x in r['summary'] if x['label'] == label)


class CombinedRules(unittest.TestCase):
    def test_the_spec_layout(self):
        r = C.assess(tech(), fund(), NOW)
        labels = [x['label'] for x in r['summary']]
        for need in ('COMPANY QUALITY', 'FUNDAMENTAL OUTLOOK', 'TECHNICAL OUTLOOK', 'VALUATION', 'MARKET STRUCTURE', 'ENTRY ZONE', 'STOP LOSS',
                     'INVESTMENT DECISION', 'TIME HORIZON'):
            self.assertIn(need, labels)
        self.assertEqual(line(r, 'COMPANY QUALITY'), 'STRONG (80/100)')
        self.assertEqual(line(r, 'VALUATION'), 'UNDERVALUED (fair value ₹1,300, +30.0% from ₹1,000)')
        self.assertEqual(line(r, 'MARKET STRUCTURE'), 'MARKUP')
        self.assertEqual(line(r, 'ENTRY ZONE'), '₹930.00–₹960.00 (positional plan (watchlist))')   # validated support: the weekly plan
        self.assertEqual(line(r, 'STOP LOSS'), '₹905.00 (technical invalidation)')
        self.assertEqual((r['investment']['decision'], line(r, 'TIME HORIZON')), ('BUY', 'LONG-TERM (a year and more)'))
        self.assertEqual([t['signal'] for t in r['trading']], ['NO TRADE', 'BUY (developing)', 'WAIT (planned at its zone)'])
        self.assertTrue(all(t['horizon'] for t in r['trading']))
        self.assertTrue(r['investment']['why'] and r['investment']['rule'])                     # every recommendation explained

    def test_good_fundamentals_never_rescue_a_failed_intraday_setup(self):
        r = C.assess(tech(intraday='No trade'), fund(rating='BUY', quality=95), NOW)
        intraday = r['trading'][0]
        self.assertEqual(intraday['signal'], 'NO TRADE')
        self.assertEqual(intraday['note'], 'Fundamentals do not change a failed technical set-up.')

    def test_a_bullish_chart_never_overrides_serious_concerns(self):
        for kw, word in ((dict(cash_conversion=.3), 'not turning into cash'), (dict(piotroski=2), 'Piotroski'),
                         (dict(debt_equity=2.5, interest_cover=1.4), 'High debt'), (dict(profit_cagr3=-15.0), 'shrank')):
            r = C.assess(tech(direction='Strong Bullish', inside=True), fund(rating='BUY', **kw), NOW)
            self.assertEqual(r['investment']['decision'], 'WAIT', kw)
            self.assertTrue(any(word in w for w in r['investment']['why']), r['investment']['why'])
            self.assertTrue(any('bullish chart does not override' in w for w in r['investment']['why']))
            self.assertEqual(r['trading'][1]['note'], 'Fundamentals are weak: a trade only, never an investment; keep the stop.')
        r = C.assess(tech(direction='Strong Bullish'), fund(rating='SELL', intrinsic=700.0), NOW)
        self.assertEqual(r['investment']['decision'], 'SELL')
        self.assertTrue(any('does not override the fundamental SELL' in w for w in r['investment']['why']))

    def test_promoter_selling_is_a_governance_concern(self):
        f = fund()
        f['shareholding']['promoters_change4q'] = -6.5
        r = C.assess(tech(), f, NOW)
        self.assertEqual(r['investment']['decision'], 'WAIT')
        self.assertIn('governance warning', ' '.join(r['investment']['why']))

    def test_technical_timing_of_a_fundamental_buy(self):
        self.assertEqual(C.assess(tech(direction='Bearish', group='Markdown', phase='Markdown'), fund(), NOW)['investment']['decision'], 'WAIT')
        side = C.assess(tech(direction='Sideways', group='Sideways', phase='Range'), fund(), NOW)['investment']
        self.assertEqual(side['decision'], 'WAIT')
        inside = C.assess(tech(direction='Sideways', group='Sideways', phase='Range', inside=True), fund(), NOW)['investment']
        self.assertEqual(inside['decision'], 'BUY')                                              # price inside the support zone
        self.assertEqual(C.assess(tech(), fund(rating='HOLD', intrinsic=1100.0), NOW)['investment']['decision'], 'HOLD')

    def test_missing_sides_are_said_not_filled(self):
        r = C.assess(tech(), None, NOW, 'ACME')
        self.assertEqual(r['investment']['decision'], 'DATA INSUFFICIENT')
        self.assertIn('FUNDAMENTALS', [x['label'] for x in r['summary']])
        self.assertEqual([t['signal'] for t in r['trading']], ['NO TRADE', 'BUY (developing)', 'WAIT (planned at its zone)'])
        r = C.assess(None, fund(), NOW, 'ACME')
        self.assertEqual(r['investment']['decision'], 'WAIT')
        self.assertEqual(r['trading'], [])
        self.assertEqual(line(r, 'ENTRY ZONE'), 'DATA INSUFFICIENT: no validated support zone')

    def test_an_old_report_at_another_price_is_flagged(self):
        r = C.assess(tech(price=1250.0), fund(rating='BUY', price=1000.0, intrinsic=1300.0), NOW)
        self.assertEqual(r['fundamental']['valuation']['level'], 'FAIRLY VALUED')                 # +4% at today's price
        self.assertTrue(any('make a new fundamental report' in w for w in r['investment']['why']))

    def test_a_bank_is_judged_by_return_on_equity(self):
        r = C.assess(tech(), fund(financial=True, debt_equity=8.0, interest_cover=1.2, roe_avg5=16.0), NOW)
        self.assertEqual(r['fundamental']['financial_strength']['level'], 'STRONG')
        self.assertEqual(r['investment']['decision'], 'BUY')                                     # a lender's debt is not a concern


class Service(unittest.TestCase):
    def test_view_journal_and_the_chart_reader_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = []
            saved = tech()
            fake = SimpleNamespace(root=tmp, fundamentals=SimpleNamespace(report=lambda s: fund(), analyse=lambda s: fund()),
                                   technical=SimpleNamespace(analyse=lambda s: ran.append(s) or saved))
            svc = C.Combined(fake)
            r = svc.view('acme', now=NOW)
            self.assertEqual((r['symbol'], r['investment']['decision']), ('ACME', 'BUY'))
            rows = json.loads((Path(tmp)/'combined'/'journal.json').read_text('utf-8'))
            self.assertEqual(rows[-1]['investment'], 'BUY')
            self.assertEqual(rows[-1]['trading']['swing'], 'BUY (developing)')
            # the Chart Reader path never waits: with no technical report of today it starts one and says so
            quick = svc.view('ACME', wait=False, now=NOW)
            self.assertTrue(quick['preparing'])
            self.assertIn('being prepared', quick['technical']['reason'])
            svc.jobs['ACME'].join(5)
            (Path(tmp)/'technical'/'reports').mkdir(parents=True)
            (Path(tmp)/'technical'/'reports'/'ACME.json').write_text(json.dumps(saved), 'utf-8')
            ready = svc.view('ACME', wait=False, now=NOW)
            self.assertNotIn('preparing', ready)
            self.assertEqual(ready['technical']['outlook'], 'BULLISH')

    def test_dhan_unreadable_falls_back_to_the_last_saved_analysis_and_waits_before_trying_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def broken(s):
                calls.append(s)
                raise RuntimeError('token expired')
            fake = SimpleNamespace(root=tmp, fundamentals=SimpleNamespace(report=lambda s: fund()), technical=SimpleNamespace(analyse=broken))
            svc = C.Combined(fake)
            r = svc.view('ACME', now=NOW)
            self.assertIn('No technical analysis: Dhan could not be read just now', r['technical']['reason'])
            old = dict(tech(), built='2026-12-17T15:10:00+05:30')
            (Path(tmp)/'technical'/'reports').mkdir(parents=True)
            (Path(tmp)/'technical'/'reports'/'ACME.json').write_text(json.dumps(old), 'utf-8')
            r = svc.view('ACME', now=NOW)
            self.assertEqual(len(calls), 1)                                     # not asked again within 5 minutes
            self.assertIn('Technical side from the analysis of 2026-12-17 15:10', r['technical']['stale'])
            self.assertEqual(r['investment']['decision'], 'BUY')                # dated, used, and said
            quick = svc.view('ACME', wait=False, now=NOW)
            self.assertNotIn('preparing', quick)
            self.assertEqual(len(calls), 1)

    def test_an_empty_analysis_when_dhan_is_down_counts_as_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = dict(symbol='ACME', built='2026-12-19T14:05:00+05:30', timeframes=[], overview=dict(available=False, direction='Unknown'),
                         missing={'daily': 'Dhan token expiry has passed on this PC', 'weekly': 'built from daily candles, which are unavailable'})
            calls = []
            fake = SimpleNamespace(root=tmp, fundamentals=SimpleNamespace(report=lambda s: fund()),
                                   technical=SimpleNamespace(analyse=lambda s: calls.append(s) or empty))
            (Path(tmp)/'technical'/'reports').mkdir(parents=True)
            (Path(tmp)/'technical'/'reports'/'ACME.json').write_text(json.dumps(dict(tech(), built='2026-12-16T21:43:00+05:30')), 'utf-8')
            r = C.Combined(fake).view('ACME', now=NOW)
            self.assertIn('Technical side from the analysis of 2026-12-16 21:43: Dhan token expiry has passed on this PC', r['technical']['stale'])
            self.assertEqual(r['technical']['outlook'], 'BULLISH')

    def test_the_technical_tab_keeps_its_last_good_report_when_no_candles_were_read(self):
        from insights.technical.tab import TechnicalTab
        with tempfile.TemporaryDirectory() as tmp:
            tab = TechnicalTab.__new__(TechnicalTab)
            import threading
            tab.home, tab._lock = Path(tmp)/'technical', threading.Lock()
            good = dict(tech(), timeframes=[dict(tf='daily')], overview=dict(available=True, price=1000.0, session='2026-12-16', direction='Bullish'))
            tab._save(good)
            tab._save(dict(symbol='ACME', timeframes=[], overview=dict(available=False), decision={}))
            saved = json.loads((Path(tmp)/'technical'/'reports'/'ACME.json').read_text('utf-8'))
            self.assertEqual(saved['overview']['direction'], 'Bullish')
            self.assertEqual(len(json.loads((Path(tmp)/'technical'/'journal.json').read_text('utf-8'))), 1)

    def test_routes(self):
        from insights.tests.test_fundamental_provenance import service as fundamentals_service
        from insights.api import create_app
        with tempfile.TemporaryDirectory() as tmp:
            fa = fundamentals_service(tmp)
            fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
            holder = SimpleNamespace(root=tmp, fundamentals=fa, technical=SimpleNamespace(analyse=lambda s: tech()))
            holder.combined = C.Combined(holder)
            app = create_app(service=holder) if 'service' in create_app.__code__.co_varnames else None
            if app is None:
                self.skipTest('create_app takes no service here')
            client = app.test_client()
            ok = client.get('/api/v1/combined/ACME')
            self.assertEqual(ok.status_code, 200, ok.get_json())
            self.assertEqual(ok.get_json()['symbol'], 'ACME')
            far = client.get('/api/v1/chart-link/company/ACME', environ_base={'REMOTE_ADDR': '10.0.0.5'})
            self.assertEqual(far.status_code, 403)


if __name__ == '__main__':
    unittest.main()
