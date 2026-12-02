@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   AI Answer Auditor - Setup ^& Launcher
echo ==================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create virtual environment. Ensure Python 3.10+ is installed.
        pause
        exit /b 1
    )
    echo [2/3] Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Failed to install dependencies.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Virtual environment found.
)

if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo Created .env from .env.example. Add your GEMINI_API_KEY in .env or in the UI.
    )
)

echo [3/3] Starting Local Verifier API (port 8765) and Streamlit Dashboard (port 8501)...
start "AI Answer Auditor - API" cmd /k "cd /d ""%~dp0"" && "".venv\Scripts\python.exe"" -m uvicorn api:app --host 127.0.0.1 --port 8765"
start "AI Answer Auditor - Dashboard" cmd /k "cd /d ""%~dp0"" && "".venv\Scripts\streamlit.exe"" run app.py --server.port 8501"

timeout /t 3 /nobreak >nul
start "" "http://localhost:8501"
echo Done! Load the "extension" folder in chrome://extensions to check chatbots directly.
