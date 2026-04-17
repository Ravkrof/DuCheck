@echo off
REM Windows launcher for the DuCheck backend (targets Python 3.14.3).
REM Uses the `py` launcher to pin Python 3.14; falls back to `python`.
cd /d "%~dp0backend"
if not exist .venv (
    where py >nul 2>&1 && (py -3.14 -m venv .venv) || (python -m venv .venv)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
