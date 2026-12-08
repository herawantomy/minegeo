@echo off
rem MineGeo setup - sets PY to a 64-bit Python 3.13 on this PC (python on PATH, py launcher, or the per-user
rem install), or leaves PY empty when there is none.
set "PY="
set "PYCHK=import sys;sys.exit(0 if sys.version_info[:2]==(3,13) and sys.maxsize>2**32 else 1)"
python -c "%PYCHK%" >nul 2>&1 && goto :onpath
py -3.13 -c "%PYCHK%" >nul 2>&1 && goto :launcher
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
goto :eof
:onpath
for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)"') do set "PY=%%i"
goto :eof
:launcher
for /f "delims=" %%i in ('py -3.13 -c "import sys;print(sys.executable)"') do set "PY=%%i"
goto :eof
