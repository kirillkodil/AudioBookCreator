@echo off
rem Quick test: first 1000 chars of the test book -> output\mikrobiolog-4_test.wav
cd /d "%~dp0.."
py -3 src\tts_converter.py "%USERPROFILE%\Downloads\mikrobiolog-4.txt" --limit 1000 -o output\mikrobiolog-4_test.wav > output\test_convert.log 2>&1
