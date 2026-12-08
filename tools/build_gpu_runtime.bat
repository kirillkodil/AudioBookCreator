@echo off
rem ============================================================================
rem  Builds llama-tts.exe as a SHARED-library build with dynamic backend
rem  loading (GGML_BACKEND_DL=ON), then assembles bin\cuda\ with:
rem    - our freshly built llama-tts.exe + llama/ggml/mtmd shared libs
rem    - ggml-cuda.dll  (prebuilt, from the llama.cpp source tree build)
rem    - cublas64_13.dll / cublasLt64_13.dll (CUDA 13 runtime, LM Studio vendor)
rem  At runtime ggml.dll scans the exe folder, finds ggml-cuda.dll (fallback
rem  path for plain backend names) and registers the NVIDIA CUDA backend.
rem
rem  Variables (all overridable, see README "Environment variables"):
rem    LLAMA_CPP_SRC  llama.cpp source tree (default %USERPROFILE%\.unsloth\llama.cpp)
rem    VSROOT         Visual Studio install root (auto-detected via vswhere)
rem    LMSTUDIO_DIR   LM Studio folder with vendored CUDA backends
rem                   (default %USERPROFILE%\.lmstudio)
rem ============================================================================
setlocal EnableDelayedExpansion

set "ROOT=%~dp0.."

rem --- llama.cpp source: environment override, then standard default ---
if not defined LLAMA_CPP_SRC set "LLAMA_CPP_SRC=%USERPROFILE%\.unsloth\llama.cpp"
set "SRCDIR=%LLAMA_CPP_SRC%"

rem --- LM Studio (source of the vendored cuBLAS 13 DLLs) ---
if not defined LMSTUDIO_DIR set "LMSTUDIO_DIR=%USERPROFILE%\.lmstudio"
set "CUBLAS_SRC=%LMSTUDIO_DIR%\extensions\backends\vendor\win-llama-cuda13-vendor-v1"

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
set "BUILDDIR=%ROOT%\build\llama-cpp-shared"
set "OUTDIR=%ROOT%\bin\cuda"

if not exist "%SRCDIR%\tools\tts\tts.cpp" (
    echo ERROR: llama.cpp source with TTS support not found at %SRCDIR%
    echo        Set LLAMA_CPP_SRC to a valid source tree, e.g.:
    echo        set LLAMA_CPP_SRC=D:\src\llama.cpp
    exit /b 1
)

if not defined PROCESSOR_ARCHITECTURE set "PROCESSOR_ARCHITECTURE=AMD64"
if not defined PROCESSOR_ARCHITEW6432 set "PROCESSOR_ARCHITEW6432=AMD64"

call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1

echo [1/4] Configuring shared + dynamic-backend CMake build...
"%CMAKE%" -S "%SRCDIR%" -B "%BUILDDIR%" -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=OFF -DBUILD_SHARED_LIBS=ON -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_TESTS=OFF -DGGML_RPC=OFF -DLLAMA_CONNECT=OFF || exit /b 1

echo [2/4] Building llama-tts (this can take 5-20 minutes)...
"%CMAKE%" --build "%BUILDDIR%" --target llama-tts -j 12 || exit /b 1

echo [3/4] Assembling %OUTDIR% ...
if exist "%OUTDIR%" rmdir /s /q "%OUTDIR%"
mkdir "%OUTDIR%"
for /r "%BUILDDIR%" %%f in (llama-tts.exe) do copy /Y "%%f" "%OUTDIR%\" >nul
for %%n in (ggml-base.dll ggml.dll llama.dll llama-common.dll mtmd.dll) do for /r "%BUILDDIR%" %%f in (%%n) do copy /Y "%%f" "%OUTDIR%\" >nul
copy /Y "%SRCDIR%\build\bin\Release\ggml-cuda.dll" "%OUTDIR%\" >nul || exit /b 1
copy /Y "%CUBLAS_SRC%\cublas64_13.dll" "%OUTDIR%\" >nul || exit /b 1
copy /Y "%CUBLAS_SRC%\cublasLt64_13.dll" "%OUTDIR%\" >nul || exit /b 1

echo [4/4] Result:
dir /b "%OUTDIR%"
echo BUILD_GPU_OK
endlocal
