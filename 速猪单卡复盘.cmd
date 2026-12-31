@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 -m tools.hog_lab.serve --examples --port 8767 --idle-minutes 240
if errorlevel 1 pause
