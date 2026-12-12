@echo off
rem Branch realistic-look (own renderer towards an Unreal-like look): starts this working copy with the Python environment of the
rem main project folder. The window title carries a tag so it cannot be confused with the regular Mule.
setlocal
cd /d "%~dp0"
set "VPY=..\..\..\.venv\Scripts\pythonw.exe"
if not exist "%VPY%" (
    echo The Python environment of the main folder was not found: %VPY%
    pause
    exit /b 1
)
set "MULE_TITLE_TAG=Realistic Look"
start "" "%VPY%" -m sketch_machine
exit /b 0
