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
if not "%errorlevel%"=="0" exit /b 1
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\ /Fe:build\test_battle.exe tests\test_battle.c
if errorlevel 1 exit /b 1
build\test_battle.exe
if not "%errorlevel%"=="0" exit /b 1
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\ /Fe:build\test_graphics.exe tests\test_graphics.c
if errorlevel 1 exit /b 1
build\test_graphics.exe
if not "%errorlevel%"=="0" exit /b 1
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\ /Fe:build\test_art.exe tests\test_art.c
if errorlevel 1 exit /b 1
build\test_art.exe
if not "%errorlevel%"=="0" exit /b 1
if /I not "%~1"=="windows" exit /b 0
if not exist build\pc\native mkdir build\pc\native
if exist build\pc\native\d3d9.dll exit /b 3
cl /nologo /O2 /W4 /WX /MT /utf-8 /Fo:build\pc\native\ /Fe:build\pc\native\test_windows_device.exe tests\test_windows_device.c /link user32.lib ole32.lib xinput9_1_0.lib comctl32.lib imm32.lib d3d9.lib
if errorlevel 1 exit /b 1
build\pc\native\test_windows_device.exe
if not "%errorlevel%"=="0" exit /b 1
