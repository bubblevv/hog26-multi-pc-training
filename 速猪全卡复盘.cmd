@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 -m tools.hog_lab.serve
if errorlevel 1 pause
