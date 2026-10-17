@echo off
setlocal
where node >nul 2>nul
if errorlevel 1 (
 echo Node.js 20 or newer is required.
 pause
 exit /b 1
)
node "%~dp0tools\start-dual.mjs"
if errorlevel 1 pause
