@echo off
rem Appele par start.bat / update.bat (via "call") : prepare NGROK_AUTHTOKEN pour docker compose.
rem - Si .env contient un vrai token, il est utilise tel quel.
rem - Sinon (vide ou exemple "<...>"), on reprend le token du ngrok deja connecte sur ce PC
rem   (fichier cree par "ngrok config add-authtoken"). Le conteneur ne peut pas lire ce fichier
rem   lui-meme : on le lui transmet par variable d'environnement (prioritaire sur .env).
rem Positionne NGROK_STATUS : env | host | missing | off

set "NGROK_STATUS=off"
set "ENV_PROFILES="
set "ENV_TOKEN="
for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
  if /i "%%a"=="COMPOSE_PROFILES" set "ENV_PROFILES=%%b"
  if /i "%%a"=="NGROK_AUTHTOKEN" set "ENV_TOKEN=%%b"
)
echo.%ENV_PROFILES% | findstr /i "ngrok" >nul || goto :eof

if defined ENV_TOKEN if not "%ENV_TOKEN:~0,1%"=="<" (
  set "NGROK_STATUS=env"
  goto :eof
)

set "NGROK_AUTHTOKEN="
for %%f in ("%LOCALAPPDATA%\ngrok\ngrok.yml" "%USERPROFILE%\.ngrok2\ngrok.yml" "%USERPROFILE%\.config\ngrok\ngrok.yml") do (
  if exist %%f (
    for /f "usebackq tokens=1,* delims=:" %%a in (%%f) do (
      for /f "tokens=*" %%k in ("%%a") do if /i "%%k"=="authtoken" (
        for /f "tokens=*" %%v in ("%%b") do set "NGROK_AUTHTOKEN=%%~v"
      )
    )
  )
)
if defined NGROK_AUTHTOKEN (
  set "NGROK_STATUS=host"
) else (
  set "NGROK_STATUS=missing"
)
