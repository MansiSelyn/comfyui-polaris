@echo off
if not "%~1"=="_run" (
  start "Polaris Updater" cmd /d /k call "%~f0" _run
  exit /b
)
setlocal
cd /d "%~dp0"
title Polaris Updater

echo Checking for https://github.com/MansiSelyn/comfyui-polaris
git remote get-url origin 2>nul | findstr /i "MansiSelyn/comfyui-polaris" >nul
if errorlevel 1 (
  echo Not pointing at https://github.com/MansiSelyn/comfyui-polaris
  git remote get-url origin 2>nul
  goto done
)

for /f %%i in ('git rev-parse HEAD 2^>nul') do set "OLD=%%i"
echo.
git pull --ff-only
if errorlevel 1 (
  echo.
  echo Update failed. Local files were not changed by this script.
  goto done
)

for /f %%i in ('git rev-parse HEAD 2^>nul') do set "NEW=%%i"
echo.
if "%OLD%"=="%NEW%" (
  echo Already up to date. No files changed.
) else (
  echo Files changed:
  git --no-pager diff --name-status %OLD%..%NEW%
)

:done
echo.
echo Close this window with the X button.
