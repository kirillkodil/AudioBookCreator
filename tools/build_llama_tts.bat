@echo off
rem ============================================================================
rem  Builds llama-tts.exe (llama.cpp TTS tool) with VoxCPM2 support.
rem  Uses Visual Studio Build Tools (MSVC + bundled CMake/Ninja) and the
rem  llama.cpp source tree that already contains VoxCPM2 support.
rem
rem  Variables (all overridable, see README "Environment variables"):
rem    LLAMA_CPP_SRC  llama.cpp source tree (default %USERPROFILE%\.unsloth\llama.cpp)
rem    VSROOT         Visual Studio install root (auto-detected via vswhere)
rem ============================================================================
setlocal EnableDelayedExpansion

set "ROOT=%~dp0.."

rem --- llama.cpp source: environment override, then standard default ---
if not defined LLAMA_CPP_SRC set "LLAMA_CPP_SRC=%USERPROFILE%\.unsloth\llama.cpp"
set "SRCDIR=%LLAMA_CPP_SRC%"

rem --- Visual Studio: auto-detect via vswhere, else common default layout ---
set "VSROOT="
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" for /f "usebackq delims=" %%p in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%p"
if not defined VSROOT for /d %%D in ("%ProgramFiles(x86)%\Microsoft Visual Studio\*\BuildTools") do if not defined VSROOT set "VSROOT=%%~fD"
if not defined VSROOT (
    echo ERROR: Visual Studio Build Tools not found. Install them or set VSROOT.
    exit /b 1
)

set "CMBIN=%VSROOT%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin"
set "CMAKE=%CMBIN%\cmake.exe"
set "BUILDDIR=%ROOT%\build\llama-cpp"
set "OUTDIR=%ROOT%\bin"

if not exist "%SRCDIR%\tools\tts\tts.cpp" (
    echo ERROR: llama.cpp source with TTS support not found at %SRCDIR%
    echo        Set LLAMA_CPP_SRC to a valid source tree, e.g.:
    echo        set LLAMA_CPP_SRC=D:\src\llama.cpp
    exit /b 1
)

call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1

rem The sandboxed shell may strip PROCESSOR_ARCHITECTURE; CMake needs it to
rem detect the host architecture (otherwise it builds a slow generic CPU build).
if not defined PROCESSOR_ARCHITECTURE set "PROCESSOR_ARCHITECTURE=AMD64"
if not defined PROCESSOR_ARCHITEW6432 set "PROCESSOR_ARCHITEW6432=AMD64"

echo [1/3] Configuring CMake project...
"%CMAKE%" -S "%SRCDIR%" -B "%BUILDDIR%" -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=OFF -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_TESTS=OFF -DGGML_RPC=OFF -DLLAMA_CONNECT=OFF || exit /b 1

echo [2/3] Building llama-tts (this can take 5-20 minutes)...
"%CMAKE%" --build "%BUILDDIR%" --target llama-tts -j 12 || exit /b 1

echo [3/3] Copying result to project bin folder...
if not exist "%OUTDIR%" mkdir "%OUTDIR%"
copy /Y "%BUILDDIR%\bin\llama-tts.exe" "%OUTDIR%\" >nul
copy /Y "%BUILDDIR%\bin\*.dll" "%OUTDIR%\" >nul 2>nul

echo.
echo BUILD_OK: %OUTDIR%\llama-tts.exe
endlocal
