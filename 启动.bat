@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "POOL=%~1"
set "PORT=%~2"
rem 有 pool.exe 就免装 Python 直接跑；否则回退系统/启动器 Python
set "RUN="
if exist "dist\pool.exe" set "RUN=dist\pool.exe"
if not defined RUN if exist "pool.exe" set "RUN=pool.exe"
if not defined RUN set "RUN=python pool.py"
if not defined POOL if exist "data\config.json" for /f "usebackq delims=" %%i in (`%RUN% config --key pool`) do set "POOL=%%i"
if not defined PORT if exist "data\config.json" for /f "usebackq delims=" %%i in (`%RUN% config --key port`) do set "PORT=%%i"
if not defined POOL goto usage
if not defined PORT set "PORT=8765"
echo [pool] %POOL%
echo [port] %PORT%
%RUN% serve "%POOL%" --port %PORT%
goto end
:usage
echo usage: qi-dong.bat "D:\path	o\pool" [port]
echo   no args = read pool/port from data\config.json
:end
pause
