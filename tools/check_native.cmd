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
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\ /Fe:build\test_reserve.exe tests\test_reserve.c
if errorlevel 1 exit /b 1
build\test_reserve.exe
if errorlevel 1 exit /b 1
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\ /Fe:build\test_graphics.exe tests\test_graphics.c
if errorlevel 1 exit /b 1
build\test_graphics.exe
