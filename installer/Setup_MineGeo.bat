@echo off
rem MineGeo - offline setup, run once per PC (run again to update). No internet, no administrator rights.
rem Installs Python 3.13 for this user if missing, a private environment in %MINEGEO_HOME% (default
rem %USERPROFILE%\MineGeo\app), MineGeo and its packages from files\wheels only, the demo data, and a desktop shortcut.
rem Not under AppData: the Microsoft Store Python silently redirects AppData\Local writes into its own package
rem folder, so an environment made there is not found at the path asked for.
rem Options:  /noshortcut  do not touch the desktop (used for test installs)
title MineGeo - setup
setlocal
cd /d "%~dp0"
if not defined MINEGEO_HOME set "MINEGEO_HOME=%USERPROFILE%\MineGeo\app"
echo.
echo  MineGeo setup
echo  -------------
call "%~dp0files\find_python.cmd"
if defined PY goto :venv
echo  [..] Python 3.13 not found - installing it for this user (1-2 minutes) ...
for %%f in ("%~dp0files\python-3.13*-amd64.exe") do "%%f" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 InstallLauncherAllUsers=0 Include_test=0 Include_doc=0 Include_tcltk=0
call "%~dp0files\find_python.cmd"
if not defined PY (
  echo  [X] Python could not be installed. Run the python-3.13 installer in the files folder by hand, then run this setup again.
  goto :end
)
echo  [OK] Python 3.13 installed.
:venv
if not exist "%MINEGEO_HOME%\venv\Scripts\python.exe" (
  echo  [..] Making the MineGeo environment in %MINEGEO_HOME% ...
  "%PY%" -m venv "%MINEGEO_HOME%\venv" || (echo  [X] The environment could not be made. & goto :end)
)
if not exist "%MINEGEO_HOME%\venv\Scripts\python.exe" (
  echo  [X] The environment was made somewhere else ^(redirected^). Run this setup again with a folder outside
  echo      AppData, e.g.:  set MINEGEO_HOME=C:\MineGeo  then  Setup_MineGeo.bat
  goto :end
)
echo  [..] Installing MineGeo from this folder (offline) ...
"%MINEGEO_HOME%\venv\Scripts\python.exe" -m pip install --no-index --find-links "%~dp0files\wheels" --upgrade --quiet "minegeo[db,duckdb]"
if errorlevel 1 (echo  [X] MineGeo could not be installed - see the messages above. & goto :end)
rem the same version number again (a rebuilt installer) is not replaced by --upgrade: always refresh MineGeo itself
"%MINEGEO_HOME%\venv\Scripts\python.exe" -m pip install --no-index --find-links "%~dp0files\wheels" --force-reinstall --no-deps --quiet minegeo
if errorlevel 1 (echo  [X] MineGeo could not be installed - see the messages above. & goto :end)
rem one quoted token only: cmd strips the outer quotes when a for /f command holds more than two
for /f "usebackq tokens=2" %%v in (`"%MINEGEO_HOME%\venv\Scripts\python.exe" -m minegeo.cli --version`) do set "MGV=%%v"
if not defined MGV (echo  [X] MineGeo does not start in the new environment - see the messages above. & goto :end)
echo  [OK] MineGeo %MGV% installed.
if exist "%~dp0files\demo_mine" (
  robocopy "%~dp0files\demo_mine" "%MINEGEO_HOME%\demo_mine" /MIR /NJH /NJS /NFL /NDL /NP >nul
  echo  [OK] Demo data copied.
)
(
  echo @echo off
  echo rem MineGeo launcher made by Setup_MineGeo.bat
  echo set "MINEGEO_DEMO=%MINEGEO_HOME%\demo_mine"
  echo "%MINEGEO_HOME%\venv\Scripts\python.exe" -m minegeo.cli app
  echo if errorlevel 1 pause
) > "%MINEGEO_HOME%\MineGeo.cmd"
echo  [OK] Launcher: %MINEGEO_HOME%\MineGeo.cmd
if /i "%~1"=="/noshortcut" goto :done
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0files\make_shortcut.ps1" -Launcher "%MINEGEO_HOME%\MineGeo.cmd"
:done
echo.
echo  Done. Start MineGeo from the desktop shortcut; it opens in the browser.
:end
echo.
if /i not "%~1"=="/noshortcut" pause
endlocal
