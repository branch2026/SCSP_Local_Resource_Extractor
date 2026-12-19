@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview - Diagnostics
set "PYTHONUTF8=1"
set "PY_EXE="
set "PY_ARGS="
set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
if defined LOCALAPPDATA (
  set "LOGDIR=%LOCALAPPDATA%\SCSP_Local_Resource_Extractor_V0_3_0\logs"
) else (
  set "LOGDIR=%USERPROFILE%\SCSP_Local_Resource_Extractor_V0_3_0\logs"
)
if not exist "%LOGDIR%" mkdir "%LOGDIR%" >nul 2>&1
set "LOGFILE=%LOGDIR%\diagnostics-latest.txt"
>"%LOGFILE%" echo SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview diagnostics
>>"%LOGFILE%" echo Date: %DATE% %TIME%
>>"%LOGFILE%" echo Program folder: %CD%
>>"%LOGFILE%" echo .venv folder exists:
if exist "%VENV_DIR%" (echo YES>>"%LOGFILE%") else (echo NO>>"%LOGFILE%")
>>"%LOGFILE%" echo .venv Python exists:
if exist "%VENV_PY%" (echo YES>>"%LOGFILE%") else (echo NO>>"%LOGFILE%")
>>"%LOGFILE%" echo.
>>"%LOGFILE%" echo ==== Python Launcher ====
where py >>"%LOGFILE%" 2>&1
py -0p >>"%LOGFILE%" 2>&1
py -3 --version >>"%LOGFILE%" 2>&1
>>"%LOGFILE%" echo.
>>"%LOGFILE%" echo ==== Python command ====
where python >>"%LOGFILE%" 2>&1
python --version >>"%LOGFILE%" 2>&1

if exist "%VENV_PY%" (
  set "PY_EXE=%VENV_PY%"
  >>"%LOGFILE%" echo Selected interpreter: project .venv
) else (
  where py >nul 2>&1
  if not errorlevel 1 (
    py -3 --version >nul 2>&1
    if not errorlevel 1 (
      set "PY_EXE=py"
      set "PY_ARGS=-3"
    )
  )
  if not defined PY_EXE (
    where python >nul 2>&1
    if not errorlevel 1 (
      python --version >nul 2>&1
      if not errorlevel 1 set "PY_EXE=python"
    )
  )
  >>"%LOGFILE%" echo Selected interpreter: system Python fallback
)
>>"%LOGFILE%" echo Selected command: %PY_EXE% %PY_ARGS%
>>"%LOGFILE%" echo.
>>"%LOGFILE%" echo ==== Selected Python details / packages ====
if defined PY_EXE "%PY_EXE%" %PY_ARGS% -c "import sys,site,importlib.util as u; print('Executable:',sys.executable); print('Version:',sys.version); print('Prefix:',sys.prefix); print('Base prefix:',sys.base_prefix); print('In venv:',sys.prefix != sys.base_prefix); print('User site enabled:',site.ENABLE_USER_SITE); print('Tkinter:',bool(u.find_spec('tkinter'))); print('Pillow:',bool(u.find_spec('PIL'))); print('UnityPy:',bool(u.find_spec('UnityPy')))" >>"%LOGFILE%" 2>&1
if defined PY_EXE "%PY_EXE%" %PY_ARGS% -m pip --version >>"%LOGFILE%" 2>&1
if not defined PY_EXE echo ERROR: No working Python 3 launcher found.>>"%LOGFILE%"
>>"%LOGFILE%" echo.
>>"%LOGFILE%" echo ==== Required files ====
if exist "source\main.py" (echo source\main.py: FOUND>>"%LOGFILE%") else (echo source\main.py: MISSING>>"%LOGFILE%")
if exist "requirements-optional.txt" (echo requirements-optional.txt: FOUND>>"%LOGFILE%") else (echo requirements-optional.txt: MISSING>>"%LOGFILE%")

echo [INFO] Diagnostics saved to:
echo "%LOGFILE%"
echo.
type "%LOGFILE%"
echo.
echo Press any key to close this window.
pause >nul
endlocal
