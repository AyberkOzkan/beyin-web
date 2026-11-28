@echo off
rem SPDX-License-Identifier: MIT
rem Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
if defined PYTHONPATH (
    set "PYTHONPATH=%~dp0..;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%~dp0.."
)
set "launcher_python="
for %%V in (-3.14 -3.13 -3.12 -3.11 -3) do if not defined launcher_python (
    py %%V -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
    if not errorlevel 1 set "launcher_python=py %%V"
)
if not defined launcher_python (
    python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
    if not errorlevel 1 set "launcher_python=python"
)
rem Restore the console code page after writing the UTF-8 messages.
if not defined launcher_python (
    for /f "tokens=2 delims=:" %%C in ('chcp') do set "launcher_codepage=%%C"
    chcp 65001 >nul
)
if not defined launcher_python (
    1>&2 echo Python 3.11 ya da üstü bulunamadı. Python 3.11 ya da üstünü kurun.
    1>&2 echo Python 3.11 or newer was not found. Please install Python 3.11 or newer.
    chcp %launcher_codepage% >nul
    exit /b 127
)
%launcher_python% -P -m beyin_web %*
exit /b %errorlevel%
