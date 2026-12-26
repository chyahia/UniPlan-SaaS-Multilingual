@echo off
chcp 65001 >nul
setlocal
REM ============================================================
REM  Build the desktop version (exe) of UniPlan in one step
REM  1) Runs the tests (if pytest is installed) and stops if any fails
REM  2) Compiles the translation files (.mo), only those that changed
REM  3) Protects the data folder dist\launcher\instance if it exists
REM  4) Builds the program from UniPlan.spec
REM  Output: dist\launcher\launcher.exe
REM ============================================================
cd /d "%~dp0"

if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"

echo.
echo [1/4] Tests...
python -c "import pytest" 2>nul
if errorlevel 1 (
    echo     pytest is not installed - tests skipped. To enable: pip install pytest
) else (
    python -m pytest -q
    if errorlevel 1 (
        echo.
        echo *** Some tests failed. The build was stopped. ***
        pause
        exit /b 1
    )
)

echo.
echo [2/4] Translations...
python compile_translations.py
if errorlevel 1 (
    echo *** Translation compile failed. ***
    pause
    exit /b 1
)

echo.
echo [3/4] Protecting data in dist\launcher\instance ...
set "SAFE=_instance_backup_before_build"
if exist "dist\launcher\instance" (
    if exist "%SAFE%" rmdir /s /q "%SAFE%"
    xcopy "dist\launcher\instance" "%SAFE%\" /e /i /h /y >nul
    echo     Data copied to %SAFE%
)

echo.
echo [4/4] Building with PyInstaller...
pyinstaller UniPlan.spec --noconfirm --clean
if errorlevel 1 (
    echo *** Build failed. ***
    pause
    exit /b 1
)

if exist "%SAFE%" (
    xcopy "%SAFE%" "dist\launcher\instance\" /e /i /h /y >nul
    echo     Data restored to dist\launcher\instance
)

echo.
echo Done: dist\launcher\launcher.exe
pause
endlocal
