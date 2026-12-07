@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Install application dependencies with INSTALL_INSIGHTS.bat first.
  exit /b 1
)
.venv\Scripts\python.exe -m unittest insights.tests.test_alpha_research insights.tests.test_alpha_datasets insights.tests.test_alpha_readiness insights.tests.test_alpha_repair insights.tests.test_alpha_sessions insights.tests.test_alpha_workbench insights.tests.test_session_evidence insights.tests.test_price_basis insights.tests.test_outcome_replay insights.tests.test_research_benchmarks insights.tests.test_replay_stress insights.tests.test_multi_validation insights.tests.test_probability_validation insights.tests.test_alpha_lab insights.tests.test_alpha_lifecycle insights.tests.test_alpha_market_book -v
if errorlevel 1 exit /b 1
call PHASE2_CHECK.bat
if errorlevel 1 exit /b 1
echo Phase 3 offline checks passed. Historical research checks succeeded.
endlocal

