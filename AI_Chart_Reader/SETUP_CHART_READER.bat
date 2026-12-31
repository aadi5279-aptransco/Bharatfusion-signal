@echo off
setlocal
cd /d "%~dp0"
echo AI Chart Reader: set up or update on this PC
echo Folder: "%CD%"
echo Run it after copying this folder to a PC, and again after each update.
echo.
if not exist tools\check_pc.py (
 echo This folder is not complete: the "tools" folder is missing.
 echo If you opened the setup from inside a ZIP: close this window, right-click the ZIP, choose Extract All,
 echo then run SETUP_CHART_READER.bat from the extracted AI_Chart_Reader folder.
 pause
 exit /b 1
)
rem Python 3.11 is preferred; 3.12 to 3.14 pass the same tests. Packages go into .venv inside this folder.
set "PY="
for %%v in (3.11 3.12 3.13 3.14) do if not defined PY call :look %%v
if defined PY goto found
python tools\check_pc.py --python >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto found
echo Python 3.11, 3.12, 3.13 or 3.14 ^(64-bit^) was not found on this PC. A newer or older Python may stay installed
echo beside it, but the picture reader does not work with it.
choice /c YN /n /m "Install Python 3.11 now with Windows' own installer, winget? Press Y or N: "
if errorlevel 2 goto nopython
winget install -e --id Python.Python.3.11 --scope user
call :look 3.11
if defined PY goto found
:nopython
echo Install Python 3.11 yourself, then run this setup again. In a Command Prompt:
echo     winget install -e --id Python.Python.3.11
echo or the "Windows installer (64-bit)" from https://www.python.org/downloads/release/python-3119/
pause
exit /b 1
:found
echo [1/6] Checking this PC, and closing the engine if it is running, so its files can be updated...
%PY% tools\check_pc.py
if errorlevel 1 (
 echo Fix the PROBLEM above, then run this setup again. Nothing was changed.
 pause
 exit /b 1
)
%PY% tools\stop_engine.py
if errorlevel 1 (
 pause
 exit /b 1
)
set "FRESH="
echo [2/6] Checking the Python environment, .venv...
if not exist .venv\Scripts\python.exe goto makevenv
.venv\Scripts\python.exe tools\check_pc.py --python >nul 2>&1
if errorlevel 1 goto makevenv
echo The .venv in this folder works on this PC and is kept.
goto packages
:makevenv
set "FRESH=1"
echo Making a fresh Python environment, .venv, for this PC...
%PY% -m venv --clear .venv
if errorlevel 1 (
 echo Could not make .venv. Close the engine window if it is open and run this again.
 pause
 exit /b 1
)
:packages
set "PIP=.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-deps --ignore-requires-python --only-binary=:all: -r requirements.txt"
if not exist packages\*.whl goto online
echo [3/6] Installing the Python packages from the "packages" folder, no internet needed, about a minute...
%PIP% -q --no-index --find-links packages
if not errorlevel 1 goto installed
echo Some packages for this Python are not in the "packages" folder. Getting them from the internet instead...
:online
echo [3/6] Installing or updating the Python packages from the internet: about 90 MB, a few minutes the first time...
%PIP% --no-cache-dir
if not errorlevel 1 goto installed
echo Trying again with the Windows certificate store...
%PIP% --no-cache-dir --use-feature=truststore
if not errorlevel 1 goto installed
echo.
echo The Python packages did not install, so the Chart Reader cannot start yet. The lines with ERROR above say why.
echo   No internet, office proxy or antivirus: use the complete package, AI_Chart_Reader_...zip. It holds every part.
echo   Anything else: send a picture of this window.
pause
exit /b 1
:installed
.venv\Scripts\python.exe tools\check_install.py --quick
if not errorlevel 1 goto complete
if not defined FRESH (
 echo The old .venv is damaged. Making a new one...
 goto makevenv
)
echo The packages above are missing or do not load, so the Chart Reader cannot start yet. Send a picture of this window.
pause
exit /b 1
:complete
echo [4/6] Checking the picture reader, the engine and the extension files, under a minute...
.venv\Scripts\python.exe tools\check_install.py
if errorlevel 1 goto badcheck
for %%t in (files parse store verdict) do (
 .venv\Scripts\python.exe -W ignore -m unittest discover -s tests -p "test_%%t.py" >nul 2>&1
 if errorlevel 1 (
  .venv\Scripts\python.exe -W ignore -m unittest discover -s tests -p "test_%%t.py"
  goto badcheck
 )
)
where node >nul 2>&1
if errorlevel 1 goto nonode
node --test tests\js >nul 2>&1
if errorlevel 1 (
 echo The extension's change check failed. Details:
 node --test tests\js
 pause
 exit /b 1
)
:nonode
echo The engine and extension files passed their checks.
rem CHART_READER_SETUP_TEST=1 is for trying the setup in a spare folder: this PC's switch and clipboard stay as they are.
if defined CHART_READER_SETUP_TEST goto tested
echo [5/6] Setting up the Engine On switch for Chrome and Edge, this Windows user only...
.venv\Scripts\python.exe tools\register_native_host.py
if errorlevel 1 (
 echo The Engine On switch could not be set up. START_CHART_READER.bat still starts the engine.
)
echo [6/6] Add the extension to Chrome or Edge, once per PC:
echo     1. Open chrome://extensions in Chrome, or edge://extensions in Edge.
echo     2. Turn on Developer mode.
echo     3. Press "Load unpacked" and choose this folder:
echo            %CD%\extension
echo        (the folder name is now on the clipboard: paste it with Ctrl+V)
echo     4. Pin "AI Chart Reader" to the toolbar with the puzzle-piece button.
echo     After an update, press the round Reload arrow on the AI Chart Reader card instead.
echo     Updating from version 0.1.0: press Remove on the old AI Chart Reader card first, then Load unpacked again
echo     ^(once only: the Engine On switch needs the extension's new fixed ID^).
echo.
echo Candle dates and period levels ^(last week, yesterday, today, opening range, last month, last quarter^)
echo come from the BharatSignal app on this PC while it runs: start it as usual. Without it the picture is still read.
echo If a chart's scale labels cannot be read, press "Calibrate price scale" on the captures page and click two labels.
echo Version 0.5.0: zones, trendlines, channels, a pitchfork, Fibonacci, chart patterns and harmonics with a Guide card
echo ^(what to watch on the next closes^) and breakout, retest and failed-breakout alerts, for any minute or hour chart,
echo 1D, 1W and 1Mo, with SHOW/HIDE per layer on the captures page. Each alert shows its back-test result after costs.
echo Version 0.6.0 draws them on your broker's chart itself, with a small SHOW/HIDE bar above the chart and the higher
echo timeframes in grey. They are hidden in every picture, never take a click, and disappear while the chart moves
echo until the new picture is read. Turn this off in the extension's Settings if you only want the captures page.
echo Version 0.7.0 adds a Company card to the popup for a share: the BharatSignal app's fundamental report and
echo technical analysis combined, with the investment decision and the trading signals kept apart ^(the trading
echo plans are watch-only after their back-test^). Make the share's fundamental report in the app first.
echo Without the app, or on a chart it does not read ^(any broker, TradingView, options, foreign markets^), the Chart
echo Reader now draws support and resistance zones, a trendline, Fibonacci and a guide from the picture's own candles,
echo marked picture-only. Their zone alerts lost after costs in the back-test, so they are watch-only.
echo Version 0.8.0 checks every chart's own candles for traps ^(bull and bear traps, liquidity sweeps, overextension^)
echo and early trend changes ^(change of character, RSI divergence, compression^), with or without the app, shown
echo on a Traps layer and in the popup. Back-tested after costs: all lost on 15-minute candles; on daily candles a
echo bear trap and a sweep of the lows ^(bought^) kept a small edge that faded on the later year. Watch-only otherwise.
echo Version 0.8.1 waits until its drawings have really left the screen before each picture, so a busy PC can no
echo longer catch them in a picture ^(they then stayed hidden^). Found by the Phase 11 full test run.
echo Version 0.8.2: Engine Off now switches everything off in one press, also while monitoring runs. Monitoring stops
echo by itself whenever the engine is off ^(popup, captures page, closed window^), and the engine closes at once
echo instead of first finishing the picture it was reading.
echo Version 0.8.3, from a live check on TradingView: candles are read across the whole chart ^(160 instead of 11:
echo the candle grid allowed for fractional spacing and stray slivers^), the picture is matched to Dhan's candles
echo again ^(one stray candle no longer spoils it; times are kept as far back as the two data sources agree^), a box
echo over the chart ^(sign-in, ad-blocker, menu^) pauses the pictures and says so, and a chart that says its data is
echo delayed ^(TradingView "15 min delayed"^) is shown as delayed. Update the BharatSignal app too ^(1-hour candles
echo with the 15:15 bar, and today's daily candle^).
echo Version 0.9.0: every chart now shows one verdict, STRONG BUY, STRONG SELL or NO TRADE, at the top of the popup
echo and on the chart's bar, with the entry, stop and target drawn on the chart ^(layer "Plan"^). STRONG comes only
echo from a rule that passed its back-test after costs on both periods ^(the app's 09:30 and 09:40 big-money lists and
echo the 25%% stretch from the 20-day average^); the chart's own trap checks did not, so they show as watch-only.
echo Version 0.10.0: on index and crude oil charts, and on charts of their options and futures, the popup has a new card,
echo "Option writers": whether CALL BUILDUP or PUT BUILDUP is heavy, which way it leans, support and resistance from open
echo interest and the plan for the index. On the index's own chart both strikes are drawn ^(layer "OI walls"^). It needs the
echo BharatSignal app running, is watch-only after its back-test and never makes a STRONG call. Also fixed: the bar on the
echo chart now shows the STRONG BUY, STRONG SELL or NO TRADE verdict; until now only the popup did.
echo Version 0.11.0: new button "Trendline analysis" in the popup and "Trendlines" on the chart's bar. It draws the main and short-term
echo trendlines, channel, wedge or triangle, a best-fit line, three supports and three resistances, and says UP, DOWN or SIDEWAYS with
echo the reasons. It works on any chart. The direction describes the chart now; as a forecast it was no better than chance.
echo Version 0.10.4: the setup works with Python 3.11, 3.12, 3.13 and 3.14, checks this PC first, installs the exact tested
echo packages ^(from the "packages" folder when it is there, without internet^) and names what is missing.
echo Version 0.10.3: after Reload the old drawings no longer stay on the open chart, where they were read as part of it.
echo Candles on zoomed-out charts are counted right: touching ones one by one, and the spacing is measured more finely.
echo Version 0.10.2: when Chrome still runs an older extension, the popup says so and has a Reload button. Candles are
echo matched to Dhan's also when the chart is a candle or two ahead of the app, and far back on zoomed-out charts.
echo Version 0.10.1, from a live check on Dhan's chart: a box that opens inside the chart, like Symbol Search, now pauses the
echo reading ^("Chart covered"^), and an indicator's tag on the price scale is never taken as the price.
echo Engine Off during a reading now closes the engine in about a second instead of six.
echo How to work with it, step by step: AI_Chart_Reader_User_Manual.pdf in this folder.
echo Press Reload on the AI Chart Reader card in chrome://extensions after this setup. Nothing is ever ordered.
(<nul set /p="%CD%\extension")| clip
echo.
echo SETUP COMPLETE.
choice /c YN /n /m "Start the engine now? Press Y or N: "
if errorlevel 2 goto done
start "AI Chart Reader engine" "%~dp0START_CHART_READER.bat"
:done
endlocal
exit /b 0
:tested
echo SETUP COMPLETE.
exit /b 0

:badcheck
echo The check found the problem above. Send a picture of this window.
pause
exit /b 1

rem Looks for one Python version: the py launcher's list first, then the usual folders. Sets PY when it fits.
:look
py -0p 2>nul | findstr /c:"-V:%1 " /c:"-%1-64" >nul
if errorlevel 1 goto lookfolders
py -%1 tools\check_pc.py --python >nul 2>&1
if errorlevel 1 goto lookfolders
set "PY=py -%1"
goto :eof
:lookfolders
set "SHORT=%1"
set "SHORT=%SHORT:.=%"
for %%d in ("%LOCALAPPDATA%\Programs\Python\Python%SHORT%\python.exe" "%ProgramFiles%\Python%SHORT%\python.exe" "C:\Python%SHORT%\python.exe") do if not defined PY if exist %%d call :fits %%d
goto :eof
:fits
%1 tools\check_pc.py --python >nul 2>&1
if not errorlevel 1 set PY=%1
goto :eof
