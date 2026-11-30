# Phase 3D session-audit correction (30 November 2026)

## What was wrong
The readiness audit assumed every NSE cash session had 75 five-minute bars.
The exchange CAS regime effective 3 August 2026 ends continuous trading at
15:15 for CAS-eligible cash securities. That is 72 bars, ending with the
15:10 bar. The three later intervals must not automatically be called missing.
Broker MIS square-off times are separate and do not define candle coverage.

## What this patch does
- Evaluates NSE cash session bounds using each session's date.
- From 3 August through 6 December 2026, shows a 72-75 full-day range because
  old snapshots do not contain the dated exchange CAS identifier.
- Calls absent 15:15, 15:20 and 15:25 intervals conditional, not missing.
- Returns SESSION_REVIEW, not a training approval; 75 observed bars also do
  not prove absence of CAS because late data may contain auction information.
- Repairs actual gaps inside the common continuous session, excluding the
  conditional tail even if Dhan returns late prints.
- For tail-only cases, makes no requests and writes no new snapshot.
- Uses the revised 15:30 cash continuous close from 7 December 2026.
- Preserves saved snapshot payloads, hashes, credentials and databases.
- Other tabs, broker RMS settings, derivatives ingestion and trade signals
  are not modified by this narrowly scoped research-audit patch.

## Still incomplete
This is not full data certification. Automatic retrieval and historical
verification of exchange CAS identifiers remain outstanding. No stock is
marked CAS-verified from its name, candle count, or today's F&O membership.
Corporate actions, historical universe, eligibility, special sessions and
cost provenance remain blockers. Phase 3 is not complete.

## Official evidence
NSE October 2026 FAQ, applicability, launch date, security-master CAS identifier:
https://nsearchives.nseindia.com/web/mediaattachment/2026-10/FAQs_on_Closing_Auction_Session_CAS_in_the_CM_and_changes_in_FO_Segment_ver3_20261023220345.pdf
SEBI October 15 circular, cash CAS revision effective December 7:
https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf
Broker RMS timings (separate from coverage):
https://dhan.co/blog/stock-market/what-are-the-latest-auto-square-off-timings/

## Windows update
1. Close BharatSignal using Logout / Exit.
2. Extract this branch ZIP to a separate temporary folder. Do not overwrite the
   installed folder manually or copy an old database over a new one.
3. In the extracted folder containing tools, insights and web, open CMD.
4. Run:
   "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights\.venv\Scripts\python.exe" tools\install_fii_holdings_update.py --project "H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
5. Change to the installed folder:
   cd /d H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights
6. Run PHASE3_CHECK.bat. Continue only if all suites pass.
7. Run cd web, then npm run build, then cd .., then START_INSIGHTS.bat.
8. Refresh the browser using Ctrl+F5 and open Model Health.
9. Existing NSE cash November snapshots with 72 continuous bars should show
   a 72-75 expected range, zero common-grid gaps (if no internal gaps),
   SESSION_REVIEW, and Training approved: No. November 24 remains a holiday.
10. Do not repeatedly run repair on a tail-only case. Dated CAS eligibility,
    not a candle download, is the remaining requirement.

The updater backs up source files only, not the entire environment or database.
Keep the previous working source backup until this update passes locally.
