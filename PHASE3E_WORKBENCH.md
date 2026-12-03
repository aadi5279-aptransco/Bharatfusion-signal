# Phase 3 research workbench and historical data verification

This update advances Phase 3; it does not complete the requested alpha engine.
There is no approved model, probability, profitable backtest or live AI signal.

## Implemented

- Prepare saved NSE cash 5-minute snapshots without Dhan requests.
- Replay the shared /patterns engine on successive past-only windows.
- Exclude the reserved holdout period and uncertain CAS tail intervals.
- Retain the first appearance of each geometry; no retrospective replacement.
- Store immutable reports bound to dataset hash, configuration and source hash.
- Inspect pattern context and 30 supporting OHLCV candles in Model Health.
- Confirm, reject or mark uncertain with a reason; retain review corrections in
  an append-only history. Repeating the same latest review is idempotent.
- Reserve a holdout boundary per snapshot before replay; later requests cannot
  move it to inspect that snapshot's reserved period.
- Download reports and review history as JSON.
- Keep training, promotion and order placement disabled.

## Phase 3 development status

| Requirement | Status |
| --- | --- |
| Snapshot capture, quarantine, immutable storage, CAS audit | Implemented within documented scope |
| Shared-engine weak labels and human review queue | Implemented in this update |
| Label/cost/purged-fold/logistic primitives | Implemented, not a validated end-to-end trained model |
| Historical closing-auction eligibility | Checks the dated NSE EQ security master and counts the expected five-minute candles for the capture window |
| Historical corporate actions | Compares the full research-window filing query with saved session checks and tests raw and mechanical split/bonus price ranges. Announcement timestamps and dividend-adjusted returns require further evidence |
| Cash intraday costs | A date-bounded estimate shows charges on an ordinary NSE EQ round trip under Dhan’s published standard tariff. Contract-note reconciliation is pending. |
| Point-in-time universe, eligibility and tick/lot histories | Further verification required |
| Historical outcome replay | Verified NSE cash sessions support simulated next-bar fills, costs and exit reasons |
| Benchmark comparison | Single-report and separate-period rule, random-entry, same-equity buy-and-hold and Nifty price-index comparisons. A logistic filter needs sufficient eligible earlier labels. |
| Fixed-rule execution and concentration stress tests | Twelve fixed presets, leave-one-session-out results, realised drawdown and removal of the highest-ranked 5% of trades. |
| Multi-stock walk-forward diagnostics | Compares saved equity replays, counts distinct stock sessions, excludes reserved dates across equities, and tests a fixed earlier-data logistic filter when enough history exists. |
| CNN/Transformer/tree models, regime models and bandits | Still pending |
| Probability calibration and uncertainty | Fixed historical sigmoid calibration, daily-block outcome sets and net-R intervals with later-date coverage measurements. |
| CPCV, DSR/PBO and paper-forward calibration | Still pending |
| Automated outcome resolution/failure analysis/retraining | Still pending |
| Champion/challenger paper-forward promotion/rollback | Still pending; requires elapsed market evidence |

Human reviews concern pattern geometry only. They cannot certify broker data,
instrument eligibility, costs or trade outcomes. No profitability claim follows
from code tests or a confirmed geometry label.

## Install on the existing Windows application

1. Close the application using Logout / Exit.
2. Download this branch ZIP and extract it separately from the installed app.
3. Open the extracted folder containing insights, tools and web. Type cmd in
   File Explorer's address bar and press Enter.
4. Run:

   ```bat
   "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights\.venv\Scripts\python.exe" tools\install_fii_holdings_update.py --project "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   cd /d H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights
   PHASE3_CHECK.bat
   ```

5. Wait for `Phase 3L offline checks passed.` at the end of the test run.
6. Build and start, one command at a time:

   ```bat
   cd web
   if not exist node_modules\.bin\vite.cmd npm ci --no-audit --no-fund
   npm run build
   cd ..
   START_INSIGHTS.bat
   ```

7. Refresh the browser with Ctrl+F5. Open Model Health.

The updater backs up the previous versions of changed source files. An identical reinstall uses no additional backup space. Credentials and datasets.sqlite are not changed. New reports
use research/workbench.sqlite under the existing application data directory.

## Use the existing RELIANCE snapshot

1. Under Research preparation and pattern review, select the 288-candle
   RELIANCE snapshot ending 23 November 2026.
2. Choose 23 November 2026 as the holdout start. That reserves that session;
   the 18, 19 and 20 November research sessions should contribute 216 candles
   if the snapshot matches the supplied screenshot.
3. Click **Prepare research report** once in Model Health. A separate local
   worker reads the saved snapshot during or after market scans. The form
   shows the number of candles processed and opens the report when it is saved.
4. Expand a detection, inspect its context and supporting candle table, write
   a reason, then choose CONFIRM, REJECT or UNSURE.
5. Zero detections is a valid outcome. No sample pattern is inserted to make
   the screen appear successful.
6. Download the JSON report if desired. Saved reports can be reopened without
   rerunning the analysis. Previous review decisions remain in the history.

If you leave the page, return to Model Health in the same browser tab to
reconnect. If the application was restarted, look in **Saved reports** first.
If the report is absent, select the same snapshot and holdout date and submit
once. One report runs at a time and two more can wait. Repeating an active
request with the same inputs opens its existing job.

Opening `/api/v1/market-insights/research/prepare` in the address bar sends a
GET and shows instructions (HTTP 405). Only the form's POST starts preparation.
The repeated notification, health and Model Health GETs in CMD are routine
background updates. The form displays the status of your specific report.

## Phase 3F historical data verification

1. Install from the tested revision with the Windows commands above. Run `PHASE3_CHECK.bat` and look for `Phase 3L offline checks passed.` Rebuild the web interface.
2. Open **Model Health** and open an existing entry under **Saved reports**. Original reports and their holdout reservations are reusable.
3. Under **Historical data verification**, select an observed research session and click **Check NSE records**. For the 288-candle RELIANCE example with a 23 November holdout, choose 18, 19 or 20 November 2026.
4. Review the four results. **Cash-market bounds** matches the security ID and EQ series plus the ISIN, ticker or full company name. It compares the saved range and summed volume with NSE's final daily totals. Opening and closing auctions can contribute to those totals. Matching bounds alone cannot certify each five-minute candle.
5. **Closing-auction eligibility** checks `ElgbltyClsgAuctnSsn` in the dated NSE cash security master. It pairs the security ID, EQ series, ticker and ISIN with the cash bhavcopy. Under the split-session regime a full regular day has 72 five-minute slots for an eligible stock and 75 for an ineligible one. The receipt counts expected, present and missing slots within the actual capture window and lists extra timestamps separately. A missing or conflicting master keeps the November grid unresolved.
6. **Dated derivatives evidence** reports a traded stock future for that underlying and date when the NSE file supplies one. A missing trade leaves eligibility open. Intraday halts, bans and surveillance require separate evidence.
7. **Corporate actions** checks the dated NSE EQ ex-date query using the matched ticker and ISIN. A matching filing needs adjustment review. An empty query is recorded as such. Loading an action does not establish its announcement time or Dhan's price adjustment basis.
8. Expand **Source record** to see the requested URL and SHA-256 of returned bytes when available. Each explicit attempt saves a small receipt in `research/nse_session_evidence.sqlite`. Reopening a report reads saved checks. **Download saved session checks** exports a small JSON with the latest receipt for each checked day. The selected date always precedes the holdout, and NSE end-of-day evidence is for retrospective research. There is no call to Dhan or automatic training.

To check a downloaded JSON privately in CMD from the installed application folder, replace the example filename with your downloaded report and run:

```bat
.venv\Scripts\python.exe -m insights.alpha.report_check "%USERPROFILE%\Downloads\research-example.json"
```

The summary checks the saved report ID, counts, review references and the timing of chart excerpts. It groups matching five-minute bars across overlapping excerpts before summing volume and flags conflicting copies. Only the candles represented by detections can be reconstructed from an export. A consistent export can still contain weak pattern labels. Review notes are separate from the content hash. This command does not contact a server.

To rerun the independent public source check on Windows, the following commands query the three November sessions with no broker credentials. The regular offline suite can run without network access.

```bat
set BHARATSIGNAL_CHECK_NSE_ARCHIVES=1
.venv\Scripts\python.exe -m unittest insights.tests.test_nse_archive_integration -v
set BHARATSIGNAL_CHECK_NSE_ARCHIVES=
```

Exchange publications: [NSE equity reports](https://www.nseindia.com/all-reports), [CAS security-master field specification](https://nsearchives.nseindia.com/content/circulars/CMTR73845.zip), [derivatives reports](https://www.nseindia.com/all-reports-derivatives), [corporate actions](https://www.nseindia.in/companies-listing/corporate-filings-actions), [CAS applicability FAQ](https://nsearchives.nseindia.com/web/mediaattachment/2026-10/FAQs_on_Closing_Auction_Session_CAS_in_the_CM_and_changes_in_FO_Segment_ver3_20261023220345.pdf).

## Phase 3G price adjustments and intraday charges

1. In **Model Health → Saved reports**, open your existing research report. The 3F session checks already saved on this PC are reusable.
2. Under **Historical data verification**, use **Check NSE records** for any research dates still missing a matched EQ identity. Then click **Review price adjustments**. It checks corporate actions across the entire interval from the first observed date through the last research date. This includes intervening dates without candles.
3. Review each session’s saved and exchange ranges. **Exchange ranges match** means both extremes agree on each complete continuous grid. A narrowed range, unsupported filing, changed ISIN, incomplete grid or conflicting source is flagged for review. For unambiguous bonuses and face-value splits the report checks both original and share-adjusted ranges to the last research date. The ex-date itself uses the new basis. Dividends, rights, reorganisations and ambiguous terms need individual review.
4. **Download price review** exports the findings, source hash and linked session receipt IDs. The original research JSON retains its content ID. Reopening the price review reads the saved result. Checks that query NSE can run after market hours with internet access.
5. Select a checked research date. In **Intraday cost estimate** enter hypothetical buy price, sell price and shares, then click **Estimate charges**. The UI shows gross P&L, the charge on each leg and P&L after charges. Slippage, auto square-off and personalised charges are outside this two-order illustration. The reviewed statutory window is 1 April to 1 December 2026. Historical account tariffs require a contract note.
To compare two downloaded research JSON files privately, run the following in the installed folder. The first filename is the newer download. The checker recognises the original research report, a session-check bundle and a price review. Different export types can refer to the same report. Only two research exports can establish a change to human review history.

```bat
.venv\Scripts\python.exe -m insights.alpha.report_check "%USERPROFILE%\Downloads\research-95150c6c(1).json" --compare "%USERPROFILE%\Downloads\research-95150c6c.json"
```

A matching daily range and the fee illustration do not unlock training. The next stage can use independently verified instrument eligibility, execution assumptions and realised outcomes.

Sources for the cost estimate include [Dhan’s standard tariff](https://dhan.co/pricing/), the [dated NSE exchange and IPFT circular](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf) and the [statutory STT circular](https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf).

## Phase 3H historical equity outcome replay

1. Follow the Windows update procedure above. In the installed folder run `PHASE3_CHECK.bat` and rebuild the web interface. The updater backs up only the installed source files it replaces.
2. Open **Model Health → Saved reports**, then open your existing report. Under **Historical data verification** select a pre-holdout research session.
3. Under **Historical outcome replay** click **Verify eligibility and replay**. The first run uses the internet to check public NSE files. An existing session receipt is reused, and missing session evidence is fetched on demand. The market can be closed.
4. Read each row for its pattern names, direction, signal and fill times in IST, simulated entry, stop, target, exit, reason, estimated charges and net rupees. A completed session with zero confirmations has no simulated return. **Replay blocked** gives the specific data issue. Reopening a saved replay works offline. **Download saved replays** includes the latest saved result for every checked date in that report.
5. To check a downloaded outcomes file, run `.venv\Scripts\python.exe -m insights.alpha.report_check "%USERPROFILE%\Downloads\outcomes-XXXXXXXX.json"` from the installed folder. Substitute the report ID prefix from the filename.

The session must have a complete dated NSE cash grid, matching unadjusted daily price extremes and a clear ex-date check. The prior session’s normal-market master supplies the tick, board lot and initial operating range. The prior regulatory file must identify an active EQ listing with clear indicators. Market-wide F&O position bans apply to derivatives. This simulator covers cash equity. NSE can revise operating ranges during the day. Candles touching the initial range are treated conservatively. Historical order-book depth, broker MIS availability, account-specific charges and actual fills are unknown.

The shared deterministic engine sees candles through each decision time, with a fresh warm-up each session. Multiple confirmed patterns in one direction share a single candidate. Opposite directions or an open position skip the new entry. The 100-share simulation uses the next five-minute open, adverse slippage of 2 bps plus 20 bps times the square root of volume participation, a 1% participation cap and tick-rounded ATR barriers. These are standardised research exits. The exit timestamp identifies the close of the candle containing the simulated exit. The simulator uses the stop first if one candle touches both barriers. After at most 12 bars it exits at the close, with a shorter window near the 15:05 IST deadline. An unsupported fill or inadequate candle liquidity leaves the outcome unresolved. End-of-day exchange records are used only to validate the research input.

NSE describes the following-session applicability of REG1 in its [surveillance circular](https://nsearchives.nseindia.com/content/circulars/SURV67801.pdf). Dhan publishes its cash square-off timing in its [risk policy](https://dhan.co/risk-management-policy/).

## Phase 3I historical benchmark comparison

1. Install the update, run the offline checks, rebuild the web interface and start the app using the Windows steps above.
2. In **Model Health → Saved reports**, choose **Open** beside the equity report to evaluate. Under **Historical benchmark comparison**, leave **Earlier reference report** at **This report only**, then click **Compare benchmarks**.
3. If the app lists dates, click **Prepare missing replays and compare**. It processes one session at a time and displays its date. The first comparison needs internet access for dated NSE records and may run after market close. If an eligibility check is blocked, read its reason under **Historical outcome replay**, retry the dated check once the source is available, then rerun the comparison.
4. Read the four stock benchmarks and the separate Nifty 50 market return. Select **Method and source records** for the starting value, assumptions and exchange sources. **Download benchmark comparison** saves the results and input hashes as JSON. Reopening the report reads the saved comparison offline. The app flags evidence that changed since the comparison.
5. To compare separate historical periods, save an earlier snapshot of the **same equity** under **Save research history**. For example, with the November 18–20 evaluation, choose RELIANCE, 10 calendar days, and **Historical end date** 6 November 2026. The end date refers to 15:40 IST. Click **Save Dhan snapshot**, choose that new snapshot under **Research preparation and pattern review**, set its holdout to 5 November 2026, and click **Prepare research report**. Reopen the original, later report, select the earlier report in the dropdown, and click **Compare benchmarks**.
6. Both capture windows, including their reserved periods, must be disjoint. The comparison checks the app’s saved holdout reservations for the same security. A report with too few earlier outcomes can still be used for a historical comparison. The logistic filter needs 40 resolved earlier trades with at least five positive and five nonpositive outcomes after costs. Label resolution must precede the evaluation by at least 24 hours. A historical diagnostic fit discards its coefficients after calculating the result.

| Result | Interpretation |
| --- | --- |
| Shared pattern rules | Uses complete dated replays with next-bar entry, common risk rules and 100 shares per trade. If fills are unresolved, full-period net return is unavailable. |
| Random entries | 64 reproducible paths each schedule two attempts per day using date, security and path number. They use the rule replay’s exits, fees and liquidity limits. The table shows completed path counts. Missing outcomes can widen the median range or make it unavailable. |
| Buy and hold | Buys 100 shares at the first session’s 09:20 open and exits at the close of the 15:00 candle on the last date. The estimate uses adverse slippage, tick rounding, dated charges and the ordinary delivery tariff for overnight positions. Uncertain corporate actions or unsupported fills make this comparison unavailable. |
| Logistic filter | Uses only earlier outcomes and features available at decision time. It filters candidates before simulating positions in the later window. |
| Nifty 50 price index | Shows the gross change from the first session’s official index open to the last session’s official close. This reference uses different hours from the stock simulations and excludes fund expenses and transaction costs. |

Stock returns use a shared reference value of 100 shares at the first five-minute close. The comparisons have different exposure durations. The app shows restricted fill coverage and preserves each report’s holdout. Evidence for a deployable model still requires broader data, statistical tests and a paper-forward trial.

The Nifty records come from [NSE’s historical index reports](https://www.nseindia.com/reports-indices-historical-index-data). The overnight example uses [Dhan’s standard delivery tariff](https://dhan.co/pricing/).

## Phase 3J cash-equity rule stress test

1. Use the Windows update instructions above. The final line from `PHASE3_CHECK.bat` begins with `Phase 3L offline checks passed.` Rebuild the interface and start the application.
2. Open **Model Health → Saved reports** and open the same report you used for the benchmark. Under **Historical benchmark comparison**, your saved result appears automatically. If you have never run it for that report, use **Compare benchmarks** first. If a date, reservation or source receipt has changed, refresh the benchmark before running a stress test.
3. Below the benchmark, click **Rule stress test → Run stress tests**. This calculation runs locally on saved five-minute data and works after market close. The app first reproduces the original rule outcomes for each date and checks them against the saved benchmark. It uses only the later evaluation window when the benchmark references two reports.
4. Read the **Net after charges** and **Mean net R** columns together with **Completed trades** and **Unresolved**. The twelve scenarios are fixed in code. They include the original, double fees, double slippage, both together, a five-minute delay, four stop or target changes, and three alternative sizes. Each run applies the same opening decisions, dated board lots, available volume, entry cutoff, tick rounding and stop-first handling. The stop and target use the ATR known at the original decision. Increasing slippage or quantity can make an otherwise valid fill impossible to verify. Full-period net, expectancy and drawdown require every attempted trade to be accounted for.
5. **Session results and concentration** shows each day and the total from all other sessions. The top-5% test removes the highest net-R trades, rounds the number removed up to a whole trade, and breaks ties by earlier signal time. **Gains and losses on completed trades** groups the original fills by direction, exit reason, year or co-occurring pattern combination. **Execution assumptions and skipped signals** explains capacity rejections, overlaps and unsupported fills. Drawdown is the largest decline in cumulative realised net rupees from an earlier peak within this sample.
6. Click **Download stress report** to export the exact result on screen. Reopen the report in Model Health to see the saved stress test. The benchmark and stress test have separate content hashes. To check your two downloaded files locally, substitute their actual filenames in this command.

```bat
.venv\Scripts\python.exe -m insights.alpha.report_check "%USERPROFILE%\Downloads\stress-XXXXXXXX.json" --compare "%USERPROFILE%\Downloads\benchmarks-XXXXXXXX.json"
```

With matching files the checker prints `MATCHING_BENCHMARK`. A clean single-report stress test describes that security and period. Broader market, sector and regime evidence, statistical validation and paper-forward testing remain separate work.

## Phase 3K multi-stock validation

1. After installing, open **Model Health → Multi-stock validation**. Select a saved report with **Stress test saved**, then click **Run validation**. A single report works. A saved result can be reopened under **Saved validation reports** after restarting.
2. To add another stock, choose the existing report under **Date template**, enter an NSE cash symbol under **Additional stock**, then click **Add and verify stock**. The app requests Dhan history with the original cutoff and lookback, reserves the same holdout, and prepares the dated NSE checks, replays, benchmark and stress test. The market can be closed. This step needs data access. If a source is unavailable, read the stock/date message and retry **Verify selected reports** once the source returns.
3. Select the reports to include and click **Run validation**. This calculation runs locally on the saved data. Identical stock sessions count once, using ISIN and trading date. Conflicting copies require review. A reserved holdout date in any saved equity window is excluded across the study. Adding stocks on the same dates increases cross-sectional coverage. An earlier nonoverlapping period adds time coverage.
4. Read **Combined net**, **Mean per trade**, and **End-of-day drawdown**. Drawdown here measures the largest fall between cumulative end-of-day balances. Each stock simulates the same original share quantity independently. The rupee total does not model a shared capital or margin limit. The stock table shows the total that survives when each stock is removed. Missing fills suppress complete-period totals in the affected scenario.
5. **Walk-forward validation** fits the fixed logistic comparator only when at least 40 earlier resolved labels exist, with at least five profitable and five nonprofitable. A complete earlier trading day must finish more than 24 hours before test open. All stocks on a date enter the same block of up to five subsequent dates. Earlier unresolved trades are counted separately and excluded from fitting. The report compares rules and filter on identical eligible test dates. A short history displays the actual count and reason.
6. **Download validation report** saves the exact displayed result. Its source receipts can be checked offline using the actual two downloaded filenames.

```bat
.venv\Scripts\python.exe -m insights.alpha.report_check "%USERPROFILE%\Downloads\validation-XXXXXXXX.json" --compare "%USERPROFILE%\Downloads\stress-XXXXXXXX.json"
```

A matching source returns `MATCHING_STRESS_SOURCE`. The saved report and source hashes stay local. The Phase 3L check below adds historical probability diagnostics. Model approval and paper-forward performance require separate evidence.

## Phase 3L probability and uncertainty

1. Install the update using the Windows procedure above, run `PHASE3_CHECK.bat`, build the web interface, and open **Model Health → Multi-stock validation**.
2. Select a verified report and click **Run validation**. Read **Probability and uncertainty → Dates and sample sizes**. An older Phase 3K receipt opens with its original figures. Running validation saves a separate version containing the probability analysis.
3. For additional dates, choose a stock under **Date template** and click **Add earlier history**. The app captures 14 calendar days ending at 15:40 IST on the most recent ordinary weekday before that template's window begins, skipping published holidays. It reserves that final date as a holdout and checks the earlier sessions through the existing Dhan and NSE workflow. The template advances to the earlier report once verification succeeds. Repeating the original template can reuse the saved earlier report. Source checks can run after market hours.
4. Click **Run validation** with the desired periods selected. The table shows how far each stage has progressed. **Download validation report** includes the probability results, dates, inputs and reference scores. Use the same local export-check command as in Phase 3K.
5. Once later test results are available, compare Brier score and log loss for the original model, the calibrated model and the historical base rate. Lower values indicate smaller errors. **Calibration by probability band** compares mean predictions with the proportion of profitable trades in each of five bands. **Historical trade predictions** lists each attempted test trade, its decision time in IST, probability, outcome set and net R interval. Page through the table to see older predictions.

| Stage | Data used and purpose |
|---|---|
| Model fit | Earliest dates with 40 resolved rule trades and at least five of each outcome. This reuses the Phase 3K minimum for the fixed logistic model. Net R above zero is profitable. Flat and losing trades form the other class. |
| Probability calibration | The next eligible dates with at least 20 resolved trades, including five in each class. A two-parameter sigmoid fits the original scores with a fixed slope penalty of 0.01. These minimums allow a small diagnostic fit. Its quality is measured on later dates. |
| Uncertainty reference | Nine subsequent active trading dates. At 90% nominal coverage, nine is the smallest number of date blocks giving a finite empirical rank. Each date contributes its worst classification score and absolute net-R error across stocks. An unresolved attempt on a reference date allows both classes and an unbounded R error for that date. |
| Later test | All subsequent eligible dates. The fitted model, sigmoid and uncertainty thresholds are frozen. The report measures errors on resolved predictions and coverage on both individual trades and fully resolved dates. |

The last session in each fitting stage must close more than 24 hours before the next stage opens. Dates set aside by this rule are shown in the report. The reserved final holdout stays outside every stage. A trade's features use candles through its decision close. Unresolved test attempts retain their issued predictions and are counted separately.

The expected net R combines the model-fit sample's mean profitable and nonprofitable returns using the calibrated probability. The outcome set and return interval use separate date-level conformal thresholds. The set can contain either class, both classes, or neither. The two 90% targets are assessed separately. Time dependence and changes in market conditions can invalidate nominal coverage. The table records what happened in the later sample. Phase 3L writes a historical report to Model Health. Fitted coefficients are used for that study. The research permission flags continue to apply to live model training and promotion. Live model approval, multiple-testing controls and a paper-forward track record remain pending.

The methodology follows [probability calibration and reliability diagrams](https://scikit-learn.org/stable/modules/calibration.html) and [split conformal prediction](https://arxiv.org/abs/2107.07511).

## Limits

- At most 1,000 pre-holdout candles, 2,000 detections and a 300-bar rolling window.
- The original weak-label report leaves entry, stop and target empty. The separate replay receipt carries simulated levels for confirmed candidates.
- Default tick handling is diagnostic, not verified historical tick evidence.
- Pooled validation excludes reserved dates from every saved cash-equity snapshot. A separately frozen final model evaluation and paper-forward period are still required.
- SQLite triggers prevent ordinary updates/deletes but are not tamper-proof
  against an administrator rewriting the database.
- Per-day receipts record dated corporate-action query results. Historical adjustment factors, the point-in-time universe, trading eligibility and trading costs still require independent verification.

## Validation

Run PHASE3_CHECK.bat for research, patterns and application regression checks.
New cases cover holdout price exclusion, session-tail exclusion, first-seen
deduplication, immutable reservations, review history, SQLite cleanup, API
guards and lock release. The frontend is checked with npm run build.
