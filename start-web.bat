@echo off
chcp 65001 >nul
echo Starting SOXL vs SOXS Web App on http://localhost:8765 ...
start "" http://localhost:8765
python "%~dp0web_app.py"
