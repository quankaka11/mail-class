@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Mise a jour de l'application...
if exist ".git" (
  where git >nul 2>nul && git pull
)
docker compose build --pull app
if errorlevel 1 (
  echo [ERREUR] La mise a jour a echoue.
  pause
  exit /b 1
)
call "scripts\ngrok_env.bat"
if "%NGROK_STATUS%"=="missing" (
  echo [ERREUR] Aucun token ngrok : voir NGROK_AUTHTOKEN dans .env.
  pause
  exit /b 1
)
docker compose up -d
echo Mise a jour terminee.
pause
