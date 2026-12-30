@echo off
setlocal
cd /d "%~dp0.."
if not defined VSCMD_ARG_TGT_ARCH (
    if not defined SKY3_VCVARS32 (
        for /f "delims=" %%i in ('"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do set "SKY3_VCVARS32=%%i\VC\Auxiliary\Build\vcvars32.bat"
    )
)
if not defined VSCMD_ARG_TGT_ARCH call "%SKY3_VCVARS32%" >nul
if /I not "%VSCMD_ARG_TGT_ARCH%"=="x86" exit /b 2
if not exist build mkdir build
if not defined SKY3_FXC set "SKY3_FXC=%WindowsSdkDir%bin\%WindowsSDKVersion%x64\fxc.exe"
if not exist "%SKY3_FXC%" set "SKY3_FXC=fxc.exe"
for %%S in (scene surface atlas feature detail world actor) do (
    "%SKY3_FXC%" /nologo /O3 /WX /T ps_3_0 /E main /Vn s3_%%S_ps /Fh build\%%S_ps.h native\%%S.hlsl
    if errorlevel 1 exit /b 1
)
for %%S in (1 2 3) do (
    "%SKY3_FXC%" /nologo /O3 /WX /T ps_3_0 /E main /D S3_ART=%%S /Vn s3_relief%%S_ps /Fh build\relief%%S_ps.h native\relief.hlsl
    if errorlevel 1 exit /b 1
)
"%SKY3_FXC%" /nologo /O3 /WX /T vs_2_0 /E main /Vn s3_project_vs /Fh build\project_vs.h native\project.hlsl
if errorlevel 1 exit /b 1
set "OUT=build"
set "PCFLAGS="
set "PCLIBS="
if /I "%~1"=="windows" (
    set "OUT=build\pc"
    set "PCFLAGS=/DSKY3_WINDOWS"
    set "PCLIBS=ole32.lib xinput9_1_0.lib comctl32.lib imm32.lib"
)
if not exist "%OUT%" mkdir "%OUT%"
cl /nologo /O2 /W4 /WX /MT /LD /utf-8 %PCFLAGS% /Fo:%OUT%\ /Fe:%OUT%\Sky3Companion.dll native\bridge.c /link user32.lib %PCLIBS% /Brepro /INCREMENTAL:NO
if errorlevel 1 exit /b 1
dumpbin /exports %OUT%\Sky3Companion.dll | findstr lb_init
