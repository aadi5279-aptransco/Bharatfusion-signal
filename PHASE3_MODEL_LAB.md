# Phase 3 Model Health

## Install the update on your Windows PC

**Quick update for an existing installation.** Click **Logout / Exit**, extract the tested ZIP into Downloads and open the extracted folder containing `UPDATE_PHASE3.bat`. Click the Explorer address bar, type `cmd` and press Enter. Run `UPDATE_PHASE3.bat`. It uses your existing installation on H:, saves copies of changed source files, installs the model dependency, runs the Phase 3 checks and builds the interface. On another drive, run `UPDATE_PHASE3.bat "D:\path\to\your\installed\BharatSignal"`. After **Phase 3 installed and checked**, start `START_INSIGHTS.bat` in the installed folder. The following commands perform the same update manually.

1. In BharatSignal click **Logout / Exit**. Download the ZIP for the exact tested commit in the pull request. Extract it into Downloads. Open the extracted folder containing `run_insights.py`, `web` and `tools`.
2. Click the File Explorer address bar, type `cmd` and press Enter. From this extracted folder run the installer with your existing Python environment.

   ```bat
   "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights\.venv\Scripts\python.exe" tools\install_fii_holdings_update.py --project "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   ```

   The installer saves previous versions of changed source files under `update_backups`. The update uses your existing credentials and research database.

3. Switch to the installed application. Install the CPU model dependency and run the backend checks.

   ```bat
   cd /d "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   .venv\Scripts\python.exe -m pip install -r requirements-phase3.txt
   PHASE3_CHECK.bat
   ```

4. Build the interface and start BharatSignal.

   ```bat
   cd web
   if not exist node_modules\.bin\vite.cmd npm ci --no-audit --no-fund
   npm run build
   cd ..
   START_INSIGHTS.bat
   ```

5. Open **Model Health → Multi-stock validation**. Select your saved equity reports. Click **Verify selected reports** if any still need verification. Expand **Phase 3 model experiments** and select **Run model experiment**. You can run historical research after market close. Reopen an experiment using **Saved experiment** or save its JSON with **Download model experiment**.

## Read the result

| State | Interpretation |
| --- | --- |
| MORE HISTORY | The report gives the count of development dates and resolved labels. Add earlier periods and more stocks with the existing history controls. Cover at least 60 distinct trading dates for the first experiment. Fitting and promotion have additional sample requirements. |
| DEPENDENCY REQUIRED | Install `requirements-phase3.txt` into the environment used by `START_INSIGHTS.bat`. |
| INCOMPLETE COMPARISON | An independent fit, a complete benchmark or a matched daily return is missing. The JSON contains the folds and observed coverage. |
| REJECTED | The report lists the failed gates. A rejected experiment has no forward candidate. |
| READY FOR FORWARD | The selected historical candidate has passed the configured gates. **Freeze for forward observation** records the exact data, code, parameters and future periods. |

The lab operates on verified NSE cash equity five-minute sessions. A normal replay fills on the next eligible open and charges the dated tariff with volume-based slippage. Features stop at the published candle close. The CNN and Transformer use ATR-normalized candles and fold-local labels. LightGBM assesses the net outcomes of deterministic pattern candidates. A chronological calibration set estimates probabilities. A second set measures uncertainty. The score uses class-conditional outcomes already net of charges, avoiding a second deduction. The lower success estimate discounts the opportunity score. A positive score and finite uncertainty are required for a simulated selection.

The model trial uses six chronological groups, with two at a time withheld and an embargo either side. Only the expanding, past-to-future folds contribute to the main performance comparison. The research report includes the trial count, matched baseline returns, a centered moving-block bootstrap, a deflated Sharpe probability, overfitting estimates and losses by group. Constant returns or an incomplete comparator can leave a statistic unavailable.

## Forward observation

A local study starts collecting future observations the day after freezing. The first 42 calendar days are a reserved forward holdout. The next 63 calendar days are a distinct paper evaluation. Keep the application running on trading days for coverage. A late start or a data interruption appears as a missed observation. Intraday predictions are recorded before the next attainable open. After close, paper outcomes are resolved against Dhan history with dated NSE checks. Check **Forward observation** for progress.

Open **Intraday → Model-ranked paper setups** to see current opportunities from a promoted model. Each row shows the stock, direction, timeframe, rule score, probability band, expected and conservative net R, outcome interval, share quantity and reasons. Rows are ranked by conservative net R. A forecast expires when the scheduled paper entry opens. The target and stop are distances from that future fill. After resolution, **Track Record → Phase 3 paper outcomes** shows the simulated entry, stop, target, exit and net R.

During a forward evaluation, **Model Health → Forward observation** shows how many complete sessions were captured. Holdout performance stays sealed until the paper period ends. Once paper outcomes exist, the page shows calibration and recurring losses. Promotion requires at least 20 complete holdout sessions, 30 complete paper sessions, and 30 resolved model trades in each period, plus performance and risk checks. The result can remain rejected indefinitely.

The registry is local to this installation, under `research` inside the Insights data directory. The default data directory is `%USERPROFILE%\.bharatsignal-insights`. A configured `BHARATSIGNAL_INSIGHTS_HOME` overrides that location.

## Add earlier history and schedule future research

1. For a stock already in the app, use **Model Health → Save research history**. Use the dated-history controls under **Multi-stock validation** to add other periods. Multiple overlapping copies of a session count once. Other stocks on the same date add observations and leave the distinct-date count unchanged.
2. For a larger collection open **Phase 3 model experiments → Historical data and market context → History plan**. The importer takes completed dates and a dated instrument list, splits requests into twelve-calendar-day chunks, and saves a manifest. Uploading the same plan retries failed chunks. A collection can include equities, indices, fixed-contract futures and options, or separately identified rolling option series. The comparison and promotion path currently consumes verified five-minute NSE cash equity reports. Stored derivatives, indices and weekly/monthly aggregates are available for research.
3. In a history-plan JSON object supply `from`, `through`, `intervals` (minutes) and `instruments`. Each instrument needs the Dhan security `id`, `symbol`, `segment`, `instrument`, inclusive `listed_from` and `listed_until`, `known_at`, an HTTPS `source` and the SHA-256 of the dated source document in `source_hash`. Supply historical members including inactive stocks when available. An account access error, missing expired contract or insufficient membership evidence remains visible in the manifest. A rolling ATM series can change strike between bars.
4. **Market context** accepts a JSON array of observations. Each entry includes `isin`, `as_of`, `published_at`, `expires_at`, `source`, `source_hash` and `fields`. Supported fields include sector, size group, delivery ratio, relative strength, India VIX, OI, PCR and IV percentile. Only information already published by the model's decision time can enter its features. Missing context reduces evidence for the corresponding comparison.
5. After opening a saved experiment, click **Enable after-close research for these stocks**. Leave the application running with Dhan access and a current `INSIGHTS_HOLIDAY_FILE`. The worker archives completed five-minute and daily history after 15:45 IST. For each completed week it attempts a challenger using newly verified sessions. Model Health displays archived dates, proposals and delayed-source messages. You can pause the program from the same experiment. Reserved holdout and paper dates are excluded from development.
6. To check the installation, run `PHASE3_CHECK.bat` from the project folder and look for the final **Phase 3 offline checks passed** line. A successful check verifies the installation and research logic. The report for your stocks appears inside Model Health when you run the experiment.

## Fixed futures and options

1. In a history plan, include the fixed Dhan contract security ID, underlying exchange `ticker`, `expiry` and `underlying`. Options also take `side` and `strike`. Request interval `5`. In **Historical data and market context**, open the plan's **Download collection manifest** and find the receipt for the contract and date you want to review.
2. Open **Fixed futures and options research** beneath that plan and download its JSON template. Fill in the candle receipt, trading date, dated tick and lot, trading hours, eligibility, margin per lot for each direction, volume units as supplied by the source, full product fees and simulation capital. Use decimal rates and numeric rupee amounts. Supply the published source of those rules and its document hash. Save the file, then select it under **Dated contract replay**.
3. A saved replay checks the exact NSE contract, expiry, option side and strike, board lot, and whole-session price extremes. The model sees OI from the decision bar. The simulation uses a whole lot, actual subsequent premium or futures prices, impact-aware fees and conservative exits. The JSON gives simulated entry, target, stop and net R for each resolved candidate. It identifies any missing or restricted evidence. Margin and eligibility inputs remain attributed to the dated record supplied by the operator.
4. **Compare contract models** runs chronological model and rule comparisons across the plan's saved sessions. The comparison can return **More history**. Download the contract experiment from the same panel. For a portfolio test with a prospective holdout, use **Shared portfolio · cash and F&O**. Spot indices and rolling ATM series serve as market context and history. A rolling ATM series can change contract while a position is open.

## Run a shared cash and F&O portfolio

1. Open **Model Health → Multi-stock validation → Phase 3 model experiments → Shared portfolio · cash and F&O**. For a first check, select your verified RELIANCE stress report above, leave **Cash reports only** selected and click **Run shared portfolio**. This historical experiment works after the market closes. Reopen the saved experiment after a restart or use **Download model experiment** to see its evidence and individual checks.
2. To include futures or options, select a saved fixed-contract plan. Supply one verified five-minute contract replay for each underlying, product and option side on every included regular session. Enter **1000000** as the shared paper capital in the replay template. Use the contract mapping that was knowable before the open, with a source URL and document SHA-256. Include the actual contract ID, underlying ticker and ID, expiry and, for an option, strike and CE or PE. Use a dated fee schedule for the product. For cash, use the verified reports and dated cash fees. The calendar template accepts a numeric year and its published list of exchange closures. If a special session or eligibility cannot be verified, treat the result as incomplete.
3. Select any of **5m, 15m, 1h, daily, weekly, monthly**. Each signal uses completed chart bars for that exact instrument. A new expiry starts a separate price history. The daily chart in this mode uses the verified continuous session. Daily, weekly and monthly signals enter the paper decision set at the first monitored slot of the next eligible session. Entries use a later five-minute open and close intraday. All intervals compete for the same capital, underlying, sector, correlation and liquidity limits.
4. Read the result below the controls. **SOURCE REVIEW** lists a missing date, instrument or evidence issue. **MORE HISTORY** shows the available development dates and resolved labels. **REJECTED** lists unsuccessful validation tests. Each configured product and interval needs independent out-of-sample support. The controls include holding Nifty across consecutive sessions, intraday Nifty, a funded long instrument basket, deterministic rules, random entries and a simple logistic filter.
5. **Enable after-close portfolio research** to collect verified development sessions and run weekly challenger studies. For each derivative slot, use **Pre-open contract mapping** to register that day's exact contract before 09:15 IST. The panel shows the date, missing slots and whether the deadline has passed. The mapping template uses an index call as an example. For futures, remove `side` and `strike`, set the correct futures product in the instrument and rules, and enter its actual margins. An eligible session with no filed mapping remains visibly incomplete.
6. **Freeze for forward observation** appears on an experiment that passes its historical gates. The app reserves the following 42 calendar days for holdout and the next 63 for paper evaluation. Keep BharatSignal and the Dhan data connection running during the 11:00–14:55 IST observation window and for settlement from 16:00 IST. The app records proposals before the attainable open, then rechecks their OHLCV, OI, dated charges and exchange evidence. Source revisions and missed observations are recorded. Elapsed observation slots cannot be replayed into a successful forward run.
7. **Model Health** shows progress, calibration, failures and eligibility for promotion. An approved model's current paper opportunities appear in **Intraday**, **F&O Stocks** or **Index Options**. Each opportunity shows the instrument, chart intervals, size, reasons, forecast band, indicative entry reference, SL, T1 and T2 extension. Ranked decisions use the scored T1 exit. **Track Record → Phase 3 paper outcomes** shows the simulated fill, stop, scored target, exit and net R determined from subsequent prices. Download a result to inspect its exact inputs and code version.

The model comparison includes a sparse logistic challenger. It selects features whose relationship to net returns has the same sign in two separate training periods. It can suppress a pattern in a regime when both periods show repeated losses. The saved model records those choices. That candidate goes through the same historical and prospective checks as the other models. A frozen derivative portfolio accepts the product, side, underlying and range of days to expiry represented in its development sample.

An update changes the model code hash. Existing research receipts remain available. Run the experiment on the installed version to qualify a new candidate. A small research sample can verify installation even when its model approval status is **MORE HISTORY**.

## Additional dated cash fee periods

The original standard cash tariff covers 1 April through 1 December 2026. For an additional period, choose **Register a dated cash fee schedule** and supply the effective period, references and both cash schedules. Each source object requires its HTTPS `url` and the SHA-256 of the exact reviewed document. Each product requires the `Fees` fields `brokerage_rate`, `brokerage_cap`, `brokerage_flat`, `stt_buy`, `stt_sell`, `exchange`, `sebi`, `stamp_buy`, `ipft`, `gst` and `delivery_sell_fee`. Express rates as decimal fractions, caps and per-order fees in rupees. Use top-level keys `first`, `last`, `sources`, `intraday` and `delivery`. The schedule is operator-reviewed and content-addressed. The software checks date overlap and amounts. The operator verifies source applicability to their account.
