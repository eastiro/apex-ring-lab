@echo off
REM ============================================================
REM  ALGS Ring Lab — one-click local server
REM  A browser blocks fetch() on file://, so the pages need a
REM  tiny static server. This starts one and opens the app.
REM ============================================================
setlocal
cd /d "%~dp0app"

set PORT=8900

where python >nul 2>nul
if errorlevel 1 (
  echo [x] Python not found in PATH.
  echo     Install Python, or open app\index.html directly
  echo     ^(the pages also embed data.js as a fallback^).
  pause
  exit /b 1
)

echo Starting local server at http://127.0.0.1:%PORT%/
start "" http://127.0.0.1:%PORT%/index.html
python -m http.server %PORT% --bind 127.0.0.1
endlocal