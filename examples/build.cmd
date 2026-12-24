@echo off
rem Builds a mod with code: build.cmd <folder> <ModName>, for example: build.cmd hello HelloCarrots
rem The folder (here, or a path of your own) has manifest.json and one or more .c or .cpp files.
rem The result is build\examples\<ModName>.zip.
setlocal
if "%~2"=="" (echo usage: build.cmd ^<folder^> ^<ModName^> & exit /b 1)
set "SRC=%~dp0%~1"
if not exist "%SRC%\manifest.json" set "SRC=%~f1"
if not exist "%SRC%\manifest.json" (echo no manifest.json in %~1 & exit /b 1)
rem Any Visual Studio (or Build Tools) with the C++ x64 tools.
set "PATH=%PATH%;%ProgramFiles(x86)%\Microsoft Visual Studio\Installer"
set VS=
for /f "usebackq delims=" %%i in (`vswhere.exe -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS (echo Visual Studio with the C++ x64 tools not found & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "OUT=%~dp0..\build\examples"
if not exist "%OUT%\%~2" mkdir "%OUT%\%~2"
set FILES=
for %%f in ("%SRC%\*.c" "%SRC%\*.cpp") do call set FILES=%%FILES%% "%%~ff"
rem /MT: no Visual C++ runtime needed on the player's PC.
cl /nologo /O2 /MT /W3 /LD /I"%~dp0." /Fo"%OUT%\%~2\\" %FILES% /link /OUT:"%OUT%\%~2\%~2.dll" /IMPLIB:"%OUT%\%~2\%~2.lib" || exit /b 1
copy /y "%SRC%\manifest.json" "%OUT%\%~2" >nul || exit /b 1
if exist "%OUT%\%~2.zip" del "%OUT%\%~2.zip"
rem Windows' own tar writes zips.
"%SystemRoot%\System32\tar.exe" -a -c -f "%OUT%\%~2.zip" -C "%OUT%\%~2" manifest.json "%~2.dll" || exit /b 1
echo built %OUT%\%~2.zip
