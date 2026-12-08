@echo off
rem Hardened TFTP installer wrapper for Cudy WR1500 V1.0 (Windows).
rem Usage: tftp.bat [router-ip]
setlocal
set "DIR=%~dp0"

if not exist "%DIR%recovery.bin" (
    echo recovery.bin not found in "%DIR%"
    echo Extract the full installer archive first.
    goto fail
)

set "SUM_ARG="
if exist "%DIR%sha256sums" (
    set "SUM_ARG=--sha256sums "%DIR%sha256sums""
)

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 7))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 7))" >nul 2>&1 && set "PY=python"
if not defined PY python3 -c "import sys; sys.exit(sys.version_info < (3, 7))" >nul 2>&1 && set "PY=python3"
if not defined PY (
    echo Python 3.7+ is required: https://www.python.org/downloads/
    goto fail
)

%PY% "%DIR%recovery_install.py" "%DIR%recovery.bin" %SUM_ARG% %*
if errorlevel 1 goto fail
pause
exit /b 0

:fail
pause
exit /b 1
