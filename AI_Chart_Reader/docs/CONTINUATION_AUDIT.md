# Continuation audit: drawing engine + institutional fundamental engine

Phase 1 of the continuation spec ("inspect the existing project first, reuse, do not duplicate"). Written
18 Dec 2026 after Chart Reader Phase 2 (commit d3541e4). Nothing below has been built yet. Each later phase waits for
approval.

## 1. What already exists and will be reused

### AI_Chart_Reader (this folder)

| Need in the spec | What exists | File |
|---|---|---|
| Chart picture of only the chart | Extension finds the chart (TradingView, Kite, Dhan, Groww, SVG, hand-picked area) and sends a cropped PNG | `extension/content.js`, `extension/background.js` |
| Price ↔ pixel (the base of every drawing) | Scale fitted to the OCR'd axis labels, linear or log, ±0.02–0.3 px; `Scale.price(y)` and `Scale.y(price)` | `engine/vision/scale.py` |
| Candles in the picture | Each candle's x, open, high, low and close (± one pixel), candle pitch, partly-hidden flags | `engine/vision/candles.py` |
| Current price, lines, volume | Price tag (observed), lines named from the legend, relative volume | `engine/vision/reader.py` |
| Symbol and timeframe | From the page text (symbol box, interval button, legend) | `engine/parse.py` |
| Drawing over the picture | Canvas overlay on the captures page (pane, candle boxes, labels, price line, lines) | `engine/viewer.html` |
| Overlay element on the broker page | A dashed outline that the extension already hides during every capture | `extension/content.js` |

### BharatSignal app (same repository)

| Need in the spec | What exists | File |
|---|---|---|
| Candles for every timeframe | Dhan read-only: 1, 3, 5, 15, 30 and 60 min, 4 h, daily, weekly and monthly; completed candles only; the forming week and month kept apart | `insights/technical/data.py` (`frames`, `periods`) |
| Exchange holidays | NSE closures 2016–2026 and special sessions (Budget Sunday, Muhurat) | `insights/exchange_calendar.py` |
| Previous day/week/month high and low, 52-week, POC | PDH/PDL, PWH/PWL, PMH/PML, 52W, POC | `insights/technical/report.py` (`extra_levels`) |
| Opening range | ORH/ORL, first 15 minutes | `insights/expiry/price.py` (`session_levels`) |
| Swings, BOS/CHoCH, order blocks, FVG | Fixed-rule Smart Money Concepts (the tested Technical Analysis tab version) | `insights/technical/smc.py` |
| Zones and breakout checks | Buy/sell zones, breakout checks, trade plans | `insights/technical/plan.py`, `insights/zones.py` |
| Fibonacci | OTE / Fibonacci with SMC and OI | `insights/strategies/fib_smc.py`, `fib_oi.py` |
| Trendlines and patterns | Pivot-based pattern engine with trendlines (slope, intercept), cup and handle and others | `patterns/` |
| Breakout and retest | Break-retest strategy and its study; option retest finder | `insights/strategies/break_retest.py`, `insights/retest_study.py`, `insights/option_retest_finder.py` |
| Indicators | RSI, ATR, ADX (Wilder), MACD, OBV, divergences, volume profile | `insights/technical/ta.py`, `diverge.py`, `volume.py` |
| Fundamental report | Introduction with 1/2/5-year returns vs industry vs NIFTY 50; Steps 1–6; conclusion; monitoring | `insights/fundamentals/analysis.py`, `layout.py`, `prices.py` |
| Valuation | Two-stage FCF DCF at a CAPM WACC, justified P/B for banks, PEG, peer median P/E, reverse DCF | `insights/fundamentals/analysis.py` |
| Company statements | Screener public page, one page per 20 s (429 after about 7 fast pages) | `insights/fundamentals/screener.py` |
| Scorecard, investor views | Five pillars, seven investor styles (not back-tested; a journal is kept) | `insights/fundamentals/scorecard.py` |
| Macro, news, management | Optional AI write-up with web search, off until the user turns it on (own Anthropic key, cost shown) | `insights/fundamentals/writer.py` |
| PDF | "Print / save as PDF" on the Fundamental and Technical tabs, with print styles | `web/src/fundamental.jsx`, `web/src/technical.jsx`, `web/src/styles.css` |
| Report storage | One saved report per company, listed with the price change since | `insights/fundamentals/service.py` |

## 2. Gaps and bugs found

1. **Bug, proven:** the expiry tool's previous-week high/low come from two weeks back. `insights/expiry/price.py`
   takes `weekly.iloc[-2]`, but the weekly table it gets already holds completed weeks only. In a test with made-up
   candles on Wednesday 16 Dec, it gave 109/81 (the week of 30 Nov) instead of 114/76 (the week of 7–11 Dec). The
   Technical Analysis tab takes the right week. Fix: one shared, tested levels function used by both (drawing-engine
   Phase 2).
2. **Holiday gap:** `periods()` treats a week as still forming until Friday's close even when Friday is a holiday.
   For example, on Good Friday (3 Apr 2026) the week of 30 Mar–2 Apr was still "forming", so the previous week was the
   one before it. The spec asks for holidays to be handled.
3. **Missing levels:** previous-week open, close and 50% (PWO/PWC/PWE), the current day's running levels, the
   previous month's open/close, and the previous quarter's levels.
4. **Missing drawings:** pitchforks, harmonic patterns and parallel channels as drawn objects. None of the existing
   drawings carry the spec's fields (start/end, boundaries, breakout level, direction, confirmation, invalidation,
   target, quality score, the observation that produced it).
5. **Chart Reader:** candles have pixel positions but no per-candle date or time (only the printed time labels).
   Drawings are only on the captures page, not on the broker's chart. There is no manual calibration when the axis
   cannot be read.
6. **Fundamental report:**
   - It has Steps 1–6; the spec asks for 1–7 (catalysts).
   - There are no bull/base/bear scenarios and no conviction level.
   - Source, period, retrieval date and actual/estimated are given per report, not per figure.
   - Saving a report overwrites the previous one, so there is no history of versions.
7. **Duplication already in the app:** four Smart Money implementations (`technical/smc.py`, `advanced_smc.py`,
   `smc_expert.py`, `ai_dashboard/smc.py`). The drawing engine will reuse `technical/smc.py` (the Technical Analysis
   tab's tested version) and will not add a fifth.
8. **Holidays after 2026:** the calendar ends on 31 Dec 2026. The 2027 NSE holiday list must come from the exchange
   circular; it cannot be made up.

## 3. Proposed way to build it (recommended)

* **Data link, optional and read-only.** When the BharatSignal app is running on the same PC, the Chart Reader engine
  asks it (on 127.0.0.1) for completed candles of the symbol and timeframe on screen, and for its fundamental report.
  The Chart Reader itself never holds a broker token or password. Without the app, everything comes from the picture
  alone. A level the picture does not show (for example last week's high on a 5-minute chart of today) says
  **DATA INSUFFICIENT**.
* **Chart-coordinate system.** Drawings are stored in chart terms (candle time, price), never screen pixels:
  - Price to y uses the Phase 2 scale.
  - Time to x uses the candle grid.
  - With the data link, the candles read from the picture are matched to the app's candles. This gives each candle
    its exact time and exact prices, and catches a wrong symbol or timeframe.
  - If the axis cannot be read, the user sets two prices by hand (manual calibration).
  - Every new picture (scroll, zoom, new candle) re-maps the drawings.
* **Overlay on the broker chart.** A transparent layer over the chart area that never takes clicks, with SHOW/HIDE per
  layer (levels, zones, lines, patterns, Fibonacci). It is hidden while each picture is taken, as the outline is
  now. It only draws; it never clicks the broker page.
* **Research dashboard** as a new tab of the BharatSignal web app. The Fundamental and Technical tabs, print-to-PDF
  and report storage already live there. The Chart Reader popup opens it for the symbol on screen.
* **Testing:** drawings are checked against charts drawn from known prices (as in Phase 2). Breakout and retest
  alerts are back-tested on Dhan candles for shares, the four indices and Crude Oil, after costs. They are shown
  watch-only unless they hold up. No accuracy figure is promised in advance.

## 4. Phase plan (each phase waits for approval)

| Phase | Builds |
|---|---|
| 2 | Coordinate system (time↔x, price↔y, matching to the app's candles, manual calibration) and one shared levels module: previous week O/H/L/C/50%, previous day, current day, opening range, previous month, previous quarter, with holidays. This fixes the expiry tool's previous week (gap 1) and the holiday gap (gap 2). |
| 3 | Support/resistance zones, trendlines, channels, pitchforks, Fibonacci, all from the swings of `technical/smc.py` |
| 4 | Chart patterns and harmonics with the spec's fields and quality score; breakout and retest alerts on closes; back-test after costs |
| 5 | Overlay on the broker chart with SHOW/HIDE and calibration; several timeframes kept in step |
| 6–8 | Fundamental engine: Steps 1–7, figure-level source, period, date and actual/estimated, scenarios, conviction, report versions |
| 9 | Technical and fundamental assessment together; trading signals kept apart from investment decisions |
| 10 | INSTITUTIONAL RESEARCH dashboard (10 tabs), PDF export, report history |
| 11 | Full test pass, the reliability checks of the spec |
