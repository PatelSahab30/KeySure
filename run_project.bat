@echo off
setlocal
cd /d "%~dp0project_files"
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -B run_project.py
) else (
    python -B run_project.py
)
if errorlevel 1 (
    echo KeySure needs Python 3.10 or newer with Tcl/Tk installed.
    pause
    exit /b 1
)
