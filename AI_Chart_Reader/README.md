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

1. Copy the whole `AI_Chart_Reader` folder to the PC (for example `C:\AI_Chart_Reader`).
2. Double-click `SETUP_CHART_READER.bat`. It finds Python 3.11–3.14 (or tells you the one command to install it),
   makes its own `.venv`, installs the packages (about 200 MB, a few minutes the first time: the picture reader
   needs OpenCV and the OCR models), runs the checks, sets up the **Engine On** switch for Chrome and Edge, and puts
   the extension folder name on the clipboard.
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
   `STOP_CHART_READER.bat`. Monitoring stops first; saved pictures stay.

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
finer prices. The right-most candle may still be forming. Times of single candles are not read yet (only the
printed time labels).

Measured on charts with known prices (light, dark, Kite-style, log scale, small font, JPEG): mean error 0.25–0.5
pixel for open/high/low/close on PNG pictures, about 1.8 pixels for wicks on JPEG; current price read exactly
wherever a tag was shown.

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
(the `data` folder), `CHART_READER_KEEP_DAYS` (7), `CHART_READER_MAX_MB` (1500). If you change the port, change the
engine address in the extension's Settings too.

## Next phases (each waits for your approval)

3 · indicators and the drawing engine (trendlines, channels, previous week/day levels, zones) ·
4 · Smart Money engine · 5 · several timeframes · 6 · options and expiry · 7 · trade decision and risk ·
8 · floating dashboard and alerts · 9 · back-test and trade journal (Dhan candles through the BharatSignal app for
NSE shares, the four indices and MCX Crude Oil, results after costs) · 10 · reliability and security testing.
