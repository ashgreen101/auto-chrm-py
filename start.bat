@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ========================================
echo Auto Chrome Runtime Launcher
echo ========================================
echo.

set PYTHON_EXE=

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if !errorlevel! equ 0 (
    set PYTHON_EXE=python
    goto :found_python
)

py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if !errorlevel! equ 0 (
    set PYTHON_EXE=py -3
    goto :found_python
)

for %%p in (
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
) do (
    if exist "%%~p" (
        "%%~p" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
        if !errorlevel! equ 0 (
            set PYTHON_EXE="%%~p"
            goto :found_python
        )
    )
)

:found_python
if "!PYTHON_EXE!"=="" (
    echo [ERROR] Python 3.11+ not found.
    echo Please install Python and try again.
    pause
    exit /b 1
)

set VENV_DIR=venv

if exist "%VENV_DIR%\Scripts\python.exe" (
    "%VENV_DIR%\Scripts\python.exe" --version >nul 2>&1
    if !errorlevel! neq 0 (
        echo [WARN] Broken virtual environment detected. Recreating...
        rmdir /s /q "%VENV_DIR%"
    )
)

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [INFO] Creating virtual environment...
    !PYTHON_EXE! -m venv %VENV_DIR%
    if !errorlevel! neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

if exist "requirements.txt" (
    echo [INFO] Installing dependencies...
    "%VENV_DIR%\Scripts\python.exe" -m pip install --upgrade pip
    "%VENV_DIR%\Scripts\python.exe" -m pip install -r requirements.txt
    if !errorlevel! neq 0 (
        echo [ERROR] Dependency installation failed.
        pause
        exit /b 1
    )
)

echo [INFO] Starting application...
"%VENV_DIR%\Scripts\python.exe" main.py
if !errorlevel! neq 0 (
    echo.
    echo [ERROR] Application exited with an error.
    pause
    exit /b 1
)
exit /b 0
