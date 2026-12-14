# Phase 5 validation on Windows

This update collects evidence for the Phase 5 acceptance review. Tests can run after market close. Live paper observations require an eligible frozen model and elapsed trading sessions. The runner never promotes a model.

## Already running Phase 5

1. Exit the application. Extract the update ZIP into a separate folder and open Command Prompt in the folder containing `UPDATE_PHASE5_BROKER.bat`.
2. Apply the small broker update and switch to the installed folder.

   ```bat
   UPDATE_PHASE5_BROKER.bat "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   cd /d "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   ```

   Wait for the update's tests to print `OK` before running the broker check. The installer backs up just the application files it replaces. It reuses your existing Python environment, browser build and local account configuration.
3. Use `PHASE5_CHECK.bat --broker` for the regular broker check. If your last report shows a verified sandbox identity and `OUTSIDE_REQUESTED_WINDOW`, use this command after the update. It reruns the sandbox check and requests the identical seven-day NIFTY 5-minute range directly from live Dhan after verifying the separate live profile and entitlement.

   ```bat
   PHASE5_CHECK.bat --compare-live
   ```

4. The final `Report` line gives the new JSON path. Read `components.sandbox.history.window` for the requested dates, first and last completed candles in IST, and the number inside the requested week. Read `components.live.history_comparison` for the independent live result. An in-window live response starts the broader matrix. The matrix must make its own history requests. Each invocation writes a separate report. Offline suites are recorded only when selected.

### When the live check stops at the profile

The 9 December 21:03 IST report contained an empty live request count. The earlier generic message could not establish the live token's expiry or the account's subscription status. The updated checker reports the number of attempts during the failed profile check and prints the effective live token source. You can run it after market close.

| Live reason | Action |
| --- | --- |
| `LIVE_TOKEN_EXPIRED_LOCALLY` | Compare the recorded token expiry in IST with the PC clock. If the clock is correct, generate a fresh token in Dhan Web under **My Profile → Get Trading & Data APIs → Generate Access Token**. Update the active source of `DHAN_ACCESS_TOKEN`. |
| `LIVE_PROFILE_NOT_SENT` | The app stopped locally before sending this profile request. Check the installed configuration and local data-health status. |
| `LIVE_AUTH_OR_ACCESS_REJECTED` or `LIVE_CLIENT_ID_MISMATCH` | Check that the live token and live client ID belong to the same account and check their validity in Dhan Web. |
| `LIVE_DATA_PLAN_INACTIVE` | Dhan explicitly reported inactive live data access. Check the Data APIs status for the account. |
| `LIVE_PROFILE_RATE_LIMITED` or `LIVE_PROFILE_SERVICE_UNAVAILABLE` | Retry after the indicated broker cooldown or after connectivity returns. |
| `LIVE_PROFILE_REQUEST_FAILED` or `LIVE_PROFILE_RESPONSE_UNVERIFIED` | Review the reported code and check the profile status in Dhan Web. |

The console and the JSON field `live_token_source` show `INSTALLED_ENV_FILE` when the installed application's `.env` supplied the live token. For that source, open Command Prompt in the installed folder, run `notepad .env`, update only the value after `DHAN_ACCESS_TOKEN=`, and save. `PROCESS_ENVIRONMENT` means the variable was already set when the checker started, even if its value was empty. To deliberately use the installed `.env` for a retry from that Command Prompt, run `set "DHAN_ACCESS_TOKEN="` first. This clears that shell's copy. `UNSET` means neither source supplied the variable.

Run `PHASE5_CHECK.bat --compare-live` in the installed folder after any correction. A successful live profile advances to the NIFTY check and then the instrument matrix. Share only the new Phase 5 JSON.

### Reading the December matrix update

- `components.live.matrix_counts` counts independent checks. Each check in `components.live.checks` identifies the instrument and interval.
- BANKNIFTY futures can use a different underlying identifier in the derivatives segment. The mapping result records both the spot ID and the underlying ID shared by the futures and options in the exchange's master.
- The three cash samples use official index constituent files and exact ISIN matching to the NSE cash master. The report records the source attempts, membership hash and selected symbol. Membership refers to the retrieval date.
- Each observed trading day includes its dated continuous-session bounds. The older cash closing-auction regime reports conditional tail candles separately. Short end-of-session intervals, genuine gaps and unsigned session eligibility still require review. The separate 200-bar research note concerns indicator warm-up.
- After a 60-day ATM option daily request returns `DH-907`, inspect `native_daily_retry`. This asks Dhan for the last prior session observed in the same option's five-minute data. A successful single day with open interest leaves the original 60-day check at `REVIEW`. A failed retry keeps its own broker code. The checker never invents daily option prices.

| Sandbox evidence | Next action taken by the checker |
| --- | --- |
| Valid, completed NIFTY five-minute candles within the last seven days | Record the row count and start the separately configured live read-only test. |
| Explicit chart capability or access restriction and a matching sandbox identity | Record sandbox history as blocked, then test the live account. |
| Completed candles older than the requested week and a verified sandbox ID | `--broker` stops. `--compare-live` keeps sandbox history blocked and separately checks live entitlement and the same chart dates. |
| Older candles with an unverified identity, rejected credentials, identity mismatch, malformed history, empty history, future openings or a connectivity failure | Stop before live and print the reason and next action. |

## Full update for an earlier phase

1. Use **Logout / Exit** in the application. Download the GitHub revision for this update and use **Extract All** into a separate folder.
2. Open the extracted folder containing `UPDATE_PHASE5.bat`. Type `cmd` in its File Explorer address bar and press Enter.
3. Run the following command, replacing the quoted path only if your installation is elsewhere.

   ```bat
   UPDATE_PHASE5.bat "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   ```

   The updater uses the installed Python environment, installs the test dependencies, runs focused checks and builds the frontend with npm. The source update backs up only previously installed files it changes under `update_backups`. It preserves local credentials and research databases.

4. Switch to the installed folder and run the regression and browser checks.

   ```bat
   cd /d "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
   PHASE5_CHECK.bat --suite --ui
   ```

   Chrome or Edge can run the browser checks. If neither is available, install the matching Playwright Chromium once with `.venv\Scripts\python.exe -m playwright install chromium`. Use `PHASE5_CHECK.bat --suite` for the Python suites alone.

5. To compare a saved Dhan research export, pass its actual path. The two optional receipts must belong to that same research report.

   ```bat
   PHASE5_CHECK.bat --research "%USERPROFILE%\Downloads\research-95150c6c(1).json" --benchmarks "%USERPROFILE%\Downloads\benchmarks-95150c6c.json" --stresses "%USERPROFILE%\Downloads\stress-95150c6c.json"
   ```

6. To run the broker checks, configure the separate sandbox client ID and token in the installed application's local `.env` using `DHAN_SANDBOX_CLIENT_ID` and `DHAN_SANDBOX_ACCESS_TOKEN`. The existing live variables are `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Keep each token on its own line in that local file. Run `PHASE5_CHECK.bat --broker`. Combine flags to put every requested check into one report.
7. Read the last console line for the exact JSON location. The default folder is `%USERPROFILE%\.bharatsignal-insights\phase5_reports`. An existing `BHARATSIGNAL_INSIGHTS_HOME` setting changes the parent folder. Each invocation creates a separate report. Start the application again with `START_INSIGHTS.bat`.

## Measure the saved Dhan history and a full trading day

These two checks need no token, no network and no market hours. They read the candles already saved on this PC and never place an order.

```bat
PHASE5_CHECK.bat --suite --ui --history --soak
```

| Option | What it measures | Time on this PC |
| --- | --- | --- |
| `--history` | Candle quality and bonus/split adjustment, indicators against TA-Lib, pattern agreement with independent implementations, golden dates, walk-forward, CPCV, stress tests, the sealed year and a 36-month self-correction replay | About 45 minutes the first time |
| `--soak` | One saved trading day from 08:00 to 15:56 through the whole application, with several users and a real browser, then a morning of timeouts, HTTP 429, HTTP 503, an expired token, empty answers and partial candles | About 1 to 2 hours |

Details are written to `%USERPROFILE%\.bharatsignal-insights\phase5_reports` as `data-quality.json`, `research-development.json`, `research-holdout.json`, `self-correction.json` and `simulated-day.json`.

### How the sealed year is protected

- Candles from 1 December 2025 to 7 December 2026 are never read while models or rules are compared.
- Opening them is written to a permanent local record before the first candle is read. The same study returns its saved answer and cannot be repeated for a better one.
- If the research code or the saved price data behind the study changes, the run stops before the year is opened and says what changed. The number of openings is always printed, so a second look cannot be hidden.
- The number printed as `Experiments so far` includes every unsuccessful model and pattern test.

### What decides whether a pattern can show an entry

`insights\pattern_policy.json` holds the past result of each pattern, direction and timeframe. An entry, stop and target appear only when a pattern is profitable after costs on at least 100 past trades, is better than buying other shares on the same day, survives higher costs and a late entry, makes money in the sealed year, and has a completed paper-forward record. Without a current record the application shows the chart and withholds the levels. Model Health lists every pattern with its reasons. If a pattern rule changes, the old record stops applying until `--history` is run again.

### What these checks do not prove

- Saved candles cannot show live response times or order-book prices. The simulated day uses a fixed 0.12 second answer and calculated option prices.
- Agreement with TA-Lib is not accuracy against human labels.
- The stocks tested are today's most liquid ones, so companies that failed or were removed are missing. This makes past results look better than they were.
- Charges at 2026 rates are applied to every past year.
## Read the results

| Result | Meaning |
| --- | --- |
| PASS | The named comparison succeeded within its stated scope. |
| FAIL | A check observed an error. The report names the component or failing test. |
| BLOCKED | Required evidence or an entitlement is missing, or a promotion condition was unmet. |
| NOT_RUN | The component was omitted or an earlier stage prevented it from starting. |

Exit code 1 identifies a failure. Code 2 identifies incomplete release evidence, including an intentionally skipped live stage. Code 0 is reserved for an entirely accepted report. Independent chart labels, a live check with current tokens and elapsed paper-trading days must come from outside the runner. Repeated runs cannot supply them.

## Reproduce the fixes

Run these commands from the installed application folder.

```bat
.venv\Scripts\python.exe -m unittest insights.tests.test_phase5_regressions -v
.venv\Scripts\python.exe -m unittest insights.tests.test_phase5_runner -v
.venv\Scripts\python.exe -m unittest insights.tests.test_phase5_session -v
```

The window comparison can be reproduced with `python -m unittest insights.tests.test_phase5_sandbox.WindowComparisonTests -v`. The original checker stopped at a verified sandbox account with older completed candles. The comparison tests exercise sandbox-only dates, independent live results, access failures, invalid histories and a matrix served from cache.

The initial regression run produced `Ran 7 tests ... FAILED (failures=22)`, including subtests. After the repairs the same seven tests produced `OK`. The historical prediction entry point also gained an explicit decision clock.

| Regression test | Failure on the initial revision | Repair and observed rerun |
| --- | --- | --- |
| test_rewind_cached_intraday_and_daily | Earlier replay returned 3 intraday candles for 1 completed candle and 1 daily candle before its close | An as-of cutoff also applies on disk-cache reads. Both timeframes passed. |
| test_model_features_and_inference_at_decision | The probability changed at the same decision time when future candles were appended | The feature builder enforces the candidate's dated close. The vector, temporal window, regime and score matched. |
| test_full_deployed_prediction_identical_at_t_for_five_fixed_models | Five model variants raised `TypeError` when the test supplied a decision clock | The paper decision path accepts the clock and requires its completed candle. All five fixture-trained models produced identical nonempty decisions. |
| test_zero_volume_count_uses_unique_bars | One duplicated zero-volume candle counted twice | The validator counts each unique observation once. The rerun returned one candle, one duplicate and one zero-volume candle. |
| test_empty_and_error_envelopes_fail_closed | Two invalid responses completed as successes | The transport rejects empty and error objects and records a sanitized failure. Both cases passed. |
| test_retry_after_is_not_shortened | A 61-second server cooldown became 30 seconds | The transport honors the interval or ends a long operation. The simulated retry waited 61 seconds. |
| test_infinite_volume_is_invalid | An infinite volume passed validation | All input OHLCV values must be finite. The rerun rejected the candle. |
| test_indicator_parity_and_warmups | EMA, ATR and ADX values or their warm-up masks differed from TA-Lib on flat and moving prices | SMA-seeded EMA and Wilder ATR/ADX matched the independent reference, including warm-up values. |

### Repairs of 12 December 2026

Each test failed on the code before the repair and passed after it.

| Regression test | Failing output | Repair |
| --- | --- | --- |
| test_published_closures_block_even_when_configured_file_is_incomplete, test_service_calendar_includes_published_closures | `Ran 12 tests … FAILED (failures=4, errors=5)` | The scheduler used only the local holiday file. Published NSE closures are now always included. |
| test_daily_history_across_budget_and_muhurat_sessions_is_usable, test_intraday_history_spanning_muhurat_is_usable | `ValueError: Unreviewed special-session daily candle` | One Muhurat or budget session removed the whole stock from pattern scans. Special sessions now have a reviewed calendar. |
| test_hourly_series_with_fifteen_minute_closing_stub_is_usable, test_first_candle_stamped_at_first_trade_is_returned_to_its_interval, test_derivatives_candles_after_the_cash_close_are_left_out | `Ran 17 tests … FAILED (failures=3)` | Dhan's 15-minute closing candle, late first trades and candles after the cash close broke hourly scans. |
| test_mid_month_bonus_refreshes_older_candles_of_the_same_month, test_geometry_never_spans_an_unadjusted_split | `Ran 7 tests … FAILED (failures=3, errors=2)` | After a bonus or split, saved candles mixed old and new prices. They are now downloaded again, and no pattern spans an unadjusted gap. |
| test_a_day_locked_at_its_circuit_cannot_confirm_a_breakout | `Ran 2 tests … FAILED (failures=2)` | A day with one single price could confirm a breakout nobody could buy. |
| test_a_later_bonus_does_not_change_what_was_known_earlier | `Ran 2 tests … FAILED (failures=2)` | The price-gap guard looked past the decision time. |
| browser_phase5_states | `{"Model Health": ["unformatted time 2026-11-23T15:10"]}` | Several tabs showed raw clock text and index points without Indian digit groups. One formatter now shows IST everywhere. |
| test_holdout_with_an_index_benchmark_finishes_and_is_saved | `KeyError: 'nifty'` | Found in a rehearsal on development data: the sealed-year run would have stopped after its opening was recorded. |

### Repairs of 13 December 2026

The simulated trading day of 12 December failed 3 of its 13 checks. These repairs came from tracing them, and from running the live check.

| Regression test | Failing output | Repair |
| --- | --- | --- |
| test_no_bulk_download_when_yesterdays_check_turns_a_day_old, test_weekend_and_holiday_do_not_count_as_a_missed_check | `['2026-06', … '2026-11'] != ['2026-10', '2026-11']` | Past months were checked again exactly 24 hours later, in the middle of the next morning's scans. During market hours a check made since the previous session is now enough. |
| test_small_bonus_after_a_weekend_month_end_refreshes_every_older_month | `DataError: Empty or unequal history arrays` | Guards the change above. The latest past month is still compared every day, so a small bonus such as 1 for 10 is noticed and every month is downloaded again. |
| test_first_session_after_a_month_that_begins_with_a_weekend, test_contract_listed_inside_the_window_keeps_its_candles | `DataError: Dhan HTTP 400` | Dhan answers DH-907 for a month without a candle, confirmed on the live service. One such month rejected the whole history. Missing data between two good months is still an error. |
| test_a_scan_during_an_outage_ends_within_a_minute | `456.85 not less than 60` | Every stock repeated all retries during an outage. After three failures in a row the app pauses that kind of request and tests it with single attempts. |
| test_missing_data_plan_is_named_and_not_asked_for_every_stock | `60 != 3` | An account without a Data API plan got one refused request per stock and an unclear message. |
| test_the_id_column_is_not_cleaned_again_for_every_stock | `41 not less than or equal to 2` | Reading Dhan's 224,490-line contract list took 13.0 s and blocked the web pages. It now takes 1.9 s with an identical result. |
| test_the_rate_limiter_alone_spaces_the_quote_batches | `64.35 not less than 45` | The shortlist refresh waited once for Dhan's limit and once more for a fixed pause. |
| browser_phase5_states | `{"Swing Trades": ["ungrouped amount ₹1234567"], "Intraday": ["unformatted time 2026-12-08T09:46"], …}` | Five tabs showed raw clock text or ungrouped rupees, partly inside collapsed sections. The test now opens those sections. |
| test_history_survives_when_dhan_drops_or_renumbers_a_security, test_an_id_given_to_another_company_is_left_out | `[] != [('7', 'INE007A01012', 'FIXTURE', 0.05, 40)]` | Saved candles were found only through today's contract list. A2ZINFRA changed series and got a new ID, so its history vanished from the research. Known instruments are now remembered. |
| test_changed_data_stops_before_the_year_is_opened_again | `1 != 0` | Changed input would have opened the sealed year a second time without asking. The run now stops first. |
| test_large_page_is_sent_in_small_pieces_and_arrives_whole | `213973 not less than or equal to 16384` | The evening run failed because the Pre-Market page (200 KB) hung for 19 seconds and dropped, three times. Reproduced with 40 failures in 1,472 requests, always at the same byte, and also with plain letters of that size. Large answers now leave in 16 KB pieces: 0 failures in 10,028 requests. What swallows the end of a large answer on this PC is not known; two security suites inspect its web traffic. |

## Scope of the evidence

- The historical replay verifies the source hash, merges matching chart excerpts, excludes the reserved holdout and compares full-input versus truncated-input rule outputs and fixed logistic scores. The current model test exercises five fitted model variants on independent synthetic fixtures. Neither observation measures trading performance.
- The sandbox probe records the profile's reported plan and also checks completed five-minute history. If the chart explicitly reports an unavailable operation or data entitlement, a matching sandbox client ID can qualify the separate live diagnostic. If the profile omitted an ID, a sandbox-only GET /fundlimit checks identity. The report stores the match status, discarding the response body and sandbox balances. The optional live window comparison uses the same sandbox request clock, a direct market-data request to the live host, and separate credentials. It records the date coverage of each environment. The live probe allows five reads and checks live data entitlement. Both environments reject renewal, trading calls and redirects. Each has a 400-attempt ceiling.
- The live matrix uses the official Dhan master and current Nifty 100, Midcap 150 and Smallcap 250 constituent files. It tests an index, mapped equity and index futures, ATM call/put legs and cash samples, for daily and 1/5/15/25/60-minute histories. A missing mapping, entitlement or actual history request leaves the smoke gate open. Live cache partitions are resumable. Current membership is used only to select smoke-test instruments.
- The accelerated scheduler test dispatches the trading day in five-minute steps, repeating each tick to catch duplicate jobs, with fixtures for the broker and archive. --soak runs the full day on saved candles and measures requests, rate limits and memory. Live latency and other applications sharing the account need separate measurement.
- Existing frozen research is checked read-only. A source revision mismatch requires fresh research and validation. For a current frozen model the runner keeps the period sealed through the paper window, then checks the registry, receipt, policy and per-pattern comparisons. The regular research and paper workers run through the application.
- The remaining acceptance work is independent gold labels, live load with current tokens, and a paper-forward edge after costs. Each is identified explicitly in the JSON.

## Independent chart labels

Supply a blind, manually annotated JSON panel with `--gold "C:\reports\gold.json"` alongside `--research`. Every selected five-minute close must list **all** pattern names seen by the reviewer. An empty list records a reviewed close with no pattern. Leave an unreviewed close out. The optional panel uses this schema.

```json
{
  "version": "phase5-gold-v1",
  "report_id": "<report_id from the research export>",
  "reviewer": "<reviewer alias>",
  "blind_review": true,
  "scope": "all_pattern_names_at_labeled_closes",
  "annotated_at": "2026-12-08T18:00:00+05:30",
  "labels": [
    {"closed_at": "2026-11-18T10:00:00+05:30", "patterns": []}
  ]
}
```

The example illustrates the format. Replace the example clock and labels with independent observations. The report includes true positives, false positives, false negatives, true negatives, precision, recall, F1 and support warnings for each pattern in the catalogue. Only labeled clocks enter the denominator. Model-generated proposals alone cannot establish recall.
