@echo off
if exist "%~dp0..\build\llama-cpp-shared" rmdir /s /q "%~dp0..\build\llama-cpp-shared"
"%~dp0build_gpu_runtime.bat" > "%~dp0..\output\build_gpu.log" 2>&1
