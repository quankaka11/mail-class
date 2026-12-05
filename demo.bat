@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Creation de 15 mails de demonstration dans sample_inbox\ ...
echo (utilises seulement si MAIL_SOURCE=local dans .env)
docker compose run --rm --no-deps -T app python scripts/make_sample_emails.py
pause
