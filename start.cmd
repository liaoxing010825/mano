@echo off
title mano-alto launcher
chcp 65001 >nul
cd /d "%~dp0"

REM Double-clickable launcher. Brings up the 35B daemon (:8000), the web server
REM (:8800) and the on-stick ASR daemon (:8799), then opens the browser. All
REM daemons run in the background (no extra windows); their logs go to
REM service-35b\daemon.run.log and webserver.log. This window only shows the
REM launcher's status summary -- you can close it once the browser is open.

set "PY=C:\Users\mlamp\AppData\Local\Programs\Python\Python312\python.exe"

"%PY%" -u start.py %*

echo.
pause >nul
