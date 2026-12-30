@echo off
setlocal

if not defined REPRO_BUILD_DIR (
    echo Run repro.py to build and test the harness.
    exit /b 1
)
if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" goto compile
set "locator=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%locator%" goto missing
for /f "usebackq delims=" %%i in (`"%locator%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vs=%%i"
if not defined vs goto missing
call "%vs%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
:compile
pushd "%REPRO_BUILD_DIR%" || exit /b 1
lib /nologo /machine:x64 /def:"src\mscoree.def" /out:mscoree.lib || exit /b 1
set "LIB=%CD%;%LIB%"
cl /nologo /clr /EHa /MD /O2 /LD src\Entry.cpp /link /OUT:Entry.dll || exit /b 1
cl /nologo /std:c++17 /EHsc /O2 /MT /LD src\MockHook.cpp /link /OUT:ScriptHookRDR2.dll /IMPLIB:MockHook.lib || exit /b 1
cl /nologo /std:c++17 /EHsc /O2 /MT /LD src\Host.cpp MockHook.lib /link /OUT:ProbeHost.dll || exit /b 1
dotnet build src\Probe.csproj -c Release -p:CoopDir="%REPRO_BUILD_DIR%\RDR2Coop" -o "%REPRO_BUILD_DIR%\probe" || exit /b 1
copy /y "probe\Probe.dll" "RDR2Coop\Probe.dll" >nul || exit /b 1
popd
exit /b 0
:missing
echo Install Visual Studio Build Tools with x64 C++ and C++/CLI support.
exit /b 1
