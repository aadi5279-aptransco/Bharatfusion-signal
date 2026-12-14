# BharatSignal Fusion — Market Insights (additive research edition)

**Status:** Locally runnable Flask + React research UI, **not** an OpenAlgo code fork. All original Tkinter files remain intact; use `START.bat` for the legacy desktop UI or `START_INSIGHTS.bat` for the new web UI. No OpenAlgo source was copied. Vendored Kronos files retain their upstream attribution/license.

## First-time Windows setup

1. Install **Python 3.11** and **Node.js LTS**. Unzip the delivered archive into a new folder (do not overwrite your original installation).
2. Run `INSTALL_INSIGHTS.bat`. This creates `.venv`, installs the official `dhanhq` library, builds React locally, and runs the old and new test suites. Internet access is required for initial package installation.
3. Open `.env` (created from `.env.example`) and set `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Do **not** paste these into GitHub. `.env` is intentionally gitignored. Note that a plain `.env` file is **not encrypted at rest**: restrict Windows user permissions and use OS credential storage if encrypted secret persistence is required. Credentials are never exposed to React.
4. Obtain and validate a current **exchange holiday calendar** yourself, copy `insights_holidays.example.json` to a local file, populate verified holiday dates (including any special market holidays), and set `INSIGHTS_HOLIDAY_FILE` to its full path. Without this, scheduled scans are blocked. Check exchange notices for special sessions as well; ordinary market hours are assumed.
5. For relative-strength intraday scans, verify and edit `insights_sector_map.example.json`, then set `INSIGHTS_SECTOR_MAP_FILE` in `.env` to its full path. Only symbols represented in the official Dhan instrument master are scanned.
6. Optional: provide **licensed, dated** delivery data for BTST via `INSIGHTS_LICENSED_DELIVERY_FILE` referencing JSON of the form `{"date":"YYYY-MM-DD","values":{"SYMBOL":48.2}}`; also needs 20 prior completed sessions' matched-time intraday volume, obtained from Dhan. No delivery data is scraped.
7. Run `START_INSIGHTS.bat`, then open **http://127.0.0.1:8765**. Keep the console running. The Flask API binds only to `127.0.0.1`.

The UI polls `/api/v1` for cached results. Scheduled scans run at/after **09:20**, **10:00**, **15:00** IST, plus dashboard refresh on five-minute clock boundaries, only within configured trading sessions. Scans may finish late if Dhan is slow; no jobs overlap. The UI shows last refresh and unavailable states. Automatic scan operation requires a running PC with internet and valid Dhan entitlements.

## Tabs

- **Dashboard:** NIFTY/SENSEX rule score: EMA20/50/200, ADX, VWAP and 20-candle structure. India VIX and FII/DII are explicitly unavailable unless separately licensed. Sector change and strength relative to NIFTY, computed from Dhan sector-index candles.
- **Analyse:** Search by exact Dhan-mapped symbol, or `NIFTY 25000 CE`. Select expiry (optional). PCR, max pain, OI support/resistance, OI changes and strike OI chart derive from the licensed Dhan option-chain response. Historical IV percentile is unavailable without stored IV history. Option premium plan is a **research scenario**, with quote-age warnings.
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
- **Code and tests:** `insights/strategies/break_retest.py`, `insights/option_retest_finder.py`, `insights/option_math.py`, `insights/option_retest_results.py`, `insights/retest_study.py`, `insights/tests/test_break_retest.py`, `insights/tests/test_option_retest_finder.py`, `tests/browser_option_retest.py`.

## Triple EMA swing strategy, added on 14 December 2026

It is at the top of **Swing Trades** and follows the owner's document (30, 50 and 100 EMA). It has its own files and never changes the other swing strategies.

- **Setup:** the three EMAs squeeze or cross, the 30 EMA moves outside the other two, price moves clear of all three, then comes back and touches one. The signal is two closes in a row beyond the last swing, with the EMAs in order. The stop is just past the far end of the pullback.
- **Exits followed on paper:** A, the full 3R target; B, a close past the 50 EMA; C, a stop trailed at the 100 EMA. B and C begin once 1.5R is reached.
- **Coverage:** NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX and every NSE share with futures. Hourly candles are checked two minutes after each close and daily candles from 18:20. Commodities and 15-minute charts are not covered.
- **Choices the document leaves open:** a squeeze is all three EMAs within 1 ATR, or all three pairs crossing, within 20 candles. A trade is followed for 15 sessions on hourly charts and 60 on daily charts.
- **Result on past data:** it lost money. 4,023 hourly trades from January 2024 to December 2026 averaged -0.14R after costs. The same trade in other shares at the same moment lost about as much. The tab shows the full table. Treat the list as study material.
- **Load:** one small request for each share and index, hourly. The scan waits while the five-minute market cycle works, and stays quiet from 14:46 to 14:58 for the gap-up list.
- **Code and tests:** `insights/strategies/triple_ema.py`, `insights/triple_ema_finder.py`, `insights/triple_ema_results.py`, `insights/ema3_study.py`, `insights/tests/test_triple_ema.py`, `insights/tests/test_triple_ema_finder.py`, `insights/tests/test_ema3_study.py`, `tests/browser_triple_ema.py`.

## Backend APIs

`GET /api/v1/health`, `GET /api/v1/market-insights/dashboard`, `/intraday`, `/btst`, `/index-options`, `/fo-stocks`, `/analyse?symbol=NIFTY`, `/track-record`, `/backtests`, `/status`.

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
