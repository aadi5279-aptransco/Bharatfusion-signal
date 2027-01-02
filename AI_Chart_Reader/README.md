# AI Chart Reader — Phase 2: capture the chart and read the picture

A browser extension (Chrome or Edge) plus a small engine that runs on your own PC. You open a chart on your broker's
website as usual; the extension finds the chart on the page, takes a picture of **only the chart** (with its price
scale and dates), reads the chart's own labels (symbol, timeframe, legend) and hands the picture to the engine.
The engine then **reads the picture itself** (Phase 2): the price labels on the scale (OCR, on this PC), the
price-to-pixel map, the current-price tag, every visible candle's open/high/low/close, volume bars and indicator
lines, and it checks what it read against the chart's own legend.

It gives **no trade signals yet**. It is the eyes of the system. Later phases
work out indicators (Phase 3), mark Smart Money zones the way the reference chart does — FVG boxes with
their size, support/resistance lines with prices, premium/discount, OTE Fibonacci levels, order blocks, liquidity
sweeps (Phase 4) — and only then decide BUY CE / BUY PE / WAIT / NO TRADE.

This folder stands on its own. It does not need the BharatSignal app and can be copied to any Windows PC.

## What it never does

* No broker login, password, API key or token. No access to funds, holdings, positions or orders.
* Never clicks, types or places orders. It reads the chart's labels only, never form fields or cookies.
* The full-page screenshot is cropped to the chart inside the browser; the rest of the broker page (your name,
  client ID, funds) is thrown away before anything is sent.
* The engine listens on `127.0.0.1` only, so no other computer can reach it, and it accepts pictures only from the
  extension. Pictures stay in the `data` folder on this PC (kept 7 days, at most 1.5 GB).
* Anything it cannot read is shown as **DATA INSUFFICIENT**, never guessed. Each reading says where it came from
  (symbol box, interval button, chart legend, page address, page title) and whether it was observed or calculated.
* Picture reading (OCR) runs on this PC with RapidOCR (PP-OCRv4 models inside the package). No picture goes to any
  cloud service.
* It only watches while the chart tab is the tab on screen. Another tab in front, a minimised window or a closed tab
  shows as **Paused** or **No signal**, never as monitoring.

## Install on a PC (once)

Step by step: `AI_Chart_Reader_Install_Guide.pdf`. For another PC, double-click `MAKE_PACKAGE.bat`: it makes
`out/AI_Chart_Reader_<version>.zip` with every Python package for 3.11 to 3.14 inside, so the setup there needs no internet.

1. Copy the whole `AI_Chart_Reader` folder to the PC (for example `C:\AI_Chart_Reader`).
2. Double-click `SETUP_CHART_READER.bat`. It finds Python 3.11–3.14 (or offers to install 3.11), checks the PC, makes its
   own `.venv`, installs the 32 packages of `requirements.txt` (from the `packages` folder when it is there, otherwise
   from the internet, about 90 MB), reads a test chart, sets up the **Engine On** switch for Chrome and Edge, and puts
   the extension folder name on the clipboard. Only `SETUP COMPLETE.` means it worked.
3. Open `chrome://extensions` in Chrome (or `edge://extensions` in Edge), turn on **Developer mode**, press
   **Load unpacked** and choose the `extension` folder inside `AI_Chart_Reader` (paste the name with Ctrl+V).
4. Pin **AI Chart Reader** to the toolbar (puzzle-piece button → pin).

**Updating from Phase 1 (version 0.1.0):** the extension now has a fixed ID (needed for the Engine On switch). Run
`SETUP_CHART_READER.bat`, then on `chrome://extensions` press **Remove** on the old AI Chart Reader card and
**Load unpacked** the `extension` folder again. Your saved pictures in `data` stay.

## Use it each day

1. Start the engine: press **Engine On** in the popup, or double-click `START_CHART_READER.bat` and leave its window
   open (closing that window stops the engine).
2. Log in to your broker normally and open a chart (Kite, Dhan, Angel One, Upstox, Groww, Fyers or TradingView).
3. Click the AI Chart Reader icon. You see the site, the chart it found, the instrument and the timeframe.
   Press **Show detected chart** to see a green box around what it found.
4. Press **Start monitoring**. A thin dashed outline marks the watched chart (it is hidden in every picture).
   The icon shows **ON** while it watches.
5. If the chart was not found or the box is wrong, press **Select chart area** and drag around the chart, including
   the price scale on the right and the dates at the bottom. This is remembered for that website.
6. The popup's **Picture reading** card shows the current price, the price scale, the number of candles, the last
   candle and the lines, a few seconds after each new picture.
7. Open `http://127.0.0.1:8777/` (or **Open captures page** in the popup) to see each chart's newest picture with
   what was read drawn on it (a box on each candle, the price labels used, the current-price line, the lines), the
   reading table, the last five candles and every cross-check.
8. To turn the engine off, press **Engine Off** in the popup or on the captures page, or double-click
   `STOP_CHART_READER.bat`. One press switches everything off, also while monitoring runs: monitoring stops (from the
   captures page or the .bat, at the extension's next look, within about 5 s) and the engine closes at once, even in
   the middle of reading a picture. Saved pictures stay.

The step-by-step manual for daily use, every drawing and warning, and a first live-day checklist is
`AI_Chart_Reader_User_Manual.pdf` in this folder (its source is `docs/user_manual.html`).

Shortcuts: Alt+Shift+R opens the popup, Alt+Shift+M starts/stops monitoring, Alt+Shift+C captures now.

### "Needs one click"

Chrome only lets an extension take screenshots of a tab after you press its icon on that tab, and forgets this when
the tab is closed or opens another site. If the popup says **Needs one click**, press the icon once. To skip this,
open **Settings** in the popup and press **Allow capture without a click** (Chrome then warns that the extension can
read all sites, because screenshots need that permission; it still only reads the chart you choose to monitor).

## What the picture reading gives (Phase 2)

| Item | How | Marked as |
|---|---|---|
| Price scale (linear or log) | OCR of the numbers on the price axis, fitted to their pixel rows (grid lines refine the rows) | calculated, with the fit error in pixels |
| Current price | OCR of the coloured price tag on the scale | observed |
| Candles (open, high, low, close, up/down) | candle colours found in the picture, each body and wick measured in pixels, mapped through the scale | calculated, ± one pixel of price |
| Volume | bar heights, relative only (the picture shows no volume numbers) | calculated |
| Indicator lines | long thin runs of one colour; named from the legend text of the same colour | calculated |
| Time labels | OCR of the dates/times printed under the chart | observed |

Cross-checks: the price tag must sit at its own price on the scale and at the last candle's close; the last candle
must agree with the chart legend (skipped while the mouse is over the chart, because the legend then shows that
candle); lines must agree with their legend values; the labels must step evenly. A failed check is shown, never
hidden, and a legend that disagrees caps the confidence at 60%.

Anything that cannot be read says **DATA INSUFFICIENT** with the reason (blank picture, page without a chart, fewer
than two readable price labels, no candles). Candle prices are as exact as one pixel of the chart: zoom in for
finer prices. The right-most candle may still be forming. A picture shows no date for each candle: candle times come
from the BharatSignal app (next section).

Measured on charts with known prices (light, dark, Kite-style, log scale, small font, JPEG): mean error 0.25–0.5
pixel for open/high/low/close on PNG pictures, about 1.8 pixels for wicks on JPEG; current price read exactly
wherever a tag was shown.

## Candle times and period levels (from the BharatSignal app)

While the BharatSignal app runs on this PC, the engine asks it (read-only, by symbol, this PC only) for:

- **the chart's candles** on the same timeframe: any number of minutes or hours up to 12 hours (1m, 2m, 3m, 5m, 10m,
  15m, 45m, 75m, 1h, 2h, 4h...; the app builds them from Dhan's 1, 5, 15 or 60-minute candles, counted from each
  session's open as NSE charts draw them), and 1D, 1W, 1Mo. Dhan has no seconds candles. The picture's candles
  are slid along Dhan's until every high and low lands on the picture's pixels (at most 1.5 px off, at least 10
  candles, and no second place nearly as good). Then each candle has its **start time (IST)** and Dhan's exact
  open/high/low/close, and the price scale is refined from all of them. Two equally good places, or a chart that is
  another symbol or session, give no times (with the reason) rather than a guess.
- **period levels**: previous week (PWO/PWH/PWL/PWC and PWE = 50%), previous day, current day, opening range (15 min;
  `CHART_READER_OPENING` = 5, 15, 30 or 60), previous month and previous quarter. A week, month or quarter counts only
  once its last trading session has closed by the NSE calendar (a week whose Friday is a holiday ends on Thursday);
  MCX crude oil trades every weekday. A period the data does not fully cover is DATA INSUFFICIENT.

On the captures page the levels are drawn at their prices: a finished period's from the first candle after it (last
week's high across this week; before today's open, from the period itself), labelled at the right. Each group has
SHOW/HIDE; the table lists every value and how many are inside the visible price range.

Linked: NSE shares, the indices and MCX crude oil. Not linked (with the reason): option and futures charts (their
candles depend on the contract), seconds and multi-day timeframes, and any chart whose symbol was not read from the
page. Without the app the picture is still read; dates, period levels and drawings say DATA INSUFFICIENT.

## Drawings and the guide (Phase 3)

For a linked chart the app also draws, from Dhan's **completed** candles of the chart's own timeframe and the swings of
the Technical Analysis tab's tested rules (`insights/drawings.py` gives every rule):

| Layer | What | Breakout level and target |
|---|---|---|
| Zones | swing highs and lows within a third of an ATR of each other; above the price resistance, below it support; a zone closed through more than 3 times is left out | a close beyond its far edge; the next zone |
| Trendlines | through two swing lows (rising, support) or highs (falling, resistance) with no close beyond the line between them; broken / retested / failed on closes, never wicks | the line's value on the next candle; the nearest zone beyond |
| Channels | a trendline and its parallel through the farthest candle, touched by at least two swings | either side; the channel's height beyond it |
| Pitchfork | Andrews' pitchfork on the last three swings | leaving the fork against its direction; the nearest zone |
| Fibonacci | the last leg in the trend's direction: 23.6-78.6% retracements (OTE 61.8-78.6%), 127.2 and 161.8% extensions | a close beyond the leg's end; 127.2% |

Each drawing has a name, start and end, boundaries, breakout level, direction, confirmation, invalidation, target,
a quality score out of 100 (a rule score with its parts, not a probability) and the swings it was drawn from, with
their times. On the captures page they are drawn on the picture with **SHOW/HIDE per layer**; a line keeps its slope
per candle even when it starts to the left of the picture. Without matched candle times only zones and Fibonacci are
drawn (by price), and the table says why the lines are not.

The **Guide** (popup and captures page) says, in plain words: the structure (trend and the last break of structure),
where the price is between the nearest resistance and support, the state of each line, where it sits in the last
Fibonacci leg, and the nearest levels to **watch on the next closes** (what a close above or below each would break,
and the next zone). It works the same on 1m, 3m, 5m, 15m or any other linked timeframe. It is not a buy or sell signal:
these drawings are not back-tested yet; breakouts and retests are, in the next phase.

### Manual calibration

If a chart's price labels cannot be read, press **Calibrate price scale** under its picture on the captures page,
click a price label on the scale and type its price, then a second one far from the first. The engine reads the
picture again with that scale. It is used only when the labels cannot be read, and only while the scale strip looks
the same (same picture size, not scrolled or zoomed up or down): otherwise it says so and asks you to calibrate again.
**Clear calibration** removes it.

## Patterns, harmonics and alerts (Phase 4)

Two more layers, with the same fields as every drawing:

- **Chart patterns** from the shared pattern rules that every tab of the app uses (`patterns/`, confirmed pivots and
  earlier candles only): double and triple tops and bottoms, head and shoulders, rectangles, triangles, wedges, flags,
  pennants, cup and handle, rounding bottom, VCP and Darvas box. Breakout level = the pattern's line, invalidation = its
  stop, target = the measured move.
- **Harmonics** on the swings: Gartley, Bat, Butterfly, Crab and AB=CD with the published ratio ranges. The reversal zone
  (PRZ) is where the D level from XA and the CD projection overlap; the drawing says whether price is waiting for it,
  inside it, has held (closed back out on the reversal side) or failed. Targets: 38.2% and 61.8% of A to D.

**Alerts**, judged on closes, never wicks, for every drawing's breakout level (a sloped line at its value on each
candle):

| Alert | When |
|---|---|
| BREAKOUT (harmonics: REVERSAL) | a close more than 0.1 ATR beyond the level, after a close that was not |
| RETEST | within 8 candles, a candle reaches back to within 0.25 ATR of the level and still closes on the breakout side |
| FAILED | within 8 candles, a close 0.1 ATR back on the old side: a fake breakout |

The Guide lists the alerts of the last 16 candles, each with what that kind of alert did in the back-test.

### Back-test of the alerts (after costs)

`insights/drawing_study.py`, rules and yardstick written down before the run: 120 F&O shares, the five indices and
MCX crude oil, 15-minute candles built from Dhan's five-minute ones, Jan 2024 to Dec 2026. Every four candles the
drawings are rebuilt from earlier candles only (the live code), and each alert is traded at the next candle's open:
stop half an ATR beyond the level, the drawing's own target (or 2R), out by 15:00, costs of 0.04% (indices), 0.10%
(shares) and 0.05% (crude) per round trip. An alert kind had to make money on Jan 2024 to Nov 2025 with 100+ trades
and a profit factor of 1.1; Dec 2025 to Dec 2026 was read once, after that, as a check.

| | Trades | Won | Net per trade | Profit factor |
|---|---|---|---|---|
| Jan 2024 to Nov 2025 | 682,734 | 36.8% | -0.076% | 0.75 |
| Dec 2025 to Dec 2026 | 364,019 | 36.4% | -0.081% | 0.72 |

**No alert kind made money after costs** (profit factors 0.70 to 0.81 on the first period, 0.66 to 0.88 on the second),
so every alert is shown as watch-only. Before costs they made a little (+0.01% to +0.04% per trade), less than a round
trip costs. Higher quality scores did not do better, and about a third of breakouts failed within eight candles. The
drawings are useful as levels to watch; they are not a trading system.

## On your broker's chart (Phase 5)

While a chart is watched, everything the captures page draws is also drawn **on the broker's chart itself**: period
levels, zones, trendlines, channels, pitchfork, Fibonacci, patterns, harmonics and the higher timeframes (grey). A small
bar above the chart's top-right corner shows each layer with its count: click a layer to hide or show it (remembered),
**⚙** opens the captures page (calibration, the full guide, every drawing), **AI ◉** hides or shows all of it.

- The drawing layer never takes a click: clicks go to the chart as before. Only the small bar takes clicks, and they
  never reach the page. Nothing is ever clicked or typed on the broker page.
- It is hidden at the moment of every picture, so the pictures stay exactly the broker's chart.
- Drawings are shown only while the chart on screen still matches the picture they were read from. A scroll, a zoom, a
  drag, a page scroll or a new candle hides them at once ("updating…" on the bar); they come back a few seconds later,
  when the new picture has been read. A ticking last candle does not hide them.
- Settings → "Draw the levels, zones, lines and patterns on the chart" turns it off.

**Timeframes kept in step**: the app builds the chart's timeframe and the higher ones at the same moment from the same
Dhan data (1-3m: 5m, 15m, 1h · 5-10m: 15m, 1h, 1D · 15-30m: 1h, 1D · 45m-4h: 1D, 1W · 1D: 1W, 1Mo). The Guide says
whether their trends agree ("Timeframes in step: 5m up, 15m up, 1h down, 1D up; mixed"). The captures page lists each
one's structure, nearest resistance and support (judged against the same current price) and latest alert. Their zones,
lines and key Fibonacci levels are drawn on this chart: a higher timeframe's line is placed at the fraction of its own
candle that each of this chart's candles falls in, so a 1-hour line keeps its true slope on a 5-minute chart.

## Trendline analysis (0.11.0)

**Trendline analysis** in the popup, or **Trendlines** on the chart's bar, shows only the trendlines until it is pressed again: the main and
short-term lines through swing lows and highs at any slope (uptrend, downtrend, falling support, rising resistance, flat), lines broken in the
last 20 candles that now work from the other side, the channel, wedge or triangle they make, a best-fit line with its band, and up to three
supports (S1-S3) and resistances (R1-R3), nearest first. The direction, UP, DOWN or SIDEWAYS, is a count of points that the card lists. It reads
Dhan's candles when the chart is matched to the BharatSignal app, else the candles on the picture, so it works on any chart.
Rules: `engine/trendlines.py`. Test: `insights/trendline_study.py` in the app: on 84,113 readings of 15-minute charts the direction was right a
session later 47 to 50% of the time, no better than chance, so it describes the chart and does not forecast.

Also in 0.11.0: a reading that began before you scrolled no longer brings the old drawings back, and the bar stays clickable while a picture is taken.

## Is Chrome running the new version? (0.10.2)

Chrome goes on running the old extension after an update until Reload is pressed on it. The popup now compares the two
versions and, when they differ, says so and has a **Reload the extension** button. Each picture's record keeps the version
of the extension that sent it (`extension_version`).

Reload also cuts off the copy that is already running in the open chart page. From 0.10.3 that copy takes its drawings off
the chart, and the new one removes any that are left before each picture, so F5 is not needed. Until then the old drawings
stayed, got into the pictures and were read as part of the chart.

The candle spacing is found as a rhythm over all candles (`_on_grid` in `engine/vision/candles.py`), and touching candles are
split with that spacing. An unchanged chart is not read twice; `/api/overlay` lists the frames with the same picture
(`same_frames`), so the drawings come back after Stop and Start.

A broker's chart can be a candle or two ahead of the app's candles, and its candle spacing is rarely a whole number of
pixels: both are allowed for when the picture's candles are matched to the app's (`engine/coords.py`).

## Reading only what can be seen (0.10.1)

A box over the chart pauses the pictures ("Chart covered"), also when it opens inside the chart's own frame, as Dhan's
Symbol Search does. A tag on the price scale is taken as the price only when it is in the price pane, at its own value on
the scale, and at the last candle's close (or in the candles' colour); otherwise the price is DATA INSUFFICIENT.

## Option writers card (0.10.0)

On an index or crude oil chart, and on charts of their options and futures, with the BharatSignal app running, the popup
shows whether call buildup or put buildup is heavy (nine strikes around the price, since yesterday's close and in the last
hour), which way it leans, the support (most put OI) and resistance (most call OI) with whether they are being built or cut,
and a plan with entry, stop and target on the index (`insights/expiry/buildup.py` in the app, `/api/v1/chart-link/options`).
On the index's own chart both strikes are drawn (layer `oi`), only while the chart's price agrees with the app's within
0.5%. It is watch-only: the back-test (`insights/expiry/buildup_study.py`) did not pass, so it never makes a STRONG call.
Open interest is never read or guessed from a picture: without the app the card says DATA INSUFFICIENT.

## Company card and standalone mode (Phase 9)

**Company card** (an NSE share's chart, with the BharatSignal app running): the popup shows the app's fundamental report
and its Technical Analysis combined (`insights/combined.py` in the app): company quality, fundamental and technical
outlook, valuation, market structure, the entry zone (validated support) and stop (technical invalidation), then two
separate outputs: the **investment decision** (BUY / WAIT / HOLD / SELL, long-term) and the **trading signals**
(intraday, swing, positional, exactly as the Technical Analysis gives them, watch-only after their back-test). Good
fundamentals never rescue a failed technical set-up; a bullish chart never overrides a SELL or a serious financial or
governance concern. The app never reads a company page for this: make the share's fundamental report in the app first.
A technical analysis not made today starts in the background and shows a few seconds later; when Dhan cannot be read,
the last saved analysis is used and dated.

**Standalone mode** (the app stopped, the link off, or a chart the app does not read: any broker, TradingView, options,
foreign markets): the engine draws support and resistance zones, a trendline, Fibonacci of the last leg and a guide from
the candles it read off the picture itself (`engine/standalone.py`), marked "(picture)". Candle dates, period levels,
higher timeframes and the Company card still need the app. The zone alerts were back-tested on 129 instruments
(`insights/standalone_study.py` in the app): they lost after costs on both periods (2024-25: -0.080% a trade, profit
factor 0.72; Dec 2025-Dec 2026: -0.085%, 0.69), so they are watch-only.

## Traps and trend changes (version 0.8, works on any chart)

On every picture, with or without the BharatSignal app, `engine/signals.py` checks the chart's own candles:
**traps** (a bull or bear trap: a break of the last swing that closes back inside within 3 candles; a liquidity sweep
or stop hunt: a wick through the last swing that closes back inside; overextension far from the 20-candle average) and
**early trend changes** (a change of character against the trend, RSI divergence at a new swing, with volume when the
picture shows volume bars, and compression before a move). They are drawn on a **Traps** layer on the chart and listed
in the popup. Every check uses only candles up to the one it judges.

Back-test after costs (`insights/chart_signals_study.py` in the app, 129 NSE shares, indices and crude, 2024-2026, rules
fixed before the run): on 15-minute candles every check lost money, and skipping breakouts that had an opposing warning
did not make them better. On daily candles held up to 10 days, a bear trap and a sweep of the lows (both bought) passed
on 2024-25 (+0.40% and +0.29% a trade, profit factor 1.20 and 1.15) but were weak or flat on Dec 2025-Dec 2026 (+0.10%
and 0.00%); they still did better than buying on any day. No check can see a trend before it starts: treat these as
warnings to read, not signals, except where the popup says the check passed on daily charts.

## How often it looks

| Setting | Default | What happens |
|---|---|---|
| Look at the chart | every 5 s | A small grey copy is compared with the last one (visual change check). |
| Small change (a candle ticking) | sent at most every 15 s | For quick preliminary reading. |
| Big change (new candle shifts the chart, zoom) | sent at once | |
| New symbol, timeframe or chart area | sent at once | Detected from the page labels within about a second. |
| Nothing changed | a picture at least every 60 s | Keeps the engine's view current. |

The engine saves the newest picture of every chart, plus a history picture at most once a minute and on every big
change. Identical pictures are not saved twice.

## Full test (optional)

`RUN_FULL_TEST.bat` also runs the real extension in Edge or Chrome against pages shaped like TradingView, Kite (chart
in a frame), Groww (chart in another site's frame) and Dhan (SVG chart), and checks that the picture is exactly the
chart, that account text is never read, that another tab in front pauses watching, and that a missing permission
is reported. It also opens a canvas chart drawn from known prices and checks the engine's reading against those
prices, and presses Engine Off and Engine On in the popup. It installs Playwright the first time.

## Folder

| Path | What it is |
|---|---|
| `extension/` | The Chrome/Edge extension (Manifest V3). Load this folder unpacked. |
| `engine/` | The local engine (Python, FastAPI) on port 8777. |
| `data/` | Pictures and the small database (made on first start, not uploaded anywhere). |
| `tests/` | Checks run by setup; `tests/js` needs Node.js and is skipped without it. |
| `SETUP_CHART_READER.bat` | Install or update on this PC. |
| `START_CHART_READER.bat` | Start the engine (or press Engine On in the popup). |
| `STOP_CHART_READER.bat` | Stop the engine (or press Engine Off). |
| `tools/native_host.py` | The Engine On helper: Chrome/Edge may ask it only to start the engine or say whether it runs. |
| `RUN_FULL_TEST.bat` | All checks including the real-browser run. |

Settings for the engine (optional environment variables): `CHART_READER_PORT` (8777), `CHART_READER_DATA`
(the `data` folder), `CHART_READER_KEEP_DAYS` (7), `CHART_READER_MAX_MB` (1500), `CHART_READER_APP_URL`
(`http://127.0.0.1:8765`, the BharatSignal app; addresses on this PC only), `CHART_READER_APP_LINK` (`0` turns the
link off), `CHART_READER_OPENING` (15). If you change the port, change the
engine address in the extension's Settings too.

## Next phases (each waits for your approval)

Done in drawing-engine Phase 2: the chart coordinate system (price and time to pixels, matching to Dhan's candles,
manual calibration) and the period levels with SHOW/HIDE. Done in Phase 3: zones, trendlines, channels, pitchfork,
Fibonacci and the guide, on any minute or hour timeframe. Done in Phase 4: chart patterns and harmonics, breakout,
retest and failed-breakout alerts on closes, and their back-test after costs (none made money). Done in Phase 5: the
drawings on the broker's chart with SHOW/HIDE, and the higher timeframes kept in step. Phases 6-8 (in the app): the
institutional fundamental engine. Done in Phase 9: the Company card (technical + fundamental combined) and the standalone
picture-only mode. Done in Phase 10: the INSTITUTIONAL RESEARCH dashboard in the app and, in this extension, the trap and
trend-change checks on any chart. Next: Phase 11, QA.

3 · indicators ·
4 · Smart Money engine · 5 · several timeframes · 6 · options and expiry · 7 · trade decision and risk ·
8 · floating dashboard and alerts · 9 · back-test and trade journal (Dhan candles through the BharatSignal app for
NSE shares, the four indices and MCX Crude Oil, results after costs) · 10 · reliability and security testing.
