#!/usr/bin/env bash
# Démarrage macOS / Linux — équivalent de start.bat
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERREUR] Docker n'est pas installé : https://www.docker.com/products/docker-desktop/"
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "[ERREUR] Docker n'est pas démarré. Ouvrez Docker Desktop puis relancez ./start.sh"
  exit 1
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo "[A FAIRE] .env créé : remplissez-le puis relancez ./start.sh"
  "${EDITOR:-nano}" .env || true
  exit 0
fi

# Token ngrok : celui de .env, sinon celui du ngrok déjà connecté sur ce poste
# (le conteneur ne peut pas lire ~/.config/ngrok/ngrok.yml lui-même).
if grep -qiE '^COMPOSE_PROFILES=.*ngrok' .env; then
  env_tok=$(grep -E '^NGROK_AUTHTOKEN=' .env | cut -d= -f2- || true)
  if [ -z "$env_tok" ] || [ "${env_tok:0:1}" = "<" ]; then
    for f in "$HOME/Library/Application Support/ngrok/ngrok.yml" "$HOME/.config/ngrok/ngrok.yml" "$HOME/.ngrok2/ngrok.yml"; do
      if [ -f "$f" ]; then
        tok=$(grep -E '^\s*authtoken:' "$f" | head -n1 | sed -E 's/^\s*authtoken:\s*//; s/^"//; s/"$//')
        [ -n "$tok" ] && { export NGROK_AUTHTOKEN="$tok"; echo "[OK] Token ngrok repris de $f"; break; }
      fi
    done
    [ -n "${NGROK_AUTHTOKEN:-}" ] || { echo "[ERREUR] Aucun token ngrok (.env ou 'ngrok config add-authtoken')."; exit 1; }
  fi
fi

# Créés par l'utilisateur courant (sinon Docker les crée en root et le conteneur ne peut pas écrire).
mkdir -p data sample_inbox mock_onedrive

docker compose build app
docker compose run --rm --no-deps -T app python scripts/check_config.py
docker compose run --rm --no-deps -T app python scripts/make_mock_chantiers.py --if-empty --only-mock
docker compose up -d

BASE_URL=$(grep '^BASE_URL=' data/start_info.env 2>/dev/null | cut -d= -f2- || true)
BASE_URL=${BASE_URL:-http://localhost:5000}
for _ in $(seq 1 30); do
  curl -fs http://localhost:5000/healthz >/dev/null 2>&1 && break
  sleep 2
done
echo "Application démarrée : $BASE_URL   (arrêt : ./stop.sh)"
if command -v open >/dev/null 2>&1; then open "$BASE_URL"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$BASE_URL"; fi
