@echo off
rem Builds build\examples\HelloCarrots.zip. Run from any directory.
setlocal
rem Any Visual Studio (or Build Tools) with the C++ x64 tools.
set "PATH=%PATH%;%ProgramFiles(x86)%\Microsoft Visual Studio\Installer"
set VS=
for /f "usebackq delims=" %%i in (`vswhere.exe -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS (echo Visual Studio with the C++ x64 tools not found & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "OUT=%~dp0..\..\build\examples"
if not exist "%OUT%\hello" mkdir "%OUT%\hello"
rem /MT: no Visual C++ runtime needed on the player's PC.
cl /nologo /O2 /MT /W3 /LD /Fo"%OUT%\hello\\" "%~dp0hello.c" /link /OUT:"%OUT%\hello\HelloCarrots.dll" /IMPLIB:"%OUT%\hello\hello.lib" || exit /b 1
copy /y "%~dp0manifest.json" "%OUT%\hello" >nul || exit /b 1
if exist "%OUT%\HelloCarrots.zip" del "%OUT%\HelloCarrots.zip"
rem Windows' own tar writes zips.
"%SystemRoot%\System32\tar.exe" -a -c -f "%OUT%\HelloCarrots.zip" -C "%OUT%\hello" manifest.json HelloCarrots.dll || exit /b 1
echo built %OUT%\HelloCarrots.zip
