@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Tri des mails Ghezzi - demarrage

echo ============================================================
echo   Tri des mails - Menuiserie Ghezzi
echo ============================================================
echo.

rem --- 1. Docker installe ? -------------------------------------------------
where docker >nul 2>nul
if errorlevel 1 (
  echo [ERREUR] Docker Desktop n'est pas installe.
  echo          Installez-le depuis https://www.docker.com/products/docker-desktop/
  echo          puis relancez start.bat.
  goto :fail
)

rem --- 2. Docker demarre ? --------------------------------------------------
docker info >nul 2>nul
if not errorlevel 1 goto :docker_ok
echo Docker Desktop n'est pas demarre : lancement en cours...
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
for /l %%i in (1,1,90) do (
  timeout /t 2 /nobreak >nul
  docker info >nul 2>nul && goto :docker_ok
)
echo [ERREUR] Docker Desktop ne repond pas. Ouvrez-le manuellement, attendez
echo          qu'il indique "Engine running", puis relancez start.bat.
goto :fail
:docker_ok
echo [OK] Docker est pret.

rem --- 3. Fichier .env --------------------------------------------------------
if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo [A FAIRE] Le fichier de configuration .env vient d'etre cree.
  echo           Remplissez-le dans le Bloc-notes qui s'ouvre, ENREGISTREZ,
  echo           fermez le Bloc-notes puis relancez start.bat.
  notepad ".env"
  goto :end
)

rem --- 4. Construction de l'application (quelques minutes la 1re fois) ----------
echo.
echo Construction de l'application...
docker compose build app
if errorlevel 1 (
  echo [ERREUR] La construction a echoue. Verifiez votre connexion Internet.
  goto :fail
)

rem --- 5. Verification de la configuration ------------------------------------
docker compose run --rm --no-deps -T app python scripts/check_config.py
if errorlevel 1 (
  echo Ouverture de .env pour correction...
  notepad ".env"
  goto :fail
)

rem --- 5b. Token ngrok : .env, sinon celui du ngrok deja connecte sur ce PC -----
call "scripts\ngrok_env.bat"
if "%NGROK_STATUS%"=="host" echo [OK] Token ngrok repris de la configuration ngrok de ce PC.
if "%NGROK_STATUS%"=="missing" (
  echo [ERREUR] COMPOSE_PROFILES=ngrok mais aucun token ngrok :
  echo          renseignez NGROK_AUTHTOKEN dans .env, ou connectez ngrok sur ce PC avec
  echo          "ngrok config add-authtoken VOTRE_TOKEN", puis relancez start.bat.
  goto :fail
)

rem --- 6. Chantiers de test si aucun dossier reel n'est configure ---------------
docker compose run --rm --no-deps -T app python scripts/make_mock_chantiers.py --if-empty --only-mock

rem --- 7. Demarrage -------------------------------------------------------------
echo.
echo Demarrage...
docker compose up -d
if errorlevel 1 (
  echo [ERREUR] Le demarrage a echoue. Lancez logs.bat pour voir le detail.
  goto :fail
)

set "BASE_URL="
for /f "usebackq tokens=1,* delims==" %%a in ("data\start_info.env") do (
  if "%%a"=="BASE_URL" set "BASE_URL=%%b"
)
if not defined BASE_URL set "BASE_URL=http://localhost:5000"

echo Attente du demarrage de l'application...
for /l %%i in (1,1,30) do (
  curl -fs "http://localhost:5000/healthz" >nul 2>nul && goto :ready
  timeout /t 2 /nobreak >nul
)
echo [ATTENTION] L'application tarde a repondre. Lancez logs.bat si la page ne s'ouvre pas.
:ready
timeout /t 3 /nobreak >nul

echo.
echo ============================================================
echo   Application demarree :  %BASE_URL%
echo   Arreter            :  stop.bat
echo   Voir les journaux  :  logs.bat
echo ============================================================
start "" "%BASE_URL%"
goto :end

:fail
echo.
pause
exit /b 1

:end
echo.
pause
exit /b 0
