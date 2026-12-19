@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title SCSP Local Resource Extractor V0.7.5-dev_GUI_Preview - Build NAudio listener
where dotnet >nul 2>&1
if errorlevel 1 goto missing
dotnet --list-sdks | findstr /b /c:"9." >nul
if errorlevel 1 goto missing
rem Explicit one-time build. NuGet restore may require internet. No game resources are downloaded.
dotnet publish "source\listen_player\SCSPListenPlayer.csproj" -c Release -r win-x64 --self-contained false -o "tools\ListenPlayer"
if errorlevel 1 goto failed
if not exist "tools\ListenPlayer\SCSPListenPlayer.exe" goto failed
echo [OK] Listener built. Start Run.bat normally.
pause
exit /b 0
:missing
echo [ERROR] Install .NET 9 SDK x64 (Desktop Runtime alone is not enough to compile).
echo https://dotnet.microsoft.com/download/dotnet/9.0
pause
exit /b 1
:failed
echo [ERROR] Build failed. Check SDK and NuGet restore output above.
pause
exit /b 1
