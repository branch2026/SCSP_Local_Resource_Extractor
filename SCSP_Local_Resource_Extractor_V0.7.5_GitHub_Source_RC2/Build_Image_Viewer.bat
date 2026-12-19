@echo off
setlocal EnableExtensions
pushd "%~dp0source\image_viewer_native"
if errorlevel 1 exit /b 1
where cl.exe >nul 2>nul
if errorlevel 1 (
  if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" (
    for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do call "%%i\Common7\Tools\VsDevCmd.bat" -arch=x64
  )
)
where cl.exe >nul 2>nul
if errorlevel 1 (
  echo [INFO] VS C++ toolchain not found. CPU image viewer remains available.
  goto failed
)
cl /nologo /EHsc /std:c++17 /O2 /MT /W4 /utf-8 /DUNICODE /D_UNICODE native_viewer.cpp /link d2d1.lib user32.lib gdi32.lib ole32.lib /out:SCSP_Image_Viewer.build.exe
if errorlevel 1 goto failed
move /y SCSP_Image_Viewer.build.exe SCSP_Image_Viewer.exe >nul
if errorlevel 1 goto failed
del /q native_viewer.obj >nul 2>nul
echo [INFO] Direct2D image viewer built.
popd
exit /b 0
:failed
popd
exit /b 1
