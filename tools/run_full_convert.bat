@echo off
rem Full test book conversion (GPU) -> output\mikrobiolog-4.wav
cd /d "%~dp0.."
py -3 src\tts_converter.py "%USERPROFILE%\Downloads\mikrobiolog-4.txt" --gpu -o output\mikrobiolog-4.wav > output\full_convert.log 2>&1
