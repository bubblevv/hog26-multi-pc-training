@echo off
setlocal
cd /d "%~dp0"
set "OPENBLAS_NUM_THREADS=1"
python -B -X utf8 -m tools.hog_lab.serve --matches --native-mumu 0 --render-mumu 2 --port 8775 --idle-minutes 0
if errorlevel 1 pause
