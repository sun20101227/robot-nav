@echo off
setlocal
where node >nul 2>nul
if errorlevel 1 (
  echo Node.js 20 or newer is required. Install the official Node.js LTS and retry.
  pause
  exit /b 1
)
node "%~dp0web\server.mjs"
if errorlevel 1 pause
