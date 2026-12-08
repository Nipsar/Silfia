@echo off
chcp 65001 >nul
set "P=%USERPROFILE%\Irene\installer_files\env\python.exe"
if not exist "%P%" (
  echo Не найден Python Сильфии: %P%
  pause
  exit /b 1
)
"%P%" -u "%~dp0install_0941.py"
echo.
pause
