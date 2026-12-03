# Phase 3 Model Health

## Install the update on your Windows PC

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

Historical, holdout and paper reports represent simulations. The existing trading tabs continue to display their own deterministic strategies. The registry is local to this installation, under `research` inside the Insights data directory. The default data directory is `%USERPROFILE%\.bharatsignal-insights`. A configured `BHARATSIGNAL_INSIGHTS_HOME` overrides that location.

## Additional dated fee periods

The original standard cash tariff covers 1 April through 1 December 2026. For an additional period, choose **Register a dated cash fee schedule** and supply the effective period, references and both cash schedules. Each source object requires its HTTPS `url` and the SHA-256 of the exact reviewed document. Each product requires the `Fees` fields `brokerage_rate`, `brokerage_cap`, `brokerage_flat`, `stt_buy`, `stt_sell`, `exchange`, `sebi`, `stamp_buy`, `ipft`, `gst` and `delivery_sell_fee`. Express rates as decimal fractions, caps and per-order fees in rupees. Use top-level keys `first`, `last`, `sources`, `intraday` and `delivery`. The schedule is operator-reviewed and content-addressed. The software checks date overlap and amounts. The operator verifies source applicability to their account.
