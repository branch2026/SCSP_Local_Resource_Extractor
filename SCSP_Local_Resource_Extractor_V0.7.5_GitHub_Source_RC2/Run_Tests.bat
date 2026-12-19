@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview - Tests
set "PYTHONUTF8=1"
set "PY_EXE="
set "PY_ARGS="
set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "TEST_EXIT=1"
if exist "%VENV_PY%" (
  set "PY_EXE=%VENV_PY%"
) else (
  echo [ERROR] Project .venv is missing or incomplete. Run Setup_Optional_Dependencies.bat first.
  goto done
)
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) and sys.prefix != sys.base_prefix else 1)"
if errorlevel 1 goto done
echo [INFO] Running automated tests with %PY_EXE% %PY_ARGS%...
"%PY_EXE%" %PY_ARGS% -m unittest discover -s tests -v
set "TEST_EXIT=%ERRORLEVEL%"
echo.
if "%TEST_EXIT%"=="0" (echo [SUCCESS] All tests passed.) else (echo [ERROR] Tests failed with exit code %TEST_EXIT%.)
:done
echo.
echo Press any key to close this window.
pause >nul
endlocal & exit /b %TEST_EXIT%
