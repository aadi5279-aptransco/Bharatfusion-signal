"""Each tab shows one main list; everything else is a button under it (the user, 31 Dec 2026). Nothing may get lost on the
way: every tab has a page, every list can still be opened, and a list that lost money still says so on the screen."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]/'web'/'src'
MAIN = (SRC/'main.js').read_text('utf-8')
PAGES = MAIN[MAIN.index(' const PAGES={'):MAIN.index(' const page=()=>')]


def page(tab):
    start = PAGES.index("  '"+tab+"':()=>")
    following = re.search(r"\n  '[^']+':\(\)=>", PAGES[start+3:])
    return PAGES[start:start+3+following.start()] if following else PAGES[start:]


class ScreenTests(unittest.TestCase):
    def test_every_tab_has_a_page(self):
        routes = re.findall(r"'([^']+)':'[a-z-]+'", MAIN[MAIN.index('const route={'):MAIN.index('async function api(')])
        self.assertEqual(18, len(routes))
        for tab in routes:
            self.assertTrue(page(tab), tab)

    def test_no_list_was_lost(self):
        lists = {
            'Dashboard': ['Dashboard'],
            'Premarket analysis': ['NextDay', 'PreOpenImbalance', 'PremarketWatch', 'PremarketFollowthrough'],
            'Intraday': ['StrongStocks', 'Stretch0930', 'OpeningTop5', 'PreOpenImbalance', 'SectorFlow', 'IntradaySignals', 'smart()', 'evidence()', 'scan()'],
            'BTST': ['GapFinder', 'BTSTClosingStrength', 'Signals', 'evidence()', 'scan()'],
            'Swing Trades': ['MyRules', 'StrongStocks', 'WeeklyWatch', "setup:'inside'", "setup:'pullback'", 'TripleEma', 'SwingSetups', 'StretchSwing', 'SwingOpportunityFinder', 'SwingGuideLayer', 'SwingTrades', 'smart()', 'scan()'],
            'Positional': ['MyRules', 'StrongStocks', 'GrowthSwing', "setup:'squeeze'", 'PositionalPanel', 'ScorecardShortlist', 'smart()'],
            'Multibagger': ['MyRules', 'StrongStocks', 'QGLPPanel', 'ScorecardShortlist', 'MultibaggerResearch', 'smart()'],
            'Index Options': ['IndexDesk', 'StrikeOI', 'Buildup', 'EntryCheck', 'Expiry', 'OptionRetest', 'IndexPremium', 'IndexOrderFlowPanel'],
            'F&O Stocks': ['OpenPaper', 'FnoMovers', 'FnoPaper', 'Expiry', 'Stretch0930', 'OpeningTop5', 'PreOpenImbalance', 'OptionRetest', 'PaperOpportunities', 'smart()', 'oi()', 'scan()'],
            'FII Stock Deals': ['FIIHoldingsPanel', 'FIIStockDealsPanel'],
        }
        for tab, parts in lists.items():
            for part in parts:
                self.assertIn(part, page(tab), f'{part} is no longer on {tab}')

    def test_only_the_main_lists_are_on_the_screen(self):
        """Before the first button of a tab there are at most two lists, and none of the long ones."""
        for tab in ('Intraday', 'BTST', 'Swing Trades', 'Positional', 'Multibagger', 'F&O Stocks', 'Premarket analysis'):
            text = page(tab)
            shown = [x for x in re.findall(r'e\(([A-Z]\w+)', text[:text.index('e(Tools')]) if x != 'React']
            self.assertLessEqual(len(shown), 2, (tab, shown))
            self.assertNotIn('SmartMoneyPanel', shown)

    def test_the_users_own_rules_lead_three_tabs_and_the_hold_check_the_report(self):
        for tab, key in (('Swing Trades', 'swing'), ('Positional', 'positional'), ('Multibagger', 'multibagger')):
            text = page(tab)
            self.assertIn("e(MyRules,{tab:'%s'})" % key, text[:text.index('e(Tools')])
        report = (SRC/'fundamental.jsx').read_text('utf-8')
        self.assertLess(report.index('<HoldCheck'), report.index('<Combined symbol={r.symbol}'))

    def test_desktop_notifications_are_chosen_in_the_bell_and_come_once(self):
        bell = (SRC/'event_center.js').read_text('utf-8')
        self.assertIn('e(DesktopChoice', bell)
        self.assertIn("if(!own&&desktop&&'Notification' in window", bell)                     # the browser sends none when Windows does
        self.assertIn('else if(!d.alerts.length){setOpen(false);setToasts([]);}', bell)        # all read: the panel closes until something new comes
        self.assertIn("get('tab')", MAIN)                                                     # a click on one opens its tab

    def test_every_tool_of_index_options_follows_the_chosen_index(self):
        tools = page('Index Options')
        self.assertEqual(tools.count("n=>"), 7)
        self.assertNotIn('()=>e(StrikeOI', tools)
        desk = (SRC/'index_desk.jsx').read_text('utf-8')
        self.assertTrue(desk.index('<Plan p=') < desk.index('Tools for {') < desk.index('<DeskCharts '), 'the tools are above the charts (the user, 1 January 2027)')
        self.assertIn('{open[1](name)}', desk)
        self.assertIn('<Plan p={row.together} ch={ch}/>', desk)
        self.assertIn('<DeskCharts symbol=', desk)
        charts = (SRC/'desk_charts.jsx').read_text('utf-8')
        self.assertIn('{open.candle&&', charts)                    # a closed chart is not drawn, so it asks for no candles
        self.assertIn('{open.renko&&', charts)

    def test_warnings_stay_on_every_tab(self):
        frame = MAIN[MAIN.index("e('main',{className:'content'},\n    health.token"):]
        for words in ('Dhan token expired', 'holiday list is not here yet', 'cash square-off', 'RISK', 'dataProblem'):
            self.assertIn(words, frame)
        self.assertIn('No orders are placed.', MAIN)

    def test_every_strategy_shows_its_test_result(self):
        for name in ('strong_stocks', 'growth_swing', 'fno_movers', 'preopen_imbalance', 'gap_finder', 'opening_top5', 'stretch_0930', 'stretch_swing',
                     'swing_setups', 'triple_ema', 'option_retest', 'smart_money', 'participant_trend', 'my_rules', 'hold_check', 'next_day'):
            self.assertIn('<Tested line=', (SRC/(name+'.jsx')).read_text('utf-8'), name)
        smart = (SRC/'smart_money.jsx').read_text('utf-8')
        self.assertIn('list.lost?lastSentence(list.tested):firstSentence(list.tested)', smart)

    def test_an_open_paper_trade_stays_in_sight(self):
        paper = (SRC/'paper_trades.jsx').read_text('utf-8')
        self.assertIn('export function OpenPaper()', paper)
        self.assertIn("new Event('paper-changed')", paper)
        self.assertLess(page('F&O Stocks').index('OpenPaper'), page('F&O Stocks').index('e(Tools'))

    def test_a_finished_paper_trade_leaves_the_screen_free_for_the_next(self):
        paper = (SRC/'paper_trades.jsx').read_text('utf-8')
        self.assertIn('Ready for a new trade.', paper)
        self.assertIn('{past&&done.length>0&&', paper)                                         # the past trades are behind their button
        self.assertIn('Past paper trades (', paper)
        for name in ('expiry', 'strike_oi'):
            self.assertIn('{...book,closed:[],recent:null}', (SRC/(name+'.jsx')).read_text('utf-8'), name)

    def test_a_printed_report_holds_its_closed_parts(self):
        self.assertIn("addEventListener('beforeprint',all)", MAIN)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is not on this PC')
    def test_the_one_line_result(self):
        lost = 'First appearances beat the average share by +0.42% (range -0.66 to 1.5). Traded with a stop: -1.78% a trade. That lost money in both periods, so treat it as a watchlist.'
        script = ("import {firstSentence as f,lastSentence as l} from './format.js';"
                  "const t=JSON.parse(process.argv[1]);console.log(JSON.stringify([f(t),l(t),f(''),l(undefined),f('no stop at the end')]))")
        out = subprocess.run([shutil.which('node'), '--input-type=module', '-e', script, json.dumps(lost)], cwd=SRC, capture_output=True, text=True,
                             encoding='utf-8', timeout=60)
        self.assertEqual('', out.stderr)
        self.assertEqual(['First appearances beat the average share by +0.42% (range -0.66 to 1.5).',
                          'That lost money in both periods, so treat it as a watchlist.', 'not yet.', 'not yet.', 'no stop at the end'], json.loads(out.stdout))


if __name__ == '__main__':
    unittest.main()
