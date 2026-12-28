@echo off
setlocal DisableDelayedExpansion
set "runtime=%~dp0python\python.exe"
set "client=%~dp0mo2aibridge_research"
if not exist "%runtime%" goto incomplete
if not exist "%client%\__main__.py" goto incomplete
if not exist "%~dp0skyrim_autotest\__init__.py" goto incomplete
if "%~1"=="" goto help
"%runtime%" -B -I -X utf8 "%client%" %*
exit /b %errorlevel%

:help
"%runtime%" -B -I -X utf8 "%client%" --help
exit /b %errorlevel%

:incomplete
echo Extract the complete MO2 Bridge Research archive into its own directory. 1>&2
exit /b 2
