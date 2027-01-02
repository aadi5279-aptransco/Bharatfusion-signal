@echo off
setlocal
cd /d "%~dp0"
echo BharatSignal Market Insights: set up or update this folder on this PC
echo Folder: %CD%
echo Run it after copying or downloading the folder, and again after each update.
echo.
rem Python 3.11 is preferred; 3.12 to 3.14 also pass the tests. Packages go into .venv in this folder.
set "PY="
for %%v in (3.11 3.12 3.13 3.14) do if not defined PY (py -%%v --version >nul 2>&1 && set "PY=py -%%v")
if defined PY goto found
python -c "import sys; v = sys.version_info[:2]; sys.exit(0 if v >= (3, 11) and v <= (3, 14) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
:found
if not defined PY (
 echo Python 3.11, 3.12, 3.13 or 3.14 was not found. Install Python 3.11, then run this again:
 echo     winget install -e --id Python.Python.3.11
 pause
 exit /b 1
)
for /f "delims=" %%a in ('%PY% --version 2^>^&1') do echo Using %%a
echo [1/6] Closing the app if it is running, so its files can be updated...
%PY% tools\stop_running_app.py
if errorlevel 1 (
 pause
 exit /b 1
)
echo [2/6] Checking the Python environment, .venv...
if not exist .venv\Scripts\python.exe goto makevenv
.venv\Scripts\python.exe -c "import flask, numpy, pandas" >nul 2>&1
if errorlevel 1 goto makevenv
echo The .venv in this folder works on this PC and is kept.
goto packages
:makevenv
echo Making a fresh Python environment, .venv, for this PC...
%PY% -m venv --clear .venv
if errorlevel 1 (
 echo Could not make .venv. Close the app if it is running and run this again.
 pause
 exit /b 1
)
:packages
echo [3/6] Installing or updating the Python packages, 1 to 3 minutes...
.venv\Scripts\python.exe -m pip install --no-cache-dir --disable-pip-version-check -r requirements-insights.txt
if errorlevel 1 (
 echo Trying again with the Windows certificate store...
 .venv\Scripts\python.exe -m pip install --no-cache-dir --disable-pip-version-check --use-feature=truststore -r requirements-insights.txt
 if errorlevel 1 (
  echo The Python packages did not install. Check the internet connection and run this again.
  pause
  exit /b 1
 )
)
echo [4/6] Pointing .env at this folder and the saved data folder...
.venv\Scripts\python.exe tools\point_env_here.py
if errorlevel 1 (
 pause
 exit /b 1
)
echo [5/6] Checking the built web page...
.venv\Scripts\python.exe tools\web_is_current.py
if not errorlevel 1 goto built
where npm >nul 2>&1
if errorlevel 1 goto nonode
echo The web page changed since it was built. Building it with Node.js, about 1 minute...
pushd web
call npm ci --no-audit --no-fund
if errorlevel 1 goto buildfail
call npm run build
if errorlevel 1 goto buildfail
popd
goto built
:buildfail
popd
echo The web page did not build. Check the internet connection and run this again.
pause
exit /b 1
:nonode
if exist web\dist\index.html (
 echo Node.js was not found, so the existing web page is used without rebuilding it.
 echo Newer tabs may be missing from it. Install Node.js LTS and run this again to rebuild:
 echo     winget install -e --id OpenJS.NodeJS.LTS
 goto built
)
echo The web page is not built yet and Node.js was not found. Install Node.js LTS, then run this again:
echo     winget install -e --id OpenJS.NodeJS.LTS
pause
exit /b 1
:built
echo [6/6] Checking Technical Analysis, option cards, strike reading, the expiry tool and its traps, period levels, the Chart Reader link and drawings, paper trades, sector lists, order flow, fundamental report sources, versions, catalysts, conviction, economy and industry, the combined assessment, the Institutional Research desk, the Phase 11 QA checklist, Scanner and AI Dash board, a few seconds...
set "PYTHON_DOTENV_DISABLED=1"
set "CHECKS=insights.tests.test_next_day insights.tests.test_desktop insights.tests.test_holders_and_rules insights.tests.test_expiry_intel insights.tests.test_ready insights.tests.test_technical insights.tests.test_first_in_row insights.tests.test_late_start insights.tests.test_files insights.tests.test_weekly_watch insights.tests.test_start_app insights.tests.test_tools_together insights.tests.test_own_setups insights.tests.test_chart_layers insights.tests.test_screens insights.tests.test_growth_swing insights.tests.test_holidays insights.tests.test_index_desk insights.tests.test_strike_oi insights.tests.test_expiry insights.tests.test_job_lock insights.tests.test_orderflow insights.tests.test_sector_flow insights.tests.test_stock_scanner insights.tests.test_ai_dashboard insights.tests.test_phase4_tabs insights.tests.test_stop_running_app insights.tests.test_levels insights.tests.test_expiry_traps insights.tests.test_chart_link insights.tests.test_drawings insights.tests.test_drawing_patterns insights.tests.test_fundamentals insights.tests.test_fundamental_provenance insights.tests.test_fundamental_phase7 insights.tests.test_fundamental_phase8 insights.tests.test_combined insights.tests.test_research_desk insights.tests.test_qa_phase11 insights.tests.test_opening insights.tests.test_stretch insights.tests.test_stretch_swing insights.tests.test_splits insights.tests.test_actions insights.tests.test_job_lock insights.tests.test_positional insights.tests.test_market_news_filter insights.tests.test_chart_verdict insights.tests.test_preopen insights.tests.test_premarket_rebuild insights.tests.test_buildup insights.tests.test_strong insights.tests.test_entry_check insights.tests.test_stops insights.tests.test_fno_movers"
.venv\Scripts\python.exe -m unittest -q %CHECKS% >nul 2>&1
if errorlevel 1 (
 echo The check found a problem. Details:
 .venv\Scripts\python.exe -m unittest %CHECKS%
 pause
 exit /b 1
)
set "PYTHON_DOTENV_DISABLED="
echo Technical Analysis, option cards, strike reading, the expiry tool, paper trades, sector lists, order flow, Scanner and AI Dash board passed their checks.
echo Index Options, Other tools: Strike reading ^(pick an index, type a strike, blank = ATM, press Analyse strike^) and
echo the Expiry tool: a signal card with a CE and a PE score out of 100, option chain, institutional OI, SMC, Big Move Radar, traps and divergence.
echo F^&O Stocks has the same Expiry tool with the futures build-up radar of every F^&O stock. Its snapshots are kept in %USERPROFILE%\.bharatsignal-insights\expiry.
echo The first version of its checklist lost after costs on NIFTY options; what the six engines of today did is written further down. No order is ever placed.
echo On expiry day the card checks for traps: fake breaks of last week's, yesterday's and the opening range's high/low, stop hunts at the OI walls,
echo a collapsing straddle, a whipsaw, a new high/low on weaker volume and a volume spike that was not followed. A trap on the card's side means NO TRADE.
echo Back-test: the check removed about half of past expiry-day entries ^(they averaged -8.8%% and -13.0%%^), but the rest still lost 5.0%% and 16.4%% per trade.
echo So the Expiry tool now makes no new option buy on expiry day, on any expiry: the back-test went from -1.8%% to -1.0%% per trade, still a loss.
echo An unfollowed volume spike did not help in the back-test, so it is shown but never blocks.
echo Last week's high/low on the Expiry tool now come from last week ^(before, from the week before^), and weeks with a holiday end on their last session.
echo The AI Chart Reader on this PC can read candle dates and period levels from this app while it runs ^(read-only, this PC only^).
echo It also gets zones, trendlines, channels, a pitchfork, Fibonacci and a guide of what to watch, on any minute or hour
echo timeframe ^(1m to 12h, built from Dhan's candles^), 1D, 1W and 1Mo, plus chart patterns and harmonics ^(Gartley, Bat,
echo Butterfly, Crab, AB=CD^) and breakout, retest and failed-breakout alerts on candle closes. Each alert shows what
echo that kind of alert did in the back-test after costs ^(insights\drawing_study.py^). It also builds the higher
echo timeframes ^(for a 5m chart: 15m, 1h and 1D^) at the same moment and says whether their trends agree.
echo Fundamental Analysis: every figure now shows its source, period, the day it was read and whether it is actual,
echo calculated, estimated, an assumption or a rule ^(hover the small number; all are listed under Figures and Sources^).
echo Every report is kept as a version: open an earlier one or see what changed since.
echo Step 7 Catalysts lists the company's NSE filings ^(ex-dates, board meetings, results dates^) and, when no results date
echo is announced, the expected window from its past results dates, marked estimated. Step 5 adds bear, base and bull
echo values; the conclusion shows the conviction ^(HIGH, MEDIUM or LOW^), a written rule that is not back-tested.
echo Steps 1 and 2 now use official figures read once a day: RBI rates, bond yield, rupee and its GDP and inflation
echo projections, the US Fed rate, NSE index valuations and the company's NSE sector, with what moves its industry.
echo A fundamental report can now be combined with the share's Technical Analysis: an investment decision ^(BUY, WAIT,
echo HOLD or SELL, long-term^) and the trading signals, kept apart. The AI Chart Reader shows it on its Company card.
echo New sidebar section INSTITUTIONAL RESEARCH: one company in ten tabs ^(live chart with drawings, trendlines,
echo support and resistance, previous week OHLC, Fibonacci and harmonics, SMC, volume and divergence, fundamental
echo report, valuation, combined assessment^), its report history and comparisons, and a PDF of all ten tabs.
echo Phase 11 quality checks: every item of the QA checklist points at a test that runs here; the report is
echo docs\QA_REPORT_PHASE11.md. No order can be placed: a test scans the code for any order call.
echo The Scanner now reloads the F^&O shares' daily candles by itself once each trading day after 15:45.
echo AI Chart Reader link: 1-hour, 2-hour and 4-hour candles are built from 15-minute ones, so each day has the
echo 15:15 bar that broker charts draw, and the daily candles include today's while the market is open.
echo Intraday and F^&O Stocks: big money and institutional footprints are now read at 09:30 too ^(first look, the first
echo 15 minutes^), so moves that start by 09:40 are not missed. Its trade ^(break of the 09:15-09:30 range, stop at the
echo 09:30 VWAP, target 2R^) made +0.06%% and +0.18%% a trade after costs on the two test periods. 09:40 stays as the second look.
echo New at the top of Intraday and F^&O Stocks: shares 25%% or more above their 20-day average at 09:30 ^(SELL^) or 25%%
echo or more below it ^(BUY^), in at 09:30 and out at the close. Tested on every NSE share trading 10 crore a day:
echo 57%% and 54%% won, +0.65%% and +0.39%% a trade after costs on the two periods ^(profit factor 1.44 and 1.26^). Splits and bonuses are
echo taken out of the average. Not-F^&O SELLs may not be allowed intraday: check with your broker.
echo Live check fixes: the scheduled scans now let the Positional scan and other background checks in between
echo jobs ^(it scanned 0 of 50 shares all session before^); Positional rows checked today stay usable; Track Record
echo settles results again ^(the fee schedule reviewed to 1 Dec 2026 is carried forward and labelled^); Dashboard
echo market news keeps to market stories, and empty tiles are no longer shown.
echo The AI Chart Reader can ask this app which of today's tested lists include a share, for its STRONG BUY,
echo STRONG SELL or NO TRADE verdict ^(read-only, this PC only^).
echo New in Premarket analysis, Intraday and F^&O Stocks: NSE's pre-open order book from 09:08, with the shares that have
echo the most buy or sell orders near the opening price ^(F^&O shares and liquid intraday shares^), then Dhan's order
echo book and the move since the open every 5 minutes after 09:15. A watch list only: it is not back-tested yet.
echo Pre-Market: when the app starts after 09:00 with an old list, the list is rebuilt in the background, so the tabs
echo are saved on time at 09:15 ^(on 22 Dec the rebuild held every tab for over 12 minutes^). The 09:30 live check now
echo waits its turn for Dhan and builds 15-minute candles from the 5-minute ones, so it reaches every listed share.
echo The Pre-Market live setups were back-tested on 2 years of 5-minute candles ^(119 shares, 0.1%% costs^): 12,627
echo setups, 44%% won, -0.04%% a trade, profit factor 0.93. No tested change reached 1.1, so they are now marked
echo watch-only on the tab, with these numbers ^(insights\premarket_live_study.py^).
echo The 25%% list now marks a share within 1%% of its circuit limit DO NOT TRADE, because you may not get in or out, and warns
echo when the limit is within 7%%. The AI Chart Reader says NO TRADE for such a share too.
echo New at the bottom of Swing Trades: the same 25%% rule held for a week. It won 46%% then 40%% of BUY trades and lost
echo 1.74%% a trade in the later year, so it is watch-only: the app records what each listed share does. SELL lists F^&O shares only.
echo Share splits and bonuses are now taken out of the shared price file, so Swing setups, the strong and weak lists and the
echo volume checks no longer show old-price triggers. The next evening build repairs the saved prices by itself and keeps
echo the old file as panel_before_split_fix.npz. NSE's own list of splits, bonuses and demergers is read every evening, so a small
echo bonus ^(1:3, 1:4 or 1:5^) is no longer taken for a fall. Replayed on 289 past splits and bonuses: all 289 came out right.
echo New at the top of Index Options, "Smart money": for NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX and Crude Oil it says
echo whether CALL BUILDUP or PUT BUILDUP is heavy ^(since yesterday and in the last hour^), who is doing it ^(writers or buyers^),
echo which way that leans, the support and resistance where the most puts and calls sit and whether they are being built or
echo cut, and a guide: CE only, PE only, WAIT, or NO TRADE TODAY on expiry day, with entry, stop and target on the index.
echo It was back-tested on NIFTY for three years: right on 57%% of days, then 49%% in the later year, and no way of trading it
echo passed, so it is watch-only and says so ^(insights\expiry\buildup_study.py^). Crude Oil is now read before the F^&O stock scan.
echo The strike reading below it is now back-tested too, and lost: 3.1%% then 3.8%% of the premium a trade after costs, with all
echo ten settings losing in both periods. Its verdict now says Leans CE or PE, watch-only, and
echo No trade today on an expiry day, like the rest of the tab.
echo The AI Chart Reader 0.10.0 shows the same reading on index and crude charts: run its SETUP_CHART_READER.bat too.
echo New on 30 Dec 2026, Index Options: "Seven checks before an entry" at the top: trend, option chain, FII and PRO, price action,
echo volume and futures, India VIX with IV and time decay, and the risk plan, for the call and the put side of six markets.
echo Every entry, target and stop on that tab is now an option price in rupees, and the stop is the smallest that still works: at
echo most 15%% of the option price ^(insights\expiry\stop_study.py^). Tighter stops of 8 to 10%% did worse in the test.
echo Corrected: past option candles from Dhan mix two strikes when the index crosses between them. They are repaired now, and every
echo option back-test was run again: the losses were much smaller than reported, but no option rule made money in both periods.
echo New at the top of F^&O Stocks: "Big movers", the eight shares most likely to make a strong move, with CE or PE, the option price,
echo stop and targets, build-up, footprints and traps. In the test they moved 1.4 to 1.55 times as much as the average F^&O share.
echo Fixed: after a monthly expiry the F^&O build-up compared the new contract with the old one's open interest and was wrong all day.
echo New at the top of Intraday, Swing Trades, Positional and Multibagger: one short list of strong shares, business and trend both
echo checked, each share once. Everything that was there before is a button under it. All four were back-tested and did not beat
echo the average share in the later year, so they are watch-only ^(insights\strong_study.py^).
echo Entry, stop-loss and targets 1 to 3 are now on every new card ^(the first version of 30 Dec showed two targets, and none on
echo Intraday^). When NSE is closed, Index Options opens on Crude Oil while MCX is open.
echo New on 31 Dec 2026, Index Options shows one steady call per index and Crude Oil instead of many changing ones. A call comes only
echo when ten sweep-and-retest conditions are met in order, and then its entry, SL1, SL2 and targets 1 to 3 never change.
echo Prices are read every 30 seconds. When Dhan refuses candles the app waits longer and builds them from its own prices.
echo The older tools of that tab are under "Other tools" at the bottom. The new rule is not proven: on Crude Oil the ten
echo conditions met 8 times in seven weeks and 1 made money, so watch it or paper trade ^(insights\expiry\sweep.py^).
echo The AI Chart Reader 0.11.0 has a Trendline analysis button: run AI_Chart_Reader\SETUP_CHART_READER.bat too.
echo Trading holidays now update by themselves: the app reads NSE's own list once a day, and next year's from 1 December. 2027 is
echo already in. You no longer need to edit insights_holidays.json; days you add there for the running year still count.
echo Crude Oil follows the holiday sessions too: on 1 January the evening session is closed, on most holidays only the morning.
echo In Positional ^(moved from Swing Trades^), "Growing faster": companies with TTM sales growth above their 3-year rate and a TTM net profit that have one of
echo our buy setups now, each once, with entry, stop-loss and targets 1 to 3. The app works the query out from its own company pages;
echo two lines to run it on Chartink yourself are on the list. In the test only Near breakout made money in both periods, on few
echo trades; the other setups lost in the last year, so the list is watch-only ^(insights\growth_swing_study.py^).
echo Every tab now shows only what is needed: one main list, or two, with entry, stop-loss and targets, and one line that says how it
echo did in testing. Every other list is a button under it and opens one at a time, so nothing was removed. Alerts are under the bell
echo at the top. "Scan status" says what was scanned when a list is empty. Most tabs now fit on one or two screens.
echo New on 1 January 2027, Index Options works for the index you pick, Crude Oil included: one plan with entry, SL1, SL2 and
echo targets 1 to 3 that says CONFIRMED only when Strike reading, Smart money, Seven checks and Expiry tool all agree in a
echo movement time of that index. On past NIFTY options that rule made +4.6%% and +9.5%% a trade in the two test periods, on 47 and 27
echo trades: a lead, not proof ^(insights\expiry\agree_study.py^). On the other indices and Crude Oil it could not be tested.
echo The movement times were measured on 5-minute candles ^(insights\expiry\timing_study.py^): the indices 09:15 to 10:45 and from 14:45,
echo Crude Oil 14:00 to 15:00 and 18:30 to 22:30. No call is given in the quiet hours, when an option mostly loses time value.
echo Candle and Renko charts open and close under the plan, with buy and sell zones, Smart Money Concepts and traps.
echo New in Swing Trades: your "Inside candle" and "9-21 EMA pullback". New in Positional: your "Bollinger squeeze". All three lost money on
echo past data, as written and with the best of 1,296 repairs, so they are watch-only ^(insights\own_setups_study.py^).
echo The plan also says in plain words why each tool agrees, is against it or does not back it yet, and what to do now.
echo Messages under the bell for an index come only when that plan is confirmed on the same side. An entry with a stop closer than 8%% of the
echo option price is not taken: ordinary swings reach it, and such trades lost in the test. The first page opens faster after a start.
echo What you click, and the live index readings, no longer wait behind the background scans at Dhan: a report that took up to 137
echo seconds during a scan now takes about 15. Big Move Radar sends one message a share and direction a day.
echo On the Dashboard, green and red arrows beside the FII, DII, Pro and Retail numbers say whether each trade gains when NIFTY rises or
echo falls. They explain the day that is over: for the next day they were right about half the time on 739 past days.
echo New first button in Swing Trades, "Weekly watchlist": Super Trend, EMA 34 band and MACD, up to ten shares with entry, SL1, SL2 and
echo targets 1 to 3. The app makes it on Saturday or Sunday when it is open, else at the next start, and sends a message under the bell. The
echo best of 2,448 versions made +0.5%% and +0.6%% a trade in the two test periods, on 105 and 79 trades: close to break-even and maybe
echo luck, so it is watch-only ^(insights\weekly_watch_study.py^). On Index Options the tools are now above the charts.
echo To open the app from now on, double-click START.bat: nothing to type and no black window that stays open. It opens the page when the
echo app is ready, and only the page when the app is already running. To stop the app press Exit at the top of its page.
echo START_INSIGHTS.bat still works, with its window. The old desktop scanner is now START_OLD_SCANNER.bat.
echo Index Options: the prices of an open call have their own line to Dhan now.
echo A slow candle request no longer holds them up, and the whole app asks
echo more slowly for a while when Dhan says "too many requests".
echo While a call is open its price is read every 10 seconds, not every 30.
echo Paper trades: a trade ends at 15:15 ^(Crude Oil: 15 minutes before its market closes^) even when the app was closed then, at the price of
echo that time. A finished trade leaves the table at once and goes behind the button "Past paper trades", so you can start a new one.
echo Every tab is ready before you open it: its lists and the tools and charts of all indices and Crude Oil are made in the background, about
echo two minutes after the start, and then kept fresh. A clicked chart no longer waits behind the scans. Keep the app open in market hours.
echo The Expiry tool follows your guide now: six engines give CE and PE a score out of 100, a core signal in six steps, the market regime with
echo breadth, the best strike by quality, traps, your own loss limits, a timeline, a replay of the last twenty days and the best three. It is
echo connected with F^&O Stocks: every big mover shows its score and opens in the tool. Back-test on NIFTY options ^(insights\expiry\intel_study.py^):
echo the guide alone lost 2.1%% a trade to November 2025 and made 3.8%% in the year after, so an index also needs the plan at the top to
echo confirm it: +5.3%% and +6.8%% on few trades. On expiry days it lost 3.6%% and 13.3%%: no option is bought then. Paper trade it first.
echo Fundamental Analysis has a Hold check: is it a good business, does it grow, is the price reasonable, and who holds the share. Mutual funds are
echo split into index funds ^(they hold what an index contains^) and funds whose manager chose it. In a test on 500 shares the managers' choice did no
echo better than the rest, so a fund holding is never counted as a reason to hold. The fund files are read once a month in the background.
echo Swing Trades, Positional and Multibagger start with your own rules. Swing: growing sales, strong share in a base, SL at most 8%%, trailed SL.
echo Investing: growing, not cyclical, not popular, low debt, high ROE for 10 years, cash above 80%% of profit, P/E under 30. Both are watch only:
echo the swing rules made 1.0%% a trade to November 2025 and lost 2.1%% in the year after. The earlier lists are buttons below them.
echo Desktop notifications: the app shows its calls, closed paper trades, swing rules and the Dhan token's end as Windows notifications, also with
echo the browser closed. Click the bell at the top right to choose what is shown or to switch them off.
echo The tab Pre-Market 8 AM is now called Premarket analysis. It shows what NIFTY and SENSEX can do in the next session: direction call, likely opening,
echo usual range, levels, trendlines, three scenarios and 21 analyses. It is made whenever the app is open from 15:40 to 9:00, also at night and at
echo weekends. In the test the call of the morning was right on 62%% of days ^(a guess: 49%%^), the call from the close alone was no better than a guess.
echo The list of shares near a breakout now reads all 220 shares from the evening price table, in seconds, also when Dhan refuses requests.
echo The weekend list of Swing Trades is made from Friday's close to the next open, not only on Saturday and Sunday.
echo.
echo Paper trades are kept in %USERPROFILE%\.bharatsignal-insights\technical\paper_options.json and survive this setup.
echo.
echo SETUP COMPLETE.
choice /c YN /n /m "Start the app now? Press Y or N: "
if errorlevel 2 goto done
start "" "%~dp0START.bat"
:done
endlocal
