@echo off
rem Drag one or more PI DataLink .xlsx files onto this file.
rem Output: folder "converted" next to the first file (wide CSV + tag_list.csv + conversion_report.json).
rem Needs Python 3.8+ with the "py" launcher. No other packages needed.
rem To add a run/stop rule, edit OPTS, e.g.:
rem   set OPTS=--step 600 --agg mean --mode-tag FEED-TAG.PV --mode-below 1000 --transition-hours 504
set OPTS=--step 600 --agg mean
if "%~1"=="" (echo Drag .xlsx files onto this file. & pause & exit /b 1)
set OUT=%~dp1converted
py -3 "%~dp0pims_to_wide.py" %* --out "%OUT%" %OPTS%
echo.
echo Output folder: %OUT%
pause
