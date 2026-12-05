# Tri des mails — Menuiserie Ghezzi

🇫🇷 Français (cette page) · 🇻🇳 [Tiếng Việt](README.md) · 🇬🇧 [English](README.en.md)

Application web qui lit la boîte Gmail et range chaque pièce jointe dans le bon dossier chantier (OneDrive). Les documents comptables sont transmis à la comptabilité. Ce qui n'est pas identifié avec certitude est mis de côté pour vérification. Les règles suivent [docs/rule.md](docs/rule.md). Cette version n'utilise pas encore de LLM.

---

## A. Développeur : préparation (une seule fois)

### A1. Google OAuth

1. Sur <https://console.cloud.google.com/>, créez un projet (ex. `tri-ghezzi`).
2. Dans **APIs & Services → Library**, activez **Gmail API**.
3. Dans **OAuth consent screen** :
   - Type **External** (fonctionne avec Gmail personnel et Google Workspace).
   - Ajoutez les scopes `openid`, `userinfo.email`, `userinfo.profile` et `gmail.modify`.
   - Cliquez **Publish app**. En statut *Testing*, le jeton expire au bout de 7 jours et la boîte doit être reconnectée. Une application non vérifiée fonctionne quand même : un écran d'avertissement s'affiche et l'usage est limité à moins de 100 utilisateurs.
   - En Google Workspace, l'administrateur du domaine peut devoir autoriser l'application dans *Sécurité → Commandes des API*.
4. Dans **Credentials → OAuth client ID** :
   - Type **Web application**.
   - Redirect URI : `https://<NGROK_DOMAIN>/auth/callback`. Ajoutez aussi `http://localhost:5000/auth/callback` pour un usage sur le PC lui-même.
   - Récupérez l'identifiant et le secret. Mettez-les dans `.env`, ou placez le fichier JSON téléchargé dans `data/credentials.json`.

> Google refuse les adresses IP du réseau local (`http://192.168.x.x`). C'est pour cela que l'application passe par ngrok, qui fournit un domaine HTTPS fixe.

### A2. ngrok

Créez un compte sur <https://dashboard.ngrok.com>, puis :
1. Dans **Domains**, copiez le domaine **attribué automatiquement** au compte (ex. `xxxx-yyyy-zzzz.ngrok-free.dev`). L'offre gratuite ne permet pas de choisir le nom : un nom choisi provoque `ERR_NGROK_313`.
2. Utilisez ce domaine pour `NGROK_DOMAIN`, pour `APP_BASE_URL=https://…` et pour le redirect URI Google (`https://…/auth/callback`).
3. **Authtoken** : si ngrok est déjà connecté sur ce PC (`ngrok config add-authtoken …`), laissez `NGROK_AUTHTOKEN` vide. `start.bat` reprend ce token et le transmet au conteneur, qui ne peut pas lire lui-même la configuration ngrok du PC. Sinon, copiez l'**Authtoken** du tableau de bord ngrok.

---

## B. Utilisateur : installation et démarrage

1. Installez **Docker Desktop** : <https://www.docker.com/products/docker-desktop/>. Ouvrez-le une fois et attendez l'indication *Engine running*.
2. Double-cliquez sur **`start.bat`**.
   - La première fois, le fichier `.env` s'ouvre dans le Bloc-notes. Remplissez-le avec les valeurs fournies, **enregistrez**, fermez le Bloc-notes, puis relancez `start.bat`.
   - La première construction prend quelques minutes.
   - Le navigateur s'ouvre ensuite automatiquement.
3. Connectez-vous avec Google.
4. Un administrateur va dans **Boîtes mail → Connecter une boîte Gmail** et choisit le compte de l'accueil.
5. Cliquez **▶️ Lancer le tri maintenant**, ou laissez le tri automatique tourner toutes les `POLL_INTERVAL_MIN` minutes.

| Script | Rôle |
|---|---|
| `start.bat` | Vérifie Docker et `.env`, construit et démarre l'application |
| `stop.bat` | Arrête l'application |
| `update.bat` | Met à jour (`git pull` puis reconstruction) |
| `logs.bat` | Affiche les journaux techniques (à envoyer au développeur en cas de problème) |
| `demo.bat` | Crée 15 mails de démonstration (avec `MAIL_SOURCE=local`) |

La langue se change avec les boutons **FR | VI | EN**, en haut à droite.

**Vrai dossier OneDrive :** dans `.env`, indiquez le dossier en utilisant des `/` :

```
CHANTIERS_HOST_PATH=C:/Users/Stacy/OneDrive - Ghezzi/Chantiers
```

Relancez ensuite `start.bat`.

**Test sans Google :** mettez les valeurs suivantes dans `.env` :

```
MAIL_SOURCE=local
AUTH_DISABLED=true
COMPOSE_PROFILES=
APP_BASE_URL=http://localhost:5000
```

Lancez ensuite `start.bat`, puis `demo.bat`, puis cliquez sur *Lancer le tri*.

---

## C. Dépannage

| Symptôme | Solution |
|---|---|
| Docker non démarré | Ouvrez Docker Desktop, attendez *Engine running*, relancez `start.bat` |
| `Configuration invalide` | Corrigez la ligne indiquée dans `.env` |
| `redirect_uri_mismatch` | L'URI déclarée dans Google Cloud doit être exactement `APP_BASE_URL` + `/auth/callback` |
| `ERR_NGROK_105` / `ERR_NGROK_313` | Token ngrok invalide / nom de domaine non attribué : laissez `NGROK_AUTHTOKEN` vide (token du PC) et utilisez le domaine de la page **Domains** |
| Page ngrok « You are about to visit… » | Avertissement de l'offre gratuite : cliquez **Visit Site** |
| Retour à la page de connexion après login | Ouvrez toujours l'adresse `APP_BASE_URL`, sans mélanger localhost et le domaine ngrok |
| Boîte « Reconnexion requise » | Le jeton a expiré (voir *Publish app* en A1). Cliquez **Reconnecter** |
| Les mails compta ne partent pas | `FORWARD_ENABLED=false` par défaut (simulation). Passez à `true` une fois validé |
