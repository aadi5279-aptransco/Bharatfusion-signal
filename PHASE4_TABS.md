# Phase 4 · Market Insights

## Update an existing Windows installation

1. Use **Logout / Exit** in the running application. Download the ZIP of this revision. Extract it into a separate temporary folder such as `H:\BharatSignal_Update_Phase4`. In the extracted files, open the folder containing `UPDATE_PHASE4.bat` and `web`.
2. In that folder's File Explorer address bar, type `cmd` and press Enter. Run:

   ```bat
   UPDATE_PHASE4.bat "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   ```

   The argument is the existing application folder containing `.venv`, `insights` and `START_INSIGHTS.bat`. The updater copies changed source files, saves the previous versions under `update_backups`, installs the existing Phase 3 model dependencies, runs offline checks, and rebuilds the web interface. A repeat installation of identical source creates no source backup. Local databases, settings, and credentials stay in place. Wait for **Phase 4 installed and checked**. If a step fails, keep its first error and rerun the updater after correcting it.
3. Launch `START_INSIGHTS.bat` in the installed folder. Open the address printed by the launcher (default `http://127.0.0.1:8765`). Press **Ctrl+F5** once.
4. Open **Dashboard** for market context, **Scanner → Pattern evidence** for symbol-level results, and **Track Record → Signal outcomes after costs** for paper results. Expand **Why this setup**. Each chart is timestamped in IST. Qualified, tradeable conditional scenarios show their own entry, SL, T1, T2 and T1 reward/risk.
5. To repeat the checks, open Command Prompt in the installed folder and run `PHASE4_CHECK.bat`. The check includes Phase 3 research and Phase 2 pattern checks. Then it runs the tab integration tests and a timed 5,000-row scanner query. It finishes with **Phase 4 offline checks passed**. A broker login and open market are unnecessary for these checks.

On a new Windows PC, extract the full revision to its permanent installation directory. Install 64-bit Python 3.11 with the Python launcher and PATH option, and Node.js 22 LTS with npm. Run `INSTALL_INSIGHTS.bat`, then `.venv\Scripts\python.exe -m pip install -r requirements-phase3.txt` and `PHASE4_CHECK.bat` from the application directory. Set the local Dhan and holiday settings as described in `INSIGHTS_README.md` and start the application. Use the updater for an existing installation.

## Where results appear

| Tab | Evidence and behavior |
| --- | --- |
| Dashboard | Timestamped GIFT Nifty, India VIX, institutional net flows and available global/news cues. Breadth identifies the covered sample. Deduplicated opportunities prioritise eligible model issues and confirmed rule setups. |
| Scanner | The selected cash universe can run in a single background job or batches. Filter completed-chart detections by name, direction, timeframe, confirmation, score and model probability. Sector and F&O status and a turnover proxy can be combined. The query is paginated and exports the filtered rows. Expand patterns in the Pattern evidence view. |
| Positional | Completed daily/weekly shapes, positive 20-session return relative to NIFTY, ATR stop and an event-checked five-session holding window. Older ideas remain monitoring records. |
| Analyse | Search an index or stock. Closed-chart pattern markers and available price levels appear on its chart. Underlying and ATM option plans identify the priced instrument. An issued model decision can show its probability interval and published factor contributions. |
| Premarket analysis | Prior-session chart evidence and source observations available by 08:00 IST. The date-labelled watchlist and later five-minute BUY/SELL confirmations have independent clocks. |
| Intraday | Checks the saved liquidity shortlist on completed 5m/15m bars. Qualifying pattern plans use volume, VWAP, ATR and an eligibility check. Fresh cash entries end at 14:45 IST. Square-off review starts at 15:00. |
| BTST | Closing strength and delivery, historical downside gaps, dated surveillance/circuit and earnings/corporate-event checks. The entry window is 15:00–15:25, subject to the cash instrument's verified continuous session. |
| FII Stock Deals | Verified disclosed buy/sell deals retain the trade date. Check that date's chart, receipt source and any model observation for the same instrument and session. Age is elapsed time since the trade. |
| Index Options | ATM CE/PE premium entry, recent option quote, SL and targets with mapped contract and lot. Shows chain PCR, max pain, time-decay risk, full-premium funding and dated IV percentile when available. |
| F&O Stocks | Up to eight qualifying stocks, four price/OI regimes, expiry/lot, ban and circuit clearance, turnover, spread and premium checks. The scanner matches front and next expiry futures OI on the same completed candle. |
| Swing Trades | 3–15-session review, relative strength, ATR stop, a confirmed pattern and dated event checks through the horizon. |
| Multibagger | Requires a completed weekly/monthly base breakout and passing liquidity, surveillance, ROCE, debt, promoter holding, pledging and operating cash flow. |
| Track Record | Immutable issued rule plans and simulated outcomes. Groups by tab, pattern and model. Net win rate, expectancy and maximum drawdown use resolved returns. The separate model portfolio reports its observed forward results. |

The model's probability belongs to a specific registered decision, instrument and holding period. **Unavailable** means its probability has no supporting decision. A rule score of 80 is a rule score out of 100. Only approved model issues with a positive net opportunity score can display a model probability. Missing or expired context appears explicitly. Individual Dhan entitlements, publication times and paper-forward results depend on the installation. Open-market execution, exchange availability and brokerage margin are separate from these offline checks.

## Dated source inputs

On **Dashboard → Add dated market or risk evidence**, import a JSON array. Use each real source document's timestamps in ISO-8601 with timezone and its HTTPS URL. The API uses segment and Dhan security ID for instrument facts and `MARKET` for market observations. `asof` is the event time, `published_at` is the first time the evidence was available, and `expires_at` is the end of validity. Conflicting values published for the same subject and field at the same instant are rejected. A newer expired observation cannot revive an older one. The example below illustrates the file shape with fictitious data.

```json
[{
  "subject": "NSE_EQ:123456789",
  "asof": "2026-11-20T09:20:00+05:30",
  "published_at": "2026-11-20T09:22:00+05:30",
  "expires_at": "2026-11-20T15:30:00+05:30",
  "source": "https://example.org/dated-notice",
  "fields": {"circuit_locked": true}
}]
```

| Subject | Accepted fields |
| --- | --- |
| MARKET | india_vix, gift_nifty, fii_net_cr, dii_net_cr, news, global_cue |
| Cash identity | asm, gsm, circuit_locked, fo_ban, result_in_window, corporate_action_in_window, coverage_through, cas_eligible, sector, front_oi, next_oi |
| Exact trading instrument | lot_size, tick_size (rupees), margin_per_lot (rupees), iv_percentile (0–100), fees |

Use Boolean values for restrictions and YYYY-MM-DD for coverage_through. Missing evidence stays unknown. Event coverage should extend to the actual holding horizon. Funds for buying a long option are the premium times the dated lot size. IV percentile uses a dated import or at least 20 earlier daily observations for the same option contract. The round-trip fee estimate prices an illustrative one-lot exit at T1. Contract-specific fees use the dated Fees schema in `insights/alpha/research.py`; NSE cash uses the reviewed tariff for the trade dates. Paper replay works from the actual issue time, starts on the next eligible 5m candle, processes stop first on ambiguous candles and excludes unresolved or unpriced positions from net-return statistics. Actual trades and broker confirmations are outside this ledger.

## Performance verification

From the project root run `python tools/benchmark_phase4_scanner.py`. The fixture creates 5,000 synthetic cash symbols in a temporary SQLite database, with 2,500 matching the filter. Seven queries cover loading, filtering on the same detection, sorting, and fetching page two. Each has a one-second budget. A second fixture exports all 17,000 matching simulated listings and verifies the final symbol. The scanner separately reports its actual Dhan scan duration and coverage. Fetch time depends on instrument count, timeframe, cache and provider limits.
