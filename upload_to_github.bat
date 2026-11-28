@echo off
cd /d "%~dp0"
echo =========================================================
echo       JobShield AI - Fix and Upload to GitHub
echo =========================================================
echo.
echo Fixing folders and uploading your clean code to:
echo https://github.com/harsh200345-del/JobShield-Ai
echo.
git push -u origin main --force
echo.
if %ERRORLEVEL% EQU 0 (
    echo =====================================================
    echo   DONE! Your code and folders are uploaded cleanly!
    echo   Check your GitHub page now:
    echo   https://github.com/harsh200345-del/JobShield-Ai
    echo =====================================================
) else (
    echo An error occurred. Please check your internet connection
    echo or sign in to GitHub if a browser window appeared.
)
echo.
pause
