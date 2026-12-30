@echo off
setlocal
pushd "%~dp0" || exit /b 1
call opencode .
if errorlevel 1 pause
popd
