@echo off
rem ShadowDepth installer: double click this file. Options are passed to install.ps1.
powershell -NoProfile -ExecutionPolicy ByPass -File "%~dp0install.ps1" %*
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
