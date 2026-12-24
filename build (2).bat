@echo off
cd /d "%~dp0"
py -m pip install pywebview qrcode[pil] pyinstaller
py -m PyInstaller --onefile --windowed --add-data "ui.html;." --name QRShare qrshare.py
pause
