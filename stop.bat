@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Arret de l'application...
docker compose --profile ngrok down
echo Termine.
pause
