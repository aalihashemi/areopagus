@echo off
rem Start Areopagus on Windows. Usage: start.cmd [check^|test^|classic]
setlocal
cd /d "%~dp0" || exit /b 1
set "PY="
set "PYW="
where py >nul 2>nul && (set "PY=py -3" & set "PYW=pyw -3")
if not defined PY (where python >nul 2>nul && (set "PY=python" & set "PYW=pythonw"))
if not defined PY goto missing
if /I "%~1"=="check" goto check
if /I "%~1"=="test" goto test
if /I "%~1"=="classic" goto classic
start "" %PYW% -I -B -X utf8 "%~dp0window.py"
exit /b 0
:classic
start "" %PYW% -I -B -X utf8 "%~dp0desk.py"
exit /b 0
:check
%PY% -I -B -X utf8 "%~dp0team.py" check
exit /b %ERRORLEVEL%
:test
%PY% -I -B -X utf8 "%~dp0selftest.py"
exit /b %ERRORLEVEL%
:missing
echo Python 3.10 or later was not found. Install it from python.org, then run this again.
pause
exit /b 1
