@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview - Setup .venv
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "PIP_USER="
set "PIP_TARGET="
set "PIP_PREFIX="
set "PIP_REQUIRE_VIRTUALENV=1"
set "PYTHONNOUSERSITE=1"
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
set "LOGFILE=%LOGDIR%\setup-latest.log"
>"%LOGFILE%" echo SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview .venv setup log
>>"%LOGFILE%" echo Program directory: %CD%
>>"%LOGFILE%" echo Virtual environment: %VENV_DIR%

echo This setup installs optional packages only inside this project's .venv folder.
echo No --user installation will be used.
>>"%LOGFILE%" echo Install target: project-local .venv; pip --user disabled.

if exist "%VENV_PY%" goto verify_venv
if exist "%VENV_DIR%" goto invalid_venv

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
if not defined PY_EXE goto no_python

echo [INFO] Checking base Python version...
>>"%LOGFILE%" echo Base Python command: %PY_EXE% %PY_ARGS%
"%PY_EXE%" %PY_ARGS% --version >>"%LOGFILE%" 2>&1
"%PY_EXE%" %PY_ARGS% -c "import sys; print(sys.version); raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto python_version_error

echo [INFO] Creating project-local .venv...
"%PY_EXE%" %PY_ARGS% -m venv "%VENV_DIR%" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto venv_error
if not exist "%VENV_PY%" goto venv_error

goto verify_venv

:verify_venv
echo [INFO] Verifying isolated Python environment...
"%VENV_PY%" -c "import sys; print('Executable:',sys.executable); print('Prefix:',sys.prefix); print('Base prefix:',sys.base_prefix); print('Isolated venv:',sys.prefix != sys.base_prefix); raise SystemExit(0 if sys.version_info >= (3,10) and sys.prefix != sys.base_prefix else 1)" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto invalid_venv
"%VENV_PY%" -m pip --version >>"%LOGFILE%" 2>&1
if errorlevel 1 (
  echo [INFO] Preparing pip inside .venv...
  "%VENV_PY%" -m ensurepip --upgrade >>"%LOGFILE%" 2>&1
  if errorlevel 1 goto pip_error
)

echo [INFO] Updating pip inside .venv...
"%VENV_PY%" -m pip install --upgrade pip >>"%LOGFILE%" 2>&1
if errorlevel 1 goto install_error

echo [INFO] Installing preview and codec dependencies into .venv. This may take several minutes...
"%VENV_PY%" -m pip install -r "%~dp0requirements-optional.txt" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto install_error

echo [INFO] Verifying installed packages and installation paths...
"%VENV_PY%" -c "import sys, site, PIL, UnityPy, lz4.frame, cryptography; print('Python:',sys.executable); print('Prefix:',sys.prefix); print('Base prefix:',sys.base_prefix); print('User site enabled:',site.ENABLE_USER_SITE); print('Pillow:',PIL.__version__); print('UnityPy:',getattr(UnityPy,'__version__','installed'))" >>"%LOGFILE%" 2>&1
if errorlevel 1 goto verify_error

echo [SUCCESS] Preview and codec dependencies are installed in this project's .venv.
echo [INFO] You can now start the app with Run.bat.
echo [INFO] The .venv folder can be deleted to remove this project's Python dependencies.
set "SETUP_EXIT=0"
goto finish

:no_python
echo [ERROR] Python 3.10 or newer was not found through py.exe or python.exe.
>>"%LOGFILE%" echo ERROR: Python 3.10+ was not found.
set "SETUP_EXIT=1"
goto finish

:python_version_error
echo [ERROR] Python 3.10 or newer is required to create this environment.
>>"%LOGFILE%" echo ERROR: Base Python version check failed.
set "SETUP_EXIT=1"
goto finish

:venv_error
echo [ERROR] Could not create .venv. See the log for the Python venv / ensurepip error.
>>"%LOGFILE%" echo ERROR: python -m venv failed or Scripts\python.exe was not created.
set "SETUP_EXIT=1"
goto finish

:invalid_venv
echo [ERROR] The existing .venv folder is incomplete or invalid.
echo Close the app, rename or delete this project's .venv folder, then run this setup again.
>>"%LOGFILE%" echo ERROR: Existing .venv failed validation. It was not deleted or modified automatically.
set "SETUP_EXIT=1"
goto finish

:pip_error
echo [ERROR] pip could not be prepared inside .venv. See the log.
>>"%LOGFILE%" echo ERROR: ensurepip failed.
set "SETUP_EXIT=1"
goto finish

:install_error
echo [ERROR] Dependency installation failed. Full pip output is in the log.
>>"%LOGFILE%" echo ERROR: pip upgrade or requirements installation failed.
set "SETUP_EXIT=1"
goto finish

:verify_error
echo [ERROR] Package verification failed. See the log.
>>"%LOGFILE%" echo ERROR: Preview / codec import verification failed.
set "SETUP_EXIT=1"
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
if not defined SETUP_EXIT set "SETUP_EXIT=1"
exit /b %SETUP_EXIT%
