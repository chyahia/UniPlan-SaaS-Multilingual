@echo off
chcp 65001 >nul
setlocal
REM ============================================================
REM  Build the desktop version (exe) of UniPlan WITHOUT running the tests
REM  (use build_exe.bat to run the tests first)
REM  1) Compiles the translation files (.mo), only those that changed
REM  2) Protects the data folder dist\launcher\instance if it exists
REM  3) Builds the program from UniPlan.spec
REM  Output: dist\launcher\launcher.exe
REM ============================================================
cd /d "%~dp0"

if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"

echo.
echo [1/3] Translations...
python compile_translations.py
if errorlevel 1 (
    echo *** Translation compile failed. ***
    pause
    exit /b 1
)

echo.
echo [2/3] Protecting data in dist\launcher\instance ...
set "SAFE=_instance_backup_before_build"
if exist "dist\launcher\instance" (
    if exist "%SAFE%" rmdir /s /q "%SAFE%"
    xcopy "dist\launcher\instance" "%SAFE%\" /e /i /h /y >nul
    echo     Data copied to %SAFE%
)

echo.
echo [3/3] Building with PyInstaller...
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
