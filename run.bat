@echo off
REM Start the Task Tracker on Windows. Extra args are passed through, e.g. run.bat --port 9000
cd /d "%~dp0"
where py >nul 2>nul && (py -3 server.py %* & goto :eof)
python server.py %*
