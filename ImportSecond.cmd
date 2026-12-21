@echo off
cd /d "%~dp0"
python -X utf8 -c "import telethon, dotenv, nacl, qrcode, PIL.ImageTk, psycopg2, requests" 2>nul
if errorlevel 1 (
    python -m pip install -r requirements-transfer.txt
    if errorlevel 1 exit /b 1
)
python -X utf8 setup_transfer.py --second
if errorlevel 1 pause
