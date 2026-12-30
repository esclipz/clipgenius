@echo off
setlocal
cd /d "%~dp0"
title ClipGenius - Local Test
echo ClipGenius private beta - local test
echo This uses your own computer. No paid cloud server or API key is required.
echo.
where docker >nul 2>&1
if errorlevel 1 goto missing
docker info >nul 2>&1
if errorlevel 1 goto notready
if not exist Dockerfile goto wrongfolder
echo Building ClipGenius. The first build can take several minutes.
docker build -t clipgenius-v2 .
if errorlevel 1 goto failed
for /f %%K in ('powershell -NoProfile -Command "[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')"') do set "CG_KEY=%%K"
if not defined CG_KEY goto failed
set "CG_NAME=clipgenius-local-%CG_KEY:~0,8%"
echo Starting a private server on this computer...
docker run --rm -d --name %CG_NAME% -p 127.0.0.1:8000:8000 -e CLIPGENIUS_TOKEN=%CG_KEY% clipgenius-v2
if errorlevel 1 goto failed
powershell -NoProfile -Command "for($i=0;$i -lt 45;$i++){try {if((Invoke-RestMethod -Uri http://localhost:8000/api/health -TimeoutSec 2).status -eq 'ready'){exit 0}} catch{}; Start-Sleep -Seconds 1}; exit 1"
if errorlevel 1 goto serverfailed
echo.
echo YOUR PRIVATE BETA ACCESS KEY:
echo %CG_KEY%
echo.
echo In the website, open Settings and enter:
echo Server URL: http://localhost:8000
echo Beta access key: the key shown above.
echo Keep this window open while you use ClipGenius.
start "" "http://localhost:8000"
echo.
echo When you have downloaded your clips, press any key here to stop the server.
pause >nul
docker stop %CG_NAME% >nul 2>&1
echo Local server stopped. Temporary clips have been removed.
pause
exit /b 0
:serverfailed
echo The server did not become ready. Showing logs:
docker logs %CG_NAME%
docker stop %CG_NAME% >nul 2>&1
goto failed
:missing
echo Docker Desktop is not installed. Install the free personal version first.
goto enderror
:notready
echo Docker Desktop is not running. Open it from the Start menu, wait until it is ready, then try again.
goto enderror
:wrongfolder
echo Extract all the ZIP files before running this script.
goto enderror
:failed
echo Setup failed. Check the error above. If port 8000 is already in use, close the other local server first.
:enderror
echo No paid service was purchased. You can send the error text to ChatGPT, but do not send your access key.
pause
exit /b 1
