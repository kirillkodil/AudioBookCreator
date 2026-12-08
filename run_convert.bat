@echo off
setlocal EnableDelayedExpansion
rem ============================================================================
rem  AudioBookCreator - universal conversion script
rem
rem  Usage:
rem    run_convert.bat "C:\path\to\book.txt" [options] [--no-mp3]
rem
rem  Examples:
rem    run_convert.bat "%USERPROFILE%\Downloads\book.txt"            (WAV + MP3)
rem    run_convert.bat "%USERPROFILE%\Downloads\book.txt" --speed 0.8
rem    run_convert.bat "%USERPROFILE%\Downloads\book.txt" --no-mp3   (WAV only)
rem    run_convert.bat "%USERPROFILE%\Downloads\book.txt" --lang en -o output\book.wav
rem    run_convert.bat "%USERPROFILE%\Downloads\book.txt" --cpu
rem
rem  Defaults: NVIDIA GPU (--gpu), Russian, chunked with resume,
rem            output\<name>.wav  AND  output\<name>.mp3 (64k mono).
rem
rem  This script's own flags:
rem    --no-mp3   skip the MP3 encoding step (WAV only)
rem    --mp3      (kept for compatibility; MP3 is now on by default)
rem    --cpu      run on CPU instead of GPU
rem  Everything else is passed through to src\tts_converter.py:
rem    --lang ru|en|...  --speed 1.0  --speaker voice.wav  --limit 5000 (test)
rem    --chunk-size 3000  --pause-ms 350  --no-resume  -o out.wav
rem    --seed 1234 (default, reproducible)  --random-seed  --top-k 40  --top-p 0.95
rem  Voice reference: samples\my_voice.wav is used automatically if present.
rem
rem  NOTE on --speed: it is applied ONCE, while writing the WAV. The MP3 step
rem  never re-stretches, so you never get double-slowed audio.
rem ============================================================================
cd /d "%~dp0"
rem --- wall-clock start (for the final TOTAL RUN TIME line) ---
set "T0="
for /f %%i in ('python -c "import time;print(int(time.time()))" 2^>nul') do set "T0=%%i"

if "%~1"=="" (
    echo Usage: run_convert.bat "path\to\book.txt" [options] [--no-mp3] [--cpu]
    echo Example: run_convert.bat "%USERPROFILE%\Downloads\book.txt" --speed 0.8
    exit /b 1
)
if not exist "%~1" (
    echo ERROR: input file not found: %~1
    exit /b 1
)

rem --- split out this script's own flags, pass the rest to the converter ---
set "MP3ON=1"
set "CONVERTER_ARGS="
set "INFILE=%~1"
:parse_args
shift
if "%~1"=="" goto args_done
if /i "%~1"=="--no-mp3" ( set "MP3ON=0"
) else if /i "%~1"=="--mp3" ( set "MP3ON=1"
) else ( set "CONVERTER_ARGS=!CONVERTER_ARGS! %~1" )
goto parse_args
:args_done

rem --- default to GPU unless --cpu was given ---
echo !CONVERTER_ARGS! | findstr /i /c:"--cpu" >nul && set "HAS_CPU=1" || set "HAS_CPU=0"
set "GPU_FLAG="
if "!HAS_CPU!"=="0" set "GPU_FLAG=--gpu"

rem --- resolve the actual output WAV path ---
rem     (use the user's -o value if given, else output\<name>.wav)
set "OUTWAV="
set "PREV="
for %%A in (!CONVERTER_ARGS!) do (
    if /i "!PREV!"=="-o" set "OUTWAV=%%~A"
    set "PREV=%%A"
)
for %%F in ("!INFILE!") do set "BASENAME=%%~nF"
if not defined OUTWAV (
    set "OUTWAV=output\!BASENAME!.wav"
    set "CONVERTER_ARGS=!CONVERTER_ARGS! -o !OUTWAV!"
)
rem MP3 gets the same base name as the WAV
for %%F in ("!OUTWAV!") do set "OUTMP3=%%~dpnF.mp3"

if not exist output mkdir output

echo ============================================
echo  Input : !INFILE!
echo  WAV   : !OUTWAV!   (GPU: !GPU_FLAG!)
if "!MP3ON!"=="1" echo  MP3   : !OUTMP3!
echo ============================================

python -u src\tts_converter.py "!INFILE!" !GPU_FLAG! !CONVERTER_ARGS!
set "RC=!ERRORLEVEL!"
if not "!RC!"=="0" (
    echo.
    echo ERROR: conversion failed with exit code !RC!. See messages above.
    echo Re-run the same command to resume from the _parts folder.
    exit /b 1
)

rem --- MP3 encoding (on by default; --no-mp3 to skip) ---
if "!MP3ON!"=="1" (
    echo.
    echo Encoding MP3 ^(no extra speed applied - the WAV is already stretched^) ...
    python -u tools\wav_to_mp3.py "!OUTWAV!" -o "!OUTMP3!"
    if not "!ERRORLEVEL!"=="0" (
        echo.
        echo ERROR: MP3 encoding failed with exit code !ERRORLEVEL!.
        echo The WAV is fine: !OUTWAV!
        echo Re-run:  python tools\wav_to_mp3.py "!OUTWAV!" -o "!OUTMP3!"
        exit /b 1
    )
)

if defined T0 (
    set "ELAPSED="
    for /f "usebackq delims=" %%i in (`python -c "import time;s=int(time.time()-!T0!);print(f'{s//3600}h {s%%3600//60:02d}m {s%%60:02d}s')" 2^>nul`) do set "ELAPSED=%%i"
    if defined ELAPSED echo TOTAL RUN TIME: !ELAPSED!  ^(WAV synthesis + MP3 encode^)
)

echo.
echo DONE: !OUTWAV!
if "!MP3ON!"=="1" echo DONE: !OUTMP3!
endlocal
