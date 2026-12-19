@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview
set "PYTHONUTF8=1"
set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "PY_EXE="
set "PY_ARGS="

if defined LOCALAPPDATA (
  set "LOGDIR=%LOCALAPPDATA%\SCSP_Local_Resource_Extractor_V0_3_0\logs"
) else (
  set "LOGDIR=%USERPROFILE%\SCSP_Local_Resource_Extractor_V0_3_0\logs"
)
if not exist "%LOGDIR%" mkdir "%LOGDIR%" >nul 2>&1
set "LOGFILE=%LOGDIR%\run-latest.log"
>"%LOGFILE%" echo SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview startup log
>>"%LOGFILE%" echo Program directory: %CD%

if exist "%VENV_PY%" (
  set "PY_EXE=%VENV_PY%"
  echo [INFO] Using project virtual environment: .venv
  >>"%LOGFILE%" echo Python environment: project .venv
) else (
  echo [ERROR] Project .venv is missing or incomplete. Run Setup_Optional_Dependencies.bat first.
  >>"%LOGFILE%" echo ERROR: Project .venv Python missing.
  set "APP_EXIT=1"
  goto finish
)

echo [INFO] Python command: %PY_EXE% %PY_ARGS%
>>"%LOGFILE%" echo Python command: %PY_EXE% %PY_ARGS%
"%PY_EXE%" %PY_ARGS% --version >>"%LOGFILE%" 2>&1
"%PY_EXE%" %PY_ARGS% -c "import sys; print('Executable:', sys.executable); print('Prefix:', sys.prefix); print('Base prefix:', sys.base_prefix); raise SystemExit(0 if sys.version_info >= (3,10) and sys.prefix != sys.base_prefix else 1)" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto python_version_error
"%PY_EXE%" %PY_ARGS% -c "import tkinter; print('Tkinter import: OK')" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto tkinter_error
"%PY_EXE%" %PY_ARGS% -c "import importlib.util as u; print('Pillow:', bool(u.find_spec('PIL'))); print('UnityPy:', bool(u.find_spec('UnityPy')))" >>"%LOGFILE%" 2>&1

if not defined SCSP_IMAGE_VIEWER_CPU if not exist "%~dp0source\image_viewer_native\SCSP_Image_Viewer.exe" (
  echo [INFO] Building optional Direct2D image viewer using local Visual Studio...
  call "%~dp0Build_Image_Viewer.bat" >>"%LOGFILE%" 2>&1
  cd /d "%~dp0"
)
echo [INFO] Starting the application. Please wait...
"%PY_EXE%" %PY_ARGS% source\main.py >>"%LOGFILE%" 2>&1
set "APP_EXIT=%ERRORLEVEL%"
if not "%APP_EXIT%"=="0" echo [ERROR] The application exited with an error.
goto finish

:no_python
echo [ERROR] Python 3.10 or newer was not found through py.exe or python.exe.
>>"%LOGFILE%" echo ERROR: Python 3.10+ was not found.
set "APP_EXIT=1"
goto finish

:python_version_error
echo [ERROR] Python 3.10 or newer in a valid project .venv is required.
>>"%LOGFILE%" echo ERROR: Python version check failed; Python 3.10+ required.
set "APP_EXIT=1"
goto finish

:tkinter_error
echo [ERROR] Tkinter could not be imported. Check the Python installation's Tcl/Tk component.
>>"%LOGFILE%" echo ERROR: Tkinter import failed.
set "APP_EXIT=1"
goto finish

:finish
echo.
echo [INFO] Diagnostic log: "%LOGFILE%"
echo ---------------- LOG BEGIN ----------------
type "%LOGFILE%"
echo ----------------- LOG END -----------------
echo.
echo Press any key to close this window.
pause >nul
if not defined APP_EXIT set "APP_EXIT=0"
exit /b %APP_EXIT%
