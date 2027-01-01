# BharatSignal Fusion — Market Insights (additive research edition)

**Status:** Locally runnable Flask + React research UI, **not** an OpenAlgo code fork. All original Tkinter files remain intact; use `START.bat` for the new web UI (`START_INSIGHTS.bat` does the same with a console window) or `START_OLD_SCANNER.bat` for the legacy desktop UI. No OpenAlgo source was copied. Vendored Kronos files retain their upstream attribution/license.

## First-time Windows setup

**Moving the app to another PC:** copy this folder and the saved data folder `%USERPROFILE%\.bharatsignal-insights` with a pen drive, then on the new PC paste both folders side by side (for example into `D:\`) and double-click `SETUP_ON_THIS_PC.bat`. It uses Python 3.11 to 3.14, makes a fresh `.venv`, and points `.env` at the calendar files and at a `.bharatsignal-insights` folder next to the app folder (`BHARATSIGNAL_INSIGHTS_HOME`), so nothing needs to go on drive C; see `INSTALL_FROM_PEN_DRIVE.pdf`. To download from GitHub instead, follow `INSTALL_ON_ANOTHER_PC.pdf`.

1. Install **Python 3.11** and **Node.js LTS**. Unzip the delivered archive into a new folder (do not overwrite your original installation).
2. Run `INSTALL_INSIGHTS.bat`. This creates `.venv`, installs the official `dhanhq` library, builds React locally, and runs the old and new test suites. Internet access is required for initial package installation.
3. Open `.env` (created from `.env.example`) and set `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Do **not** paste these into GitHub. `.env` is intentionally gitignored. Note that a plain `.env` file is **not encrypted at rest**: restrict Windows user permissions and use OS credential storage if encrypted secret persistence is required. Credentials are never exposed to React.
4. Trading holidays need no work: the app reads NSE's own list once a day, and the next year's from 1 December (`insights/holidays.py`, saved in `nse_holidays.json` in the app's data folder). `INSIGHTS_HOLIDAY_FILE` is optional: a file with this year's `year` and `holidays` adds days, and its `special_sessions` map reviewed weekend sessions to FULL or SHORT.
5. For relative-strength intraday scans, verify and edit `insights_sector_map.example.json`, then set `INSIGHTS_SECTOR_MAP_FILE` in `.env` to its full path. Only symbols represented in the official Dhan instrument master are scanned.
6. Optional: provide **licensed, dated** delivery data for BTST via `INSIGHTS_LICENSED_DELIVERY_FILE` referencing JSON of the form `{"date":"YYYY-MM-DD","values":{"SYMBOL":48.2}}`; also needs 20 prior completed sessions' matched-time intraday volume, obtained from Dhan. No delivery data is scraped.
7. Double-click `START.bat`: it starts the app without a window and opens **http://127.0.0.1:8765**. Stop it with Exit on the page. The Flask API binds only to `127.0.0.1`.

The UI polls `/api/v1` for cached results. Scheduled scans run at/after **09:20**, **10:00**, **15:00** IST, plus dashboard refresh on five-minute clock boundaries, only within configured trading sessions. Scans may finish late if Dhan is slow; no jobs overlap. The UI shows last refresh and unavailable states. Automatic scan operation requires a running PC with internet and valid Dhan entitlements.

## Tabs

- **Dashboard:** NIFTY/SENSEX rule score: EMA20/50/200, ADX, VWAP and 20-candle structure. India VIX and FII/DII are explicitly unavailable unless separately licensed. Sector change and strength relative to NIFTY, computed from Dhan sector-index candles.
- **Analyse:** Search by exact Dhan-mapped symbol, or `NIFTY 25000 CE`. Select expiry (optional). PCR, max pain, OI support/resistance, OI changes and strike OI chart derive from the licensed Dhan option-chain response. Crude Oil, the Renko chart and the open-interest chart are described below. Historical IV percentile is unavailable without stored IV history. Option premium plan is a **research scenario**, with quote-age warnings.
- **Intraday:** Scheduled at 10:00 IST, 5-minute ORB + VWAP + relative volume + ADX + NIFTY and sector strength. Requires sector map and completed candles. Outputs underlying cash entry, stop, T1, T2. Backtest unvalidated means **research only**.
- **BTST:** Gap-up finder at 14:50 IST (below). The strict scan is scheduled at 15:00 IST. No signal if licensed delivery %, prior 20-session matched-time 15:00 volume, or sector history is absent.
- **Index Options:** NIFTY, BANKNIFTY, SENSEX CE/PE determined from index direction and OI. Premium levels are hypothetical until premium history and freshness are validated; expiry-day/high-IV warnings are shown. NSE and BSE indices require correctly mapped Dhan security IDs and segments.
- **F&O Stocks:** Futures price/OI buildup and real option-chain premium scenario; blocks if futures OI is missing. **No invented option premium**.
- **Track Record:** Immutable SQLite signal observations with separate observed T1/SL/expiry statuses. A bar touching both SL and T1 is counted as SL (conservative). Not executed fills. The observed win rate does not claim trading profitability.

## Layers added on 13 December 2026

These sit beside the existing strategies. They add a note or a section and never change another strategy's signals, scores, entries or stops.

### Bull traps, bear traps and key levels

- **Where:** AI Dash board → Stock Research, on every timeframe, with two on/off boxes. Setups in the other tabs show the same evidence as a short "Caution" or "Supports" note.
- **Bull trap:** price breaks above a confirmed swing high by at least 0.15 ATR, then closes back below it within three candles. A bear trap is the opposite at a swing low. The mark sits on the candle that confirmed it and never moves.
- **Key levels:** prices where the market turned at least twice. "Strong" needs three turns and a strength of 60 or more.
- **How useful:** weak. Over 34,907 daily traps on 922 shares, price was higher five sessions after a bull trap 45% of the time, against 48% on any day. Bear traps have not been dependable since December 2025. Price turned at strong lines about as often as at any other price the same distance away.
- **Code and tests:** `insights/ai_dashboard/traps.py`, `insights/tests/test_traps_levels.py`.

### Gap-up finder

- **Where:** BTST tab. The list appears at about 2:50 PM. The app must be running from noon; if it starts later but before 2:35 PM, it compares only the best 60 candidates in full.
- **Evening update:** from 6 PM, or at the next start, the app refreshes daily prices and records the day's ten biggest gainers and how the last list opened.
- **How it was chosen:** seven methods were compared on October 2024 to November 2025. None clearly made money after costs of 0.36% a trade, so the one that found the most gap-ups was frozen as a watchlist. It was then tested once on December 2025 to 12 November 2026.
- **Result on the 234 unseen days:** 16.0% of listed shares opened 2% or more higher (all liquid shares: 4.3%), 9.1% opened 2% or more lower, and the average trade lost 0.05% after costs. Simply taking the five biggest gainers did almost as well.
- **Limits:** the study covers shares in Dhan's list today, so companies that were delisted are missing. Results, news and orders announced after the close cannot be seen at 2:50 PM. Shares listed for less than about six months are not ranked. The unseen period is now used; a new idea needs new days.
- **Repeat the study:** prices, the frozen model and results are in `%USERPROFILE%\.bharatsignal-insights\research\gap_study`.
- **Code and tests:** `insights/gap_finder.py`, `insights/gap_rule.py`, `insights/gap_study.py`, `insights/tests/test_gap_finder.py`, `insights/tests/test_gap_study.py`, `tests/browser_gap_layers.py`.

## Breakout and retest option signals, added on 14 December 2026

They are at the top of **Index Options** (with **Crude Oil**) and **F&O Stocks**. They have their own files and threads. The older option strategies stay below and keep their rules.

- **Order of events:** price closes beyond support or resistance, comes back to it, holds, and a 15-minute candle closes in the breakout's direction. Only then a signal names the at-the-money CE or PE with its price, stop and two targets.
- **Trap check:** a breakout that closes back inside within three candles is listed as a trap. The other side is traded only after its own retest.
- **Levels:** previous day, five days, first 30 minutes, and prices where the market turned at least three times in about a month.
- **Coverage:** NIFTY, BANKNIFTY, SENSEX, FINNIFTY and MIDCPNIFTY (entries until 14:30), Crude Oil futures on MCX (9:00 to 23:30, entries until 22:15), and the 120 most traded NSE shares with options, chosen again each week. Options of less traded shares cost more to buy and sell, and they were not tested. A share signal is not given when NIFTY moves the other way on the day or price is on the wrong side of the share's VWAP.
- **Option choice:** the strike nearest to the live price. Index and crude options use the nearest expiry that is not today; share options at least four days to expiry. The entry is the live ask. Stop and targets are estimated from the option's own volatility; the underlying's levels decide.
- **Load:** six small requests every five minutes, and one for each share after each 15-minute candle between market cycles. Open signals get live prices in one request every 45 seconds.
- **Crude Oil limits:** Dhan has no history for expired crude options, and its futures history covers only about four months, so the crude result rests on few trades.
- **Repaired on the way:** index options carry another number in Dhan's contract file than in its price feed. The old lookup failed for every index, so the older ATM premium strategy could never show a setup.
- **Result on past data:** in the last year, buying the named index options returned −0.69% of the price paid per trade after costs (likely range −2.80 to +1.43, 40% made money, 1,449 trades), and share options −0.50% (−2.33 to +1.33, 43%, 870 trades). Before costs the underlying itself moved +0.07 and +0.06 times the stop distance on average. The signals are for study, not a proven way to make money.
- **Does a nearer expiry lose less?** Tested on January 2024 to November 2025, with the decision written down before any price was read. Index options with 8 or more days left returned −1.00% per trade after costs (−2.39 to +0.38, 1,067 trades), those with up to 7 days −0.80% (−3.46 to +1.86, 1,037 trades). On the 661 signals that had both, the difference was not dependable. Nothing was changed. About a quarter of the far options had no usable price at that moment.
- **Code and tests:** `insights/strategies/break_retest.py`, `insights/option_retest_finder.py`, `insights/option_math.py`, `insights/option_retest_results.py`, `insights/retest_study.py`, `insights/tests/test_break_retest.py`, `insights/tests/test_option_retest_finder.py`, `tests/browser_option_retest.py`.

## Analyse tab: Crude Oil, Renko and open interest, added on 14 December 2026

- **Crude Oil:** in the list with the indices. Pick an option expiry and the page uses the MCX future behind those options. Dhan names one price for every crude expiry, so the price comes from that future instead. Crude follows its own hours (9:00 to 23:30, or 23:55 from November to March). Chart patterns, time cycles and the opening rule are made for NSE hours and are not used for it.
- **Renko chart:** built from finished one-minute candles of the last ten trading days and today. A brick never changes once drawn, and turning round needs two bricks. The box size is chosen for each instrument so that a usual day has about 30 bricks: 20 points for NIFTY, 50 for BANKNIFTY and SENSEX, 25 for FINNIFTY, 10 for MIDCPNIFTY and 20 for Crude Oil when it was added. It is worked out from the five trading days before today, so it does not change during a day. A finer or coarser size can be picked.
- **Renko support and resistance:** prices where the bricks turned at least twice, up to three on each side, with the number of turns. Where a side has none, the nearest single turn is shown as weak. The previous day's high and low are drawn too.
- **BUY and SELL on the Renko chart:** every retest that holds gives a signal. Price breaks a support or resistance line by a full box, pulls back to it and turns the bricks again. A signal against the day's move, in the first minutes, after 14:30 (22:15 for Crude Oil) or while another is open is marked weak, with the reason. Entry is the next minute, the stop is one box under the pullback and at least 0.25% away, half is sold at 1.5 times the risk and the rest at 2.5 times. Nothing is held overnight. The last three trading days are listed, each worked out from what was known that day.
- **How the Renko rule was chosen:** 32 rules were compared on five indices, January 2024 to November 2025, and the best was then read once on December 2025 to December 2026. At the size the page chooses, all 32 lost a little after costs. The table covers the signals that pass every check. Average per trade after costs with its likely range, by box size:

| Box size | Indices, first period | Indices, second period | Shares, first period | Shares, second period |
| --- | --- | --- | --- | --- |
| Half | −0.03% (−0.05 to −0.02) | −0.04% (−0.06 to −0.02) | −0.10% (−0.10 to −0.09) | −0.09% (−0.10 to −0.09) |
| Chosen by the page | −0.02% (−0.04 to −0.00) | −0.02% (−0.05 to +0.01) | −0.09% (−0.10 to −0.08) | −0.08% (−0.10 to −0.07) |
| Twice | −0.02% (−0.06 to +0.02) | −0.04% (−0.11 to +0.03) | −0.09% (−0.12 to −0.07) | −0.06% (−0.09 to −0.02) |
| Four times | +0.02% (−0.05 to +0.10) | +0.06% (−0.07 to +0.18) | −0.06% (−0.13 to +0.00) | −0.05% (−0.11 to +0.01) |

- **What the page does with that:** signals are always shown. Where a size clearly lost money, a warning stands above them, with a button for the better size. Four times the size did best on indices, with only 436 trades in three years, so it is not proven. Crude Oil has four months of candles and too few trades to judge. Weak signals did about the same as the others at the smaller sizes; at four times the size on indices they averaged −0.02% and −0.11%.
- **Open interest:** strikes run down the page like prices, with calls to the left and puts to the right, 10 or 20 strikes each side or all of them, and the same numbers as a table. The five-minute candlestick chart is unchanged.
- **Repaired on the way:** market depth was never accepted as recent on the first twelve days of a month, because day and month of the last trade were read the wrong way round.
- **Code and tests:** `insights/analyse_workflow.py`, `insights/renko.py`, `insights/renko_signals.py`, `insights/renko_results.py`, `insights/renko_study.py`, `insights/tests/test_renko_signals.py`, `web/src/renko.jsx`, `web/src/oi_ladder.jsx`, `insights/tests/test_analyse_renko.py`, `tests/browser_chart_signals.py`.

## Stock Research: 3 minutes, BUY and SELL signals, added on 14 December 2026

- **3 minutes:** the public source has no 3-minute candles, so three 1-minute ones are joined from 9:15. It offers eight trading days of them.
- **Signals:** the breakout, trap and retest rule of the option signals, on the chart itself. An arrow marks the candle; entry is the next candle's open; the panel names entry, stop and two targets. A signal never moves or disappears. On 1 to 15 minutes everything is closed the same day. On 1 hour and 1 day the levels are swing highs and lows, and a trade is held for up to 35 hourly or 20 daily candles.
- **Smallest stop:** 1% of the price for shares and 0.5% for indices within the day, 2.5% on 1 hour and 2% on 1 day. Costs swallow a smaller one.
- **Shares must be moving:** a BUY needs the share at least 1.5% up on the day, a SELL 1.5% down, with NIFTY and the share's average price of the day on the same side. Every retest that holds gives a signal; one that fails this, comes after 14:30 or comes while another is open is marked weak, with the reason. "Strong" means the first fifteen minutes had at least 1.5 times the usual volume.
- **Result on past data:** average per trade in % of the price after costs, with its likely range, for the signals that pass every check. The first period chose the rule; the second was read once afterwards.

| Chart | Jan 2024 to Nov 2025 | Dec 2025 to Dec 2026 | Warning on the page |
| --- | --- | --- | --- |
| Shares, 1 minute | −0.03% (−0.09 to +0.03) | −0.01% (−0.08 to +0.07) | No |
| Shares, 3 minutes | −0.01% (−0.08 to +0.05) | −0.02% (−0.10 to +0.05) | No |
| Shares, 5 minutes | −0.03% (−0.09 to +0.03) | −0.04% (−0.12 to +0.03) | No |
| Shares, 15 minutes | −0.00% (−0.07 to +0.06) | −0.04% (−0.11 to +0.03) | No |
| Shares, 1 hour | −0.23% (−0.34 to −0.12) | −0.26% (−0.40 to −0.13) | Yes |
| Shares, 1 day | −0.41% (−0.74 to −0.08) | −0.38% (−0.77 to +0.01) | Yes |
| Indices, 1 minute | −0.02% (−0.04 to +0.01) | −0.04% (−0.07 to −0.02) | Yes |
| Indices, 3 minutes | −0.01% (−0.04 to +0.01) | −0.04% (−0.07 to −0.02) | Yes |
| Indices, 5 minutes | −0.03% (−0.05 to −0.00) | −0.02% (−0.05 to +0.01) | Yes |
| Indices, 15 minutes | −0.02% (−0.05 to +0.01) | −0.01% (−0.04 to +0.02) | No |
| Indices, 1 hour | −0.02% (−0.27 to +0.24) | +0.24% (−0.10 to +0.57) | No |
| Indices, 1 day | −0.14% (−0.76 to +0.47) | −0.26% (−1.34 to +0.83) | No |

- **What that means:** no chart has dependably made money after costs. Before costs the rule gains about 0.06 to 0.10 times the stop distance on moving shares, and costs take it. Where the whole range was below zero in either period, a warning stands above the signals. Which charts count as losing was fixed before the tests. "Strong" signals did slightly better than the others on every timeframe in both periods, but not dependably.
- **Weak signals on past data:** on shares from 1 to 15 minutes they clearly lost, 0.08% to 0.10% per trade after costs in both periods. On indices they lost 0.01% to 0.03%. They are shown because the owner wants every retest that holds. They were measured after the rule was fixed, on both periods, and changed nothing in it.
- **Limits:** the study used Dhan candles of the 120 most traded shares of today (the 60 most traded for 1 and 3 minutes) and of five indices. The page reads a public source that can be late or differ slightly. The second period is now used; a new idea needs new days.
- **Code and tests:** `insights/ai_dashboard/signals.py`, `insights/ai_dashboard/signal_results.py`, `insights/ai_dashboard/signal_study.py`, `insights/tests/test_chart_signals.py`, `tests/browser_chart_signals.py`.

## Triple EMA swing strategy, added on 14 December 2026

It is at the top of **Swing Trades** and follows the owner's document (30, 50 and 100 EMA). It has its own files and never changes the other swing strategies.

- **Setup:** the three EMAs squeeze or cross, the 30 EMA moves outside the other two, price moves clear of all three, then comes back and touches one. The signal is two closes in a row beyond the last swing, with the EMAs in order. The stop is just past the far end of the pullback.
- **Exits followed on paper:** A, the full 3R target; B, a close past the 50 EMA; C, a stop trailed at the 100 EMA. B and C begin once 1.5R is reached.
- **Coverage:** NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX and every NSE share with futures. Hourly candles are checked two minutes after each close and daily candles from 18:20. Commodities and 15-minute charts are not covered.
- **Choices the document leaves open:** a squeeze is all three EMAs within 1 ATR, or all three pairs crossing, within 20 candles. A trade is followed for 15 sessions on hourly charts and 60 on daily charts.
- **Result on past data:** it lost money. 4,023 hourly trades from January 2024 to December 2026 averaged -0.14R after costs. The same trade in other shares at the same moment lost about as much. The tab shows the full table. Treat the list as study material.
- **Load:** one small request for each share and index, hourly. The scan waits while the five-minute market cycle works, and stays quiet from 14:46 to 14:58 for the gap-up list.
- **Code and tests:** `insights/strategies/triple_ema.py`, `insights/triple_ema_finder.py`, `insights/triple_ema_results.py`, `insights/ema3_study.py`, `insights/tests/test_triple_ema.py`, `insights/tests/test_triple_ema_finder.py`, `insights/tests/test_ema3_study.py`, `tests/browser_triple_ema.py`.

## Smart money engine, participant trend and Europe removal, added on 15 December 2026

**Is there a working AI model?** Before this change, no: Model Health reports "no approved model" and the app ran on
rule-based strategies only. There is now a ranking model (LightGBM, 23 measures), retrained every 20 sessions. In a
walk-forward test it ranked shares a little better than chance (rank correlation +0.05 and +0.07), but its top 20 did not
beat the top 20 by RS rating, so it stays **under test**: lists are in RS order and the AI score is a second opinion.

**How it runs without slowing the app.** Each evening after 18:45 the app starts `python -m insights.smart_money.engine`
as a separate low-priority process. It adds the day's NSE bhavcopy (one public file with every share's prices and
delivery %), works out every list, writes `smart_money/daily.json` under the data folder and exits, so its memory is
given back. A build takes about 20 seconds. It starts from the gap study's daily candles; without them it says so.
During market hours the app checks the watched shares once every five minutes with one Dhan quote request.
Set `BHARATSIGNAL_SMART_MONEY=0` to switch the evening build off.

**What each tab shows** (rules from getmarketstrength.com's published methods, Minervini, O'Neil, Darvas and Weinstein):

| Tab | Lists |
|---|---|
| Intraday | BUY / SELL at 11:15–11:45: strong shares above VWAP on twice the usual volume, weak shares the mirror |
| F&O Stocks | every list, F&O shares only, and the intraday signals for them |
| Swing Trades | near breakout, pullback to the 50-day average, RS line new highs, pocket pivots, volume breakouts, VCP, Darvas box, 10 EMA box |
| Positional | trend template leaders, multi-year breakouts, accumulation, just entered Stage 2, AI ranking |
| Multibagger | multi-year breakouts, leaders and accumulation, with the QGLP fundamentals check from your Screener import |

**Measured on past prices** (60 sessions against the average liquid share, after 0.5% costs; Jul 2024–Nov 2025 /
Dec 2025–Dec 2026): multi-year breakouts +2.7% / +1.8%, near breakout +0.3% / +2.2%, trend template leaders +0.3% /
+2.1%. Every list did better when the average share was above its 50-day average (chosen on the first period, confirmed on
the second), so rows are marked weak when it is not. VCP, Darvas box and 10 EMA box **lost money as trades** with their
stops and trailing exits in both periods, whatever exit or market filter was tried, so they are watchlists, shown last.
The intraday rule was about zero after costs in the later period. Each list states its own numbers on the page.

**FII / DII / Pro / Retail trend (Dashboard, beside the bias circles).** The uploaded sheet's table: each participant's
day change in net index futures, calls and puts with "Bought / Sold" words, a day trend, and the running total for each
NIFTY weekly expiry. Trend: FII and Pro +1 for each bought future, bought call or sold put, −1 for the opposite; Bullish
at +2, Bearish at −2. On 733 NSE reports it pointed the right way to expiry 59% of the time until Nov 2025 but only 47%
after, so the page shows it as positioning, not a forecast.

**Europe markets** were removed from the Dashboard, with their background thread and endpoint.

## Live charts, timeframe signals, fake-breakout check, buy and sell zones and startup data, added on 15 December 2026

**Analyse tab**
- The price chart now has a **Timeframe** list: 1, 3, 5 and 15 minutes, 1 hour and 1 day. BUY and SELL signals are worked out for the chosen timeframe with the same break-and-retest rule as Stock Research (`insights/ai_dashboard/signals.py`), from completed Dhan candles only (`GET /api/v1/market-insights/analyse/chart?symbol=&tf=`).
- While the market is open the chart updates by itself: every 15 seconds on 1 and 3 minutes, 20 seconds on 5 minutes, 30 seconds on 15 minutes and 60 seconds on 1 hour. The candle still forming is drawn grey from the live price and is never used by a signal. Your zoom is kept across updates. The analysis below the charts refreshes every minute without writing new track-record entries.
- The Renko chart refreshes every 20 seconds while the market is open and offers a fixed **25-point** box for indices (and for shares above ₹1,250). 25-point boxes have no measured past result, and the page says so.

**Fake-breakout check** (`insights/fake_breakout.py`). It is a layer: it never changes a signal's entry, stop or targets. A signal with enough warnings is marked **AVOID — likely fake breakout**, drawn as a grey arrow and listed with its reasons; it is not hidden. It is used on Analyse, Stock Research, Renko and Index Options / F&O retest signals. The warnings were chosen on January 2024 to November 2025 (593,713 chart signals) and checked once on December 2025 to 11 December 2026:

| Chart | Marked Avoid (earlier / later) | The rest (earlier / later) |
|---|---|---|
| Shares, 1 hour | −0.61% / −0.48% | −0.19% / −0.31% |
| Indices, 1 hour | −0.46% / −0.23% | +0.04% / −0.04% |
| Shares, 3 minutes | −0.11% / −0.09% | −0.08% / −0.07% |
| Shares, 5 minutes | −0.12% / −0.11% | −0.09% / −0.08% |
| Shares, 15 minutes | −0.10% / −0.09% | −0.07% / −0.08% |

On daily charts and same-day index charts no warning told fake breakouts from real ones, so there the warnings are shown as information only. The kept signals still lost money after costs: the check lowers risk, it does not make the rule profitable.

**Buy and sell zones** (`insights/zones.py`) are drawn as green and red bands on the Analyse chart, Renko and Stock Research (opened from the Sector Map). A buy zone is the quiet base before a strong move up, a sell zone the base before a strong move down; a zone ends when a candle closes through it or after three returns. Measured on daily charts (`insights/zones_study.py`), price held at a zone 46% of the time against 48% at an ordinary band beside it, so zones are for placing stops and judging risk, not reasons to trade.

**Data at startup and after hours**
- Dhan publishes the day's daily candle late in the evening. After the close the app now adds that candle from NSE's own end-of-day files (the bhavcopy for shares, `ind_close_all` for indices), but only when NSE's previous close agrees with Dhan's last close (`insights/official_close.py`, files kept in `official_close/`). Pre-Market, Swing Trades, Multibagger, Positional, the dashboard and the gap finder no longer wait for Dhan.
- Every tab's last result is saved in `tab_snapshots/` and shown at once after a restart, with a note saying when it was made.
- When the app starts after hours, on a weekend or before 9:15, it prepares the Pre-Market list, the dashboard and the Swing Trades / Multibagger scans for the last completed session straight away instead of waiting for the next scheduled scan. During market hours the dashboard refreshes every five minutes instead of once at 9:20.
- After hours the Analyse movers use NSE's official close against the previous close (Dhan's quote shows 0% then).
- niftyindices.com started answering with a web page; the NIFTY 500 list now falls back to NSE's archive copy. The bulk and block deal reports fall back to NSE's archive files of the same day.

## Institutional footprints on Intraday and before-the-breakout lists on Swing Trades and Positional, added on 15 December 2026

**Intraday · Institutional footprints** (`insights/smart_money/footprints.py`). During the session, every 2 minutes one Dhan quote request checks the 300 most traded NSE shares and lists those trading at least twice their usual volume for the time of day. Every 5 minutes the one-minute candles of the 20 busiest are read for the traces large orders leave: steady volume bar after bar (VWAP/TWAP execution algorithms), price holding one side of VWAP, buyers or sellers closing each minute, and heavy volume that barely moved the price (absorption). A lean (up or down) needs three of the four traces to agree. Order-book buy/sell quantity and yesterday's delivery are shown as context only.

Measured on one-minute candles of 60 shares (`insights/smart_money/footprint_study.py`; choices on Jan 2024 – Nov 2025, Dec 2025 – Dec 2026 read once):

| Volume by 10:15 against usual | Rest of the day's range against usual, earlier / later |
|---|---|
| under 0.75× | 0.91× / 0.93× |
| 2–3× | 1.22× / 1.20× |
| 3× or more | 1.35× / 1.40× |

Steady, algorithm-like volume was followed by bigger moves than a single large print (1.34× against 1.18×, then 1.33× against 1.25×). The lean (11:15, 3× volume, stop at the day's low or high, exit 15:15, 0.1% costs) made +0.11% / +0.06% a trade earlier and +0.09% / +0.17% later (up / down), and every range includes zero: the list tells you **which shares are likely to move**, the lean is only a tilt.

**Before the breakout** (`insights/smart_money/breakout_study.py`, built each evening with the other smart money lists):
- **Swing Trades · Before the breakout · tight base**: stage 2, RS 70+, 0–4% under the 40-session high with no new high for 10 sessions, volatility and volume contracting, up-day volume 1.2× down-day volume. Bought in the base and held 20 sessions it beat the average liquid share by +1.67% (75 setups) and +2.49% (54 setups) after 0.5% costs; both ranges include zero. Rare: about one share a week.
- **Positional · Before the breakout · base under the 52-week high**: −0.53% then +4.43% over 60 sessions on 39 and 14 setups; buying on the breakout day lost money in both periods, so it is shown as a watchlist with every row marked weak.
- The NSE delivery percentage has only been collected since 14 December 2026, so it is shown but was not tested.

## Backend APIs

`GET /api/v1/health`, `GET /api/v1/market-insights/dashboard`, `/intraday`, `/btst`, `/index-options`, `/fo-stocks`, `/analyse?symbol=NIFTY`, `/analyse/renko?symbol=NIFTY`, `/track-record`, `/backtests`, `/status`.

No API accepts order-placement requests. `ENABLE_ORDER_PLACEMENT=true` causes startup to **fail closed**. This app does not contain broker order functions.

## Validation

`python -m unittest discover -s tests -v`

`python -m unittest discover -s insights/tests -v`

For a preliminary historical Dhan replay: `python -m insights.validate --strategy intraday --symbol RELIANCE --sector Energy`. This is **not a production-ready walk-forward backtest**; its results are explicitly marked ineligible pending point-in-time out-of-sample evaluation. BTST and options remain disabled until licensed historical data exists. Missing/expired credentials or holiday coverage cause visible no-data states, not fake signals.

## Adding a strategy

Create `insights/strategies/my_strategy.py` with a stable `NAME`, `VERSION`, and a **pure** function accepting completed Dhan candles and time-aware context. Return `None` when inputs/gates are missing; otherwise return a dict with `strategy, version, symbol, direction, signal_at, entry, sl, t1, t2, rr, confidence, reasons`. Levels must derive from deterministic rules. Add unit tests, validate historical price/option data, update the service scheduler, persist through `Journal.record`, and keep the output research-only until independent backtest passes.

## Security and limitations

- Do **not** commit `.env`, passwords, CSV exports, credentials or databases.
- Token renewal is attempted only for active, eligible Dhan-Web tokens when `DHAN_WEB_GENERATED_TOKEN=true`. Other cases require manual secure reauthentication. Refresh tokens remain in memory only. <https://dhanhq.co/docs/v2/authentication/>
- Option chains are globally throttled to **one request per 3.1 seconds** and cached; this is stricter than Dhan's documented unique-request limit. <https://dhanhq.co/docs/v2/option-chain/>
- The new API uses Dhan only. The legacy app still contains historical workflows involving external public pages and risk reports; those original code paths are not rewritten or silently enabled in this new service.
- The React app uses `lightweight-charts` for OI strike charts. A premium/candlestick price chart requires separately licensed time-series OHLC and is not depicted without it.
- This is a research release, **not yet authenticated against your Dhan account or tested visually on Windows**. No claim of profitability, win rate or guaranteed scan timing is made.
