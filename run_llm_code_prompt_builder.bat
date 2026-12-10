@echo off
setlocal

REM -----------------------------------------
REM Configuration
REM -----------------------------------------
set "KEEP_CONSOLE_OPEN=false"

REM -----------------------------------------
REM Change to the script's directory
REM -----------------------------------------
cd /d "%~dp0"

REM -----------------------------------------
REM Create virtual environment if missing
REM -----------------------------------------
if not exist "venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv venv

    if errorlevel 1 goto error
)

REM -----------------------------------------
REM Install or update missing dependencies
REM -----------------------------------------
echo Checking dependencies...
"venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet

if errorlevel 1 goto error

REM -----------------------------------------
REM Launch application
REM -----------------------------------------
if /i "%KEEP_CONSOLE_OPEN%"=="true" (
    echo Running with console enabled...

    "venv\Scripts\python.exe" "LLMCodePromptBuilder.py"

    if errorlevel 1 goto error

    echo.
    echo Application closed.
    pause
) else (
    start "" "venv\Scripts\pythonw.exe" "LLMCodePromptBuilder.py"

    if errorlevel 1 goto error
)

endlocal
exit /b 0

REM -----------------------------------------
REM Error handling
REM -----------------------------------------
:error
echo.
echo An error occurred while running LLM Code Prompt Builder.
pause
endlocal
exit /b 1