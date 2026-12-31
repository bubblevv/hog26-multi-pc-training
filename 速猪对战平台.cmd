@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 -m tools.hog_lab.serve --matches --port 8773 --idle-minutes 240
if errorlevel 1 pause
