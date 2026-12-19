"""Phase 11 (QA): the continuation spec's Module 4 checklist.

1. New tests for what the checklist asks and no earlier test checked: a descending trendline, the Monday week boundary,
   known-answer fundamentals (CAGR, period returns, the industry benchmark, a hand-computed DCF, Piotroski, the
   competitor rank and share), the engines' independence, no broker connection and no order placement in the new code,
   and the INSTITUTIONAL RESEARCH dashboard's ten tabs.
2. A traceability matrix: every checklist item points at the tests that check it, in this app and in the AI Chart
   Reader. The matrix test fails if any listed test is renamed or removed, so the QA report cannot drift from the code.
"""
import ast
import math
import re
import unittest
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from insights import drawings as DR, levels as LV
from insights.fundamentals import analysis as A, prices as P
from insights.tests.test_drawings import by_type, channel
from insights.tests.test_levels import at, daily, expect, five_min, group, trading_days, values

ROOT = Path(__file__).resolve().parents[2]


class TrendlineQA(unittest.TestCase):
    def test_descending_trendline_and_falling_channel(self):
        out = DR.build(channel(slope=-.2), '5m')
        self.assertEqual(out['status'], 'READ')
        falling = [d for d in by_type(out, 'trendline') if d['name'].startswith('Falling')]
        self.assertTrue(falling, out['counts'])
        t = falling[0]
        self.assertAlmostEqual(t['boundaries'][0]['slope'], -.2, delta=.02)
        self.assertEqual(t['direction'], 1)                                  # a resistance line breaks upward
        self.assertIn('close above', t['confirmation'])
        self.assertGreaterEqual(t['touches'], 3)
        ch = by_type(out, 'channel')
        self.assertTrue(ch and ch[0]['name'].lower().startswith('falling'), [c['name'] for c in ch])


class WeekBoundaryQA(unittest.TestCase):
    def test_monday_before_the_open_and_during_the_new_week(self):
        d = daily(trading_days(date(2026, 6, 1), date(2026, 12, 11)))
        e = expect(d, date(2026, 12, 7), date(2026, 12, 11))
        before = LV.levels(d, None, at('2026-12-14 08:30'))                 # Monday before the open
        pw = group(before, 'previous_week')
        self.assertEqual((pw['first'], pw['last']), ('2026-12-07', '2026-12-11'))
        self.assertEqual(values(pw)['H'], e['H'])
        d2 = daily(trading_days(date(2026, 6, 1), date(2026, 12, 14)))
        during = LV.levels(d2, five_min('2026-12-15', '11:00'), at('2026-12-15 11:05'))   # Tuesday: still last week
        self.assertEqual(group(during, 'previous_week')['last'], '2026-12-11')
        self.assertEqual(group(during, 'previous_day')['first'], '2026-12-14')


class FundamentalKnownAnswers(unittest.TestCase):
    def test_cagr(self):
        self.assertEqual(A.cagr(100, 200, 5), 14.9)                          # 2 ** (1/5) - 1 = 14.87%
        self.assertEqual(A.cagr(100, 100, 3), 0.0)
        self.assertEqual(A.cagr(200, 100, 2), -29.3)
        for bad in ((0, 100, 3), (100, -5, 3), (100, 200, 0), (None, 100, 3)):
            self.assertIsNone(A.cagr(*bad), bad)

    def series(self, rate, years=6):
        idx = pd.bdate_range('2020-12-01', periods=int(252*years))
        days = np.array([(t-idx[0]).days for t in idx])
        return pd.Series(100*(1+rate)**(days/365.25), index=idx)

    def test_period_returns_and_their_cagr(self):
        s = self.series(.10)
        total1, cagr1 = P.period_return(s, 1)
        total5, cagr5 = P.period_return(s, 5)
        self.assertAlmostEqual(total1, 10.0, delta=.2)
        self.assertAlmostEqual(cagr5, 10.0, delta=.1)
        self.assertAlmostEqual(total5, 100*(1.1**5-1), delta=.5)
        self.assertEqual(P.period_return(s.iloc[-100:], 1), (None, None))  # too short a history: no figure

    def test_industry_benchmark_is_the_mean_of_the_peers(self):
        company, a, b, nifty = self.series(.10), self.series(.20), self.series(.0), self.series(.05)
        t = P.table(company, [a, b], nifty)
        ta, tb = P.period_return(a, 1)[0], P.period_return(b, 1)[0]
        self.assertAlmostEqual(t[1]['industry']['total'], round((ta+tb)/2, 1), delta=.11)
        self.assertEqual(t[1]['industry']['peers'], 2)
        self.assertAlmostEqual(t[1]['nifty']['total'], 5.0, delta=.2)

    def test_dcf_matches_a_hand_calculation(self):
        fcf, g1, r, gt = 100.0, 10.0, 12.0, 5.0
        v, f = 0.0, fcf
        for t in range(1, 11):
            g = g1 if t <= 5 else g1+(gt-g1)*(t-5)/5
            f *= 1+g/100
            v += f/(1+r/100)**t
        v += f*(1+gt/100)/(r/100-gt/100)/(1+r/100)**10
        self.assertAlmostEqual(A.dcf_value(fcf, g1, r, gt), v, places=6)
        self.assertIsNone(A.dcf_value(fcf, g1, 5.0, 5.0))                  # discount rate at or below terminal growth

    def test_piotroski_counts_its_eight_signals(self):
        good = A.piotroski(np_=[80, 100], cfo=[90, 120], assets=[1000, 1000], debt=[200, 150], eps=[8, 10], opm=[15, 17], sales=[900, 1000])
        self.assertEqual(good[0], 8)
        # loss, cash burn worse than the loss, more debt, twice the shares (profit per share fell faster), lower margin and turnover
        bad = A.piotroski(np_=[100, -10], cfo=[90, -15], assets=[1000, 1200], debt=[100, 300], eps=[10, -0.5], opm=[17, 12], sales=[1000, 900])
        self.assertEqual(bad[0], 0, bad[1])
        self.assertEqual(A.piotroski([1], [1], [1], [1], [1], [1], [1]), (None, []))   # one year: not worked out

    def test_competitor_rank_and_share(self):
        from insights.fundamentals import screener as S
        from insights.tests.test_fundamentals import page
        st = S.parse(page(), 'ACME')
        r = A.report(st, dict(returns={}, risk=dict(close=900.)))
        mcap = st['top']['Market Cap']
        peers = [p for p in st['peers'] if p.get('symbol') != 'ACME']
        self.assertEqual(r['rank'], 1+sum(1 for p in peers if p.get('mcap') and p['mcap'] > mcap))
        mine = A.quarterly(st['quarters'], 'Sales', 'Revenue')[-1]
        others = sum(p['sales_q'] for p in st['peers'] if p.get('symbol') != 'ACME' and p.get('sales_q'))
        self.assertAlmostEqual(r['peer_share'], round(100*mine/(mine+others), 1), places=1)


class NotACompanyQA(unittest.TestCase):
    """Found by the Phase 11 live check: the NIFTY index has a page on the statements source with no company statements."""

    def test_an_index_or_a_page_without_statements_gets_no_fundamental_report(self):
        import tempfile
        from insights.fundamentals import screener as S
        from insights.fundamentals.service import Fundamentals
        from insights.tests.test_fundamental_provenance import service
        with tempfile.TemporaryDirectory() as tmp:
            fa = service(tmp)
            asked = []
            fa.fetch = lambda s: asked.append(s) or (dict(symbol=s, name='Nifty 50', top={'Current Price': 25729.0}, profit_loss={}, peers=[]),
                                                     f'https://example.org/company/{s}/')
            for sym in ('NIFTY', 'BANKNIFTY', 'CRUDEOIL'):
                with self.assertRaisesRegex(ValueError, 'not a company'):
                    fa.analyse(sym)
            self.assertEqual(asked, [])                                     # refused before any page is read
            with self.assertRaisesRegex(ValueError, 'no company statements'):
                fa.analyse('SOMEETF')
            self.assertFalse((Path(tmp)/'fundamentals'/'reports'/'SOMEETF.json').exists())


def _py(folder):
    return [p for p in (ROOT/folder).rglob('*.py') if 'tests' not in p.parts and '__pycache__' not in p.parts]


def _imports(path):
    tree = ast.parse(path.read_text('utf-8'))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out |= {f'{node.module}.{a.name}' for a in node.names}
    return out


ORDER_CALLS = ('place_order', 'modify_order', 'cancel_order', 'place_slice_order', 'place_forever', 'modify_forever',
               'cancel_forever', 'convert_position', 'kill_switch', 'exit_all')


class IntegrationQA(unittest.TestCase):
    def test_technical_and_fundamental_engines_are_independent(self):
        for p in _py('insights/technical'):
            self.assertFalse([m for m in _imports(p) if m.startswith('insights.fundamentals')], p)
        for p in _py('insights/fundamentals'):
            self.assertFalse([m for m in _imports(p) if m.startswith('insights.technical')], p)
        for p in _py('AI_Chart_Reader/engine'):
            self.assertFalse([m for m in _imports(p) if m.split('.')[0] == 'insights'], p)   # the Chart Reader stands alone
        combined = _imports(ROOT/'insights'/'combined.py')
        self.assertFalse([m for m in combined if m.startswith(('insights.technical', 'insights.fundamentals.analysis'))])

    def test_no_order_placement_anywhere_in_the_code(self):
        found = []
        for folder in ('insights', 'AI_Chart_Reader/engine'):
            for p in _py(folder):
                for node in ast.walk(ast.parse(p.read_text('utf-8'))):
                    name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
                    if name in ORDER_CALLS:
                        found.append(f'{p.relative_to(ROOT)}:{node.lineno} {name}')
        self.assertEqual(found, [])
        js = (ROOT/'AI_Chart_Reader'/'extension'/'content.js').read_text('utf-8')
        self.assertNotRegex(js, r'\.click\(\)|dispatchEvent\(|\.submit\(\)')            # the extension never clicks or submits

    def test_no_new_broker_connection(self):
        new = [ROOT/'insights'/'combined.py', ROOT/'insights'/'research_desk.py', ROOT/'insights'/'chart_signals_study.py',
               ROOT/'insights'/'standalone_study.py'] + _py('insights/fundamentals') + _py('AI_Chart_Reader/engine')
        for p in new:
            text = p.read_text('utf-8')
            self.assertFalse([m for m in _imports(p) if m.startswith(('dhanhq', 'insights.brokers'))], p)
            self.assertNotRegex(text, r'https?://[a-z0-9.-]*dhan\.co', p)               # no broker host is called from them
        from insights.fundamentals import economy as E
        self.assertEqual(E.HOSTS, {'www.rbi.org.in', 'rbi.org.in', 'www.federalreserve.gov'})

    def test_the_app_has_no_order_route(self):
        from insights.api import create_app
        app = create_app(service=object())
        risky = sorted(r.rule for r in app.url_map.iter_rules() if re.search(r'order|trade', r.rule, re.I))
        # the only two: order-flow analytics (read-only) and closing a simulated paper trade; a new one fails this test
        self.assertEqual(risky, ['/api/v1/market-insights/index-orderflow', '/api/v1/technical/paper/<trade_id>/close'])

    def test_the_dashboard_has_the_spec_tabs(self):
        spec = ['Live Chart Analysis', 'Trendline Analysis', 'Support & Resistance', 'Previous Week OHLC', 'Fibonacci & Harmonic Patterns',
                'SMC Analysis', 'Volume & Divergence', 'Fundamental Analysis', 'Valuation Dashboard', 'Combined Investment Assessment']
        src = (ROOT/'web'/'src'/'research.jsx').read_text('utf-8')
        tabs = re.findall(r"'([^']+)'", re.search(r'export const TABS=\[(.*?)\];', src, re.S)[1])
        self.assertEqual(tabs, spec)
        main = (ROOT/'web'/'src'/'main.js').read_text('utf-8')
        self.assertIn("['Institutional Research',['Institutional Research']]", main)
        self.assertIn('Export PDF (all ten tabs)', src)


class HelpPanelQA(unittest.TestCase):
    def test_help_opens_on_the_page_body_above_everything(self):
        """Fixed 20 Dec 2026: Help was drawn inside the top bar, whose blur (backdrop-filter) made it the frame of the fixed
        panel, so Help was squeezed into the bar's 70 px behind the page. It must be drawn on document.body, on top."""
        help_src = (ROOT/'web'/'src'/'help.jsx').read_text('utf-8')
        self.assertIn("import {createPortal} from 'react-dom';", help_src)
        self.assertRegex(help_src, r'createPortal\(<div className="help-overlay"[\s\S]*?,document\.body\)')
        css = (ROOT/'web'/'src'/'styles.css').read_text('utf-8')
        z = int(re.search(r'\.help-overlay\{[^}]*z-index:(\d+)', css)[1])
        bars = [int(x) for x in re.findall(r'\.(?:topbar|sidebar)\{[^}]*z-index:(\d+)', css)]
        self.assertGreater(z, max(bars + [0]))


# ------------------------------------------------------------------------------------------- the traceability matrix
APP = 'insights/tests/'
CR = 'AI_Chart_Reader/tests/'
MATRIX = {
    'Trendline: ascending trendline recognition': [APP+'test_drawings.py::test_rising_channel_is_found_with_its_slope'],
    'Trendline: descending trendline recognition': [APP+'test_qa_phase11.py::test_descending_trendline_and_falling_channel'],
    'Trendline: horizontal support/resistance': [APP+'test_drawings.py::test_range_gives_resistance_and_support',
                                                 APP+'test_drawings.py::test_a_level_crossed_again_and_again_is_not_a_zone',
                                                 CR+'test_standalone.py::test_zones_trendline_fibonacci_and_guide'],
    'Trendline: parallel channels': [APP+'test_drawings.py::test_rising_channel_is_found_with_its_slope',
                                     APP+'test_qa_phase11.py::test_descending_trendline_and_falling_channel'],
    'Trendline: breakout confirmation': [APP+'test_drawings.py::test_a_close_breaks_it_and_a_wick_does_not',
                                         APP+'test_drawing_patterns.py::test_a_wick_or_a_tiny_close_is_not_a_breakout'],
    'Trendline: false breakout': [APP+'test_drawing_patterns.py::test_failed_breakout_and_rearm', APP+'test_drawings.py::test_a_failed_break_is_not_drawn',
                                  CR+'test_signals.py::test_bull_trap_and_sweep'],
    'Trendline: trendline retest': [APP+'test_drawing_patterns.py::test_breakout_then_retest', APP+'test_drawing_patterns.py::test_sloped_level_and_downside'],
    'Trendline: chart zoom and scroll alignment': [CR+'test_extension_browser.py::test_drawings_on_the_chart',
                                                   CR+'test_coords.py::test_lines_zones_and_fibonacci_land_on_their_prices',
                                                   CR+'js/overlay.test.mjs::drawings are shown only while the screen matches their picture'],
    'OHLC: previous week high/low/open/close': [APP+'test_levels.py::test_midweek_takes_last_complete_week'],
    'OHLC: previous day OHLC': [APP+'test_levels.py::test_previous_and_current_day_during_the_session'],
    'OHLC: previous month OHLC': [APP+'test_levels.py::test_month_and_quarter', APP+'test_levels.py::test_data_starting_inside_the_quarter'],
    'OHLC: holiday handling': [APP+'test_levels.py::test_good_friday_week_is_complete_on_thursday_evening',
                               APP+'test_levels.py::test_before_the_open_and_on_a_holiday'],
    'OHLC: incomplete candle handling': [APP+'test_levels.py::test_friday_evening_before_dhan_publishes_the_day',
                                         APP+'test_drawings.py::test_the_forming_price_moves_only_the_guide', CR+'test_signals.py::test_no_check_looks_ahead'],
    'OHLC: week boundary updates': [APP+'test_levels.py::test_saturday_takes_the_week_just_finished', APP+'test_levels.py::test_budget_sunday_session_belongs_to_its_week',
                                    APP+'test_levels.py::test_crude_oil_week_ends_at_the_mcx_close',
                                    APP+'test_qa_phase11.py::test_monday_before_the_open_and_during_the_new_week'],
    'Fundamental: historical return calculation': [APP+'test_qa_phase11.py::test_period_returns_and_their_cagr',
                                                   APP+'test_fundamentals.py::test_too_short_a_history_gives_no_return',
                                                   APP+'test_fundamentals.py::test_a_split_is_adjusted_and_reported'],
    'Fundamental: CAGR calculation': [APP+'test_qa_phase11.py::test_cagr', APP+'test_fundamentals.py::test_growth_returns_and_debt'],
    'Fundamental: industry benchmark comparison': [APP+'test_fundamentals.py::test_the_industry_is_the_average_of_the_peers',
                                                   APP+'test_qa_phase11.py::test_industry_benchmark_is_the_mean_of_the_peers',
                                                   APP+'test_fundamental_phase8.py::test_steps_1_and_2_carry_the_sourced_figures'],
    'Fundamental: competitor comparison': [APP+'test_qa_phase11.py::test_competitor_rank_and_share',
                                           APP+'test_fundamental_provenance.py::test_blocks_point_at_listed_figures_and_tables_say_where_columns_come_from'],
    'Fundamental: financial ratios': [APP+'test_fundamentals.py::test_numbers_read_as_published', APP+'test_qa_phase11.py::test_piotroski_counts_its_eight_signals',
                                      APP+'test_fundamentals.py::test_growth_returns_and_debt'],
    'Fundamental: DCF calculation': [APP+'test_qa_phase11.py::test_dcf_matches_a_hand_calculation', APP+'test_fundamentals.py::test_the_dcf_and_its_reverse_agree',
                                     APP+'test_fundamentals.py::test_a_bank_is_valued_on_book_value_not_cash_flow'],
    'Fundamental: valuation scenarios': [APP+'test_fundamental_phase7.py::test_bear_base_bull', APP+'test_fundamental_phase7.py::test_a_bank_moves_its_return_on_equity'],
    'Fundamental: missing data handling': [APP+'test_qa_phase11.py::test_an_index_or_a_page_without_statements_gets_no_fundamental_report',
                                           APP+'test_fundamental_provenance.py::test_a_figure_that_cannot_be_worked_out_is_listed_as_missing',
                                           APP+'test_fundamentals.py::test_a_missing_pillar_is_left_out_not_counted_as_zero',
                                           APP+'test_fundamental_phase7.py::test_nothing_is_shown_in_place_of_an_unreachable_exchange',
                                           APP+'test_fundamental_phase8.py::test_a_source_that_does_not_answer_is_said_and_an_earlier_figure_keeps_its_date',
                                           APP+'test_combined.py::test_missing_sides_are_said_not_filled'],
    'Fundamental: source attribution': [APP+'test_fundamental_provenance.py::test_every_number_of_the_text_comes_from_the_ledger',
                                        APP+'test_fundamental_provenance.py::test_every_figure_has_source_period_date_and_type'],
    'Fundamental: BUY/SELL/HOLD decision generation': [APP+'test_fundamentals.py::test_ratings_follow_the_written_rules',
                                                       APP+'test_combined.py::test_technical_timing_of_a_fundamental_buy',
                                                       APP+'test_combined.py::test_a_bullish_chart_never_overrides_serious_concerns',
                                                       APP+'test_combined.py::test_good_fundamentals_never_rescue_a_failed_intraday_setup'],
    'Integration: technical and fundamental engines work independently': [APP+'test_qa_phase11.py::test_technical_and_fundamental_engines_are_independent',
                                                                         APP+'test_combined.py::test_missing_sides_are_said_not_filled',
                                                                         CR+'test_files.py::test_folder_stands_alone'],
    'Integration: combined dashboard works': [APP+'test_qa_phase11.py::test_the_dashboard_has_the_spec_tabs', APP+'test_research_desk.py::test_routes',
                                             APP+'test_combined.py::test_routes', APP+'test_combined.py::test_view_journal_and_the_chart_reader_path'],
    'Integration: existing features continue functioning': [APP+'test_analyse_gann_wave.py::test_no_trading_or_raw_order_call',
                                                            APP+'test_chart_link.py::test_routes_are_read_only_and_local'],
    'Integration: no broker API connection is introduced': [APP+'test_qa_phase11.py::test_no_new_broker_connection',
                                                           CR+'test_files.py::test_permissions_are_the_minimum',
                                                           CR+'test_coords.py::test_link_reports_a_stopped_app_and_never_leaves_this_pc'],
    'Integration: no order-placement capability is introduced': [APP+'test_qa_phase11.py::test_no_order_placement_anywhere_in_the_code',
                                                                APP+'test_qa_phase11.py::test_the_app_has_no_order_route',
                                                                APP+'test_analyse_gann_wave.py::test_no_trading_or_raw_order_call',
                                                                CR+'test_files.py::test_content_script_never_clicks_or_types'],
}


def exists(ref):
    path, name = ref.split('::')
    text = (ROOT/path).read_text('utf-8')
    if path.endswith('.mjs'):
        return f"test('{name}'" in text
    return re.search(rf'def {re.escape(name)}\(', text) is not None


class TraceabilityMatrix(unittest.TestCase):
    def test_every_checklist_item_points_at_tests_that_exist(self):
        self.assertEqual(len(MATRIX), 29)                                   # 8 trendline, 6 OHLC, 10 fundamental and 5 integration items
        missing = [(item, ref) for item, refs in MATRIX.items() for ref in refs if not exists(ref)]
        self.assertEqual(missing, [])
        self.assertTrue(all(MATRIX.values()))


if __name__ == '__main__':
    unittest.main()
