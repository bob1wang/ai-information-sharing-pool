@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
set "POOL=%~1"
set "PORT=%~2"
if not defined POOL if exist "data\config.json" for /f "usebackq delims=" %%i in (`%PY% -c "import json;print(json.load(open(r'data\config.json',encoding='utf-8')).get('pool',''))"`) do set "POOL=%%i"
if not defined PORT if exist "data\config.json" for /f "usebackq delims=" %%i in (`%PY% -c "import json;print(json.load(open(r'data\config.json',encoding='utf-8')).get('port',8765))"`) do set "PORT=%%i"
if not defined POOL goto usage
if not defined PORT set "PORT=8765"
echo [pool] %POOL%
echo [port] %PORT%
%PY% pool.py serve "%POOL%" --port %PORT%
goto end
:usage
echo usage: qi-dong.bat "D:\path\to\pool" [port]
echo   no args = read pool/port from data\config.json
:end
pause
