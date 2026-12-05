@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Journaux de l'application (fermez la fenetre pour quitter)...
docker compose logs -f --tail 200
