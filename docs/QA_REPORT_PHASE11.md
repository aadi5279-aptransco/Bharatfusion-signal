# QA report · Phase 11

AI Institutional Chart Reader (Chrome/Edge extension and local engine) and the INSTITUTIONAL RESEARCH work in the
BharatSignal app. Continuation spec, Module 4 "Quality assurance and testing". Run on 19 Dec 2026.

## Result

| Suite | Tests | Result |
|---|---|---|
| BharatSignal app (`python -m unittest discover -s insights/tests -t .`) | 1,299 | all passed (6 skipped by design) |
| AI Chart Reader, with the real-browser extension test (`AI_Chart_Reader\RUN_FULL_TEST.bat`) | 125 | all passed |
| Extension JavaScript (`node --test AI_Chart_Reader/tests/js/`) | 9 | all passed |
| Checks run by `SETUP_ON_THIS_PC.bat` on install | the drawing, levels, fundamentals, combined, research-desk and Phase 11 QA modules | all passed at the last install |

Every item of the checklist is covered by at least one test that exists and runs; the matrix below is itself a test
(`insights/tests/test_qa_phase11.py › test_every_checklist_item_points_at_tests_that_exist`), so it fails if a listed
test is renamed or removed.

## What Phase 11 found and fixed

1. **The on-chart drawings could stay hidden on a busy PC** (Chart Reader, since Phase 5). Before each picture the
   extension hides its drawings and waited for two screen frames *or* 120 ms, whichever came first. Under load the 120 ms
   won, the picture caught the drawings, and the clean screen never matched it again. The browser test failed twice,
   only when it ran right after the app suite. Fix in 0.8.1: always wait for two painted frames (1 s safety cap). The
   same full sequence then passed.
2. **A fundamental report was made for the NIFTY index.** The statements source has a page for the index itself
   (no profit and loss, no peers), and the engine treated it as a company (a HOLD with no quality score). Fix: indices
   and commodities are refused before any page is read, and any page without company statements is refused with a
   plain message; the dashboard then shows the index's technical tabs and says why the fundamental tabs are empty.
   Test: `test_an_index_or_a_page_without_statements_gets_no_fundamental_report`.
3. Test-only corrections while writing the checks (no code change): a Piotroski case and the item count.

## Traceability matrix (29 checklist items)

| # | Checklist item | Checked by | Found |
|---|---|---|---|
| 1 | **Trendline** · ascending trendline recognition | `test_drawings.py › test_rising_channel_is_found_with_its_slope` | yes |
| 2 | **Trendline** · descending trendline recognition | `test_qa_phase11.py › test_descending_trendline_and_falling_channel` | yes |
| 3 | **Trendline** · horizontal support/resistance | `test_drawings.py › test_range_gives_resistance_and_support`<br>`test_drawings.py › test_a_level_crossed_again_and_again_is_not_a_zone`<br>`test_standalone.py › test_zones_trendline_fibonacci_and_guide` | yes |
| 4 | **Trendline** · parallel channels | `test_drawings.py › test_rising_channel_is_found_with_its_slope`<br>`test_qa_phase11.py › test_descending_trendline_and_falling_channel` | yes |
| 5 | **Trendline** · breakout confirmation | `test_drawings.py › test_a_close_breaks_it_and_a_wick_does_not`<br>`test_drawing_patterns.py › test_a_wick_or_a_tiny_close_is_not_a_breakout` | yes |
| 6 | **Trendline** · false breakout | `test_drawing_patterns.py › test_failed_breakout_and_rearm`<br>`test_drawings.py › test_a_failed_break_is_not_drawn`<br>`test_signals.py › test_bull_trap_and_sweep` | yes |
| 7 | **Trendline** · trendline retest | `test_drawing_patterns.py › test_breakout_then_retest`<br>`test_drawing_patterns.py › test_sloped_level_and_downside` | yes |
| 8 | **Trendline** · chart zoom and scroll alignment | `test_extension_browser.py › test_drawings_on_the_chart`<br>`test_coords.py › test_lines_zones_and_fibonacci_land_on_their_prices`<br>`overlay.test.mjs › drawings are shown only while the screen matches their picture` | yes |
| 9 | **OHLC** · previous week high/low/open/close | `test_levels.py › test_midweek_takes_last_complete_week` | yes |
| 10 | **OHLC** · previous day OHLC | `test_levels.py › test_previous_and_current_day_during_the_session` | yes |
| 11 | **OHLC** · previous month OHLC | `test_levels.py › test_month_and_quarter`<br>`test_levels.py › test_data_starting_inside_the_quarter` | yes |
| 12 | **OHLC** · holiday handling | `test_levels.py › test_good_friday_week_is_complete_on_thursday_evening`<br>`test_levels.py › test_before_the_open_and_on_a_holiday` | yes |
| 13 | **OHLC** · incomplete candle handling | `test_levels.py › test_friday_evening_before_dhan_publishes_the_day`<br>`test_drawings.py › test_the_forming_price_moves_only_the_guide`<br>`test_signals.py › test_no_check_looks_ahead` | yes |
| 14 | **OHLC** · week boundary updates | `test_levels.py › test_saturday_takes_the_week_just_finished`<br>`test_levels.py › test_budget_sunday_session_belongs_to_its_week`<br>`test_levels.py › test_crude_oil_week_ends_at_the_mcx_close`<br>`test_qa_phase11.py › test_monday_before_the_open_and_during_the_new_week` | yes |
| 15 | **Fundamental** · historical return calculation | `test_qa_phase11.py › test_period_returns_and_their_cagr`<br>`test_fundamentals.py › test_too_short_a_history_gives_no_return`<br>`test_fundamentals.py › test_a_split_is_adjusted_and_reported` | yes |
| 16 | **Fundamental** · CAGR calculation | `test_qa_phase11.py › test_cagr`<br>`test_fundamentals.py › test_growth_returns_and_debt` | yes |
| 17 | **Fundamental** · industry benchmark comparison | `test_fundamentals.py › test_the_industry_is_the_average_of_the_peers`<br>`test_qa_phase11.py › test_industry_benchmark_is_the_mean_of_the_peers`<br>`test_fundamental_phase8.py › test_steps_1_and_2_carry_the_sourced_figures` | yes |
| 18 | **Fundamental** · competitor comparison | `test_qa_phase11.py › test_competitor_rank_and_share`<br>`test_fundamental_provenance.py › test_blocks_point_at_listed_figures_and_tables_say_where_columns_come_from` | yes |
| 19 | **Fundamental** · financial ratios | `test_fundamentals.py › test_numbers_read_as_published`<br>`test_qa_phase11.py › test_piotroski_counts_its_eight_signals`<br>`test_fundamentals.py › test_growth_returns_and_debt` | yes |
| 20 | **Fundamental** · DCF calculation | `test_qa_phase11.py › test_dcf_matches_a_hand_calculation`<br>`test_fundamentals.py › test_the_dcf_and_its_reverse_agree`<br>`test_fundamentals.py › test_a_bank_is_valued_on_book_value_not_cash_flow` | yes |
| 21 | **Fundamental** · valuation scenarios | `test_fundamental_phase7.py › test_bear_base_bull`<br>`test_fundamental_phase7.py › test_a_bank_moves_its_return_on_equity` | yes |
| 22 | **Fundamental** · missing data handling | `test_qa_phase11.py › test_an_index_or_a_page_without_statements_gets_no_fundamental_report`<br>`test_fundamental_provenance.py › test_a_figure_that_cannot_be_worked_out_is_listed_as_missing`<br>`test_fundamentals.py › test_a_missing_pillar_is_left_out_not_counted_as_zero`<br>`test_fundamental_phase7.py › test_nothing_is_shown_in_place_of_an_unreachable_exchange`<br>`test_fundamental_phase8.py › test_a_source_that_does_not_answer_is_said_and_an_earlier_figure_keeps_its_date`<br>`test_combined.py › test_missing_sides_are_said_not_filled` | yes |
| 23 | **Fundamental** · source attribution | `test_fundamental_provenance.py › test_every_number_of_the_text_comes_from_the_ledger`<br>`test_fundamental_provenance.py › test_every_figure_has_source_period_date_and_type` | yes |
| 24 | **Fundamental** · BUY/SELL/HOLD decision generation | `test_fundamentals.py › test_ratings_follow_the_written_rules`<br>`test_combined.py › test_technical_timing_of_a_fundamental_buy`<br>`test_combined.py › test_a_bullish_chart_never_overrides_serious_concerns`<br>`test_combined.py › test_good_fundamentals_never_rescue_a_failed_intraday_setup` | yes |
| 25 | **Integration** · technical and fundamental engines work independently | `test_qa_phase11.py › test_technical_and_fundamental_engines_are_independent`<br>`test_combined.py › test_missing_sides_are_said_not_filled`<br>`test_files.py › test_folder_stands_alone` | yes |
| 26 | **Integration** · combined dashboard works | `test_qa_phase11.py › test_the_dashboard_has_the_spec_tabs`<br>`test_research_desk.py › test_routes`<br>`test_combined.py › test_routes`<br>`test_combined.py › test_view_journal_and_the_chart_reader_path` | yes |
| 27 | **Integration** · existing features continue functioning | `test_analyse_gann_wave.py › test_no_trading_or_raw_order_call`<br>`test_chart_link.py › test_routes_are_read_only_and_local` | yes |
| 28 | **Integration** · no broker API connection is introduced | `test_qa_phase11.py › test_no_new_broker_connection`<br>`test_files.py › test_permissions_are_the_minimum`<br>`test_coords.py › test_link_reports_a_stopped_app_and_never_leaves_this_pc` | yes |
| 29 | **Integration** · no order-placement capability is introduced | `test_qa_phase11.py › test_no_order_placement_anywhere_in_the_code`<br>`test_qa_phase11.py › test_the_app_has_no_order_route`<br>`test_analyse_gann_wave.py › test_no_trading_or_raw_order_call`<br>`test_files.py › test_content_script_never_clicks_or_types` | yes |


## Live checks (test copy of the app on this PC, Dhan connected, data folder backed up and restored exactly)

- INSTITUTIONAL RESEARCH, **HDFC Bank**: chart, drawings, levels, technical, fundamental and combined all loaded in
  18 to 36 s; every one of the ten tabs had content and no page error.
- **NIFTY** (an index): the seven technical tabs loaded; Fundamental and Valuation say it is an index, the combined tab
  waits for both sides. No page error.
- **PDF export** in a headless Edge (Playwright `page.pdf`): all ten tabs present, each from a new page; the sidebar,
  search and tab buttons hidden; 51 pages for HDFC Bank (most of it the fundamental report and its figure sources).
- Earlier phases' live checks (TCS, HDFC Bank, the RBI, Fed and NSE sources, NSE filings) are in each phase's report.

## Security and safety checks

- **No order placement anywhere**: a test walks every Python file of the app and the Chart Reader engine for any Dhan
  order call (place, modify, cancel, slice, forever, convert, kill switch, exit all) and finds none; the extension's
  content script has no `.click()`, `dispatchEvent(` or `.submit()`; the app's only routes that mention order or trade
  are the read-only order-flow page and closing a *simulated* paper trade, pinned exactly by a test.
- **No new broker connection**: the fundamental, combined, research and study modules and the Chart Reader engine
  import neither the Dhan SDK nor the broker adapter and call no broker host; the economy reader only reads RBI's and
  the Federal Reserve's public sites (allow-list tested); Dhan candles still come only through the existing read-only
  data layer.
- **The engines stand apart**: the technical engine imports nothing from the fundamental engine and the reverse; the
  Chart Reader engine imports nothing from the app (tested); the combined assessment reads both through the service.
- **Local only**: the Chart Reader's link to the app accepts only an address on this PC, the app's chart-link routes
  answer only local requests, the extension keeps the minimum permissions (tested).
- **No secrets in the repository**: all 648 tracked text files scanned for access tokens, personal e-mail addresses and
  PC paths: none; `.env` is not tracked.

## Back-test record (after costs, rules fixed before each run)

| What | Data | Earlier period (2024-25) | Later period (Dec 2025 - Dec 2026) | Shown as |
|---|---|---|---|---|
| Drawing alerts (app: zones, lines, channels, pitchfork, Fibonacci, patterns, harmonics) | 15 min, 129 instruments | 682,734 trades, -0.076% a trade, PF 0.75 | 364,019 trades, -0.081%, PF 0.72 | watch-only |
| Picture zone alerts (extension, standalone) | 15 min, 129 instruments | 155,035 trades, -0.080%, PF 0.72 | 82,288 trades, -0.085%, PF 0.69 | watch-only |
| Trap and trend-change checks (extension) | 15 min | every check lost, PF 0.56 to 0.84 | PF 0.56 to 0.77 | watch-only |
| Avoiding breakouts after an opposing trap or trend check | 15 min | did not help (kept -0.083% against avoided -0.072%) | did not help | not used as a filter |
| Bear trap, bought, held up to 10 days | daily | 1,088 trades, +0.40%, PF 1.20 | 780 trades, +0.10%, PF 1.04 | passed; small edge that faded |
| Sweep of the lows, bought, held up to 10 days | daily | 793 trades, +0.29%, PF 1.15 | 545 trades, 0.00%, PF 1.00 | passed; flat on the later year |
| Buying on any day with the same rules (baseline) | daily | -0.11% a trade | -0.23% a trade | baseline |
| Technical Analysis swing plans | daily | -0.84% a trade (11,303 trades) | -0.51% (11,456) | watch-only |
| Technical Analysis positional plans | weekly | -0.70% a trade (4,733 trades) | -0.07% (4,642) | watch-only |
| Fundamental ratings, conviction, combined decision | - | not back-tested: past statements as known at the time are not available | - | journalled to check later |

## Known limitations

- No rule here predicts the market. Every signal that did not make money after costs is shown as watch-only with its
  numbers; the two daily checks that passed have a small edge that weakened on the later year.
- The fundamental ratings and the combined decision are written rules, not back-tested; every report and assessment is
  kept so they can be checked against the price later.
- Governance checks from published data are limited to promoter selling; auditor remarks, related-party deals and
  litigation need the filings or the AI write-up.
- The extension's standalone mode reads prices from the screenshot (within one pixel of the scale) and has no candle
  dates; period levels, higher timeframes and the Company card need the app.
- The first technical analysis of a share takes 10 to 40 s; a new company's fundamental report reads one company page
  (one every 20 s at most).

## How to run the checks again

1. App: in the BharatSignal folder, `.venv\Scripts\python.exe -m unittest discover -s insights/tests -t .`
2. Chart Reader: run `AI_Chart_Reader\RUN_FULL_TEST.bat` (it adds the real-browser extension test).
3. The QA checklist alone: `.venv\Scripts\python.exe -m unittest insights.tests.test_qa_phase11`
