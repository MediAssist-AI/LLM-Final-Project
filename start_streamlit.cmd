@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
"%PY%" -c "from importlib.metadata import version; from packaging.version import Version; import flask, httpx, PIL, streamlit; assert Version('1.50') <= Version(version('streamlit')) < Version('2')" >nul 2>&1
if errorlevel 1 (
    "%PY%" -m pip install --disable-pip-version-check -r workspace\requirements.txt
    if errorlevel 1 goto fail
)
echo MediAssist: http://127.0.0.1:8501/
echo Select the example patient or create a new one. Close this window to stop the server.
"%PY%" -m streamlit run workspace\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check Python 3.11+, package installation or port 8501. If already running, open http://127.0.0.1:8501/
pause
exit /b 1
