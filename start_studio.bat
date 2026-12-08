@echo off
setlocal
cd /d "%~dp0"
echo ===================================================
echo   Starting Figgy + Neuron DJ Unified Studio
echo ===================================================

if exist .venv\Scripts\python.exe (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

if not defined NEURON_DJ_PROVIDER (
    set "NEURON_DJ_PROVIDER=ollama"
)
if not defined LLM_MODEL (
    set "LLM_MODEL=huihui_ai/qwen3-abliterated"
)

echo Using Python: %PYTHON_EXE%
echo Using Provider: %NEURON_DJ_PROVIDER% (%LLM_MODEL%)
echo.

%PYTHON_EXE% scripts\start.py --open --load-model %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo Server exited with code %ERRORLEVEL%.
    pause
)
