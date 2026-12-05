# Mail sorting — Menuiserie Ghezzi

🇬🇧 English (this page) · 🇻🇳 [Tiếng Việt](README.md) · 🇫🇷 [Français](README.fr.md)

A web app that reads a Gmail mailbox and files each attachment into the right construction-site folder (OneDrive). Accounting documents are forwarded to accounting. Anything that cannot be matched with certainty is set aside for manual review. The rules follow [docs/rule.md](docs/rule.md). This version does not use an LLM yet.

---

## A. Developer: one-time setup

### A1. Google OAuth

1. At <https://console.cloud.google.com/>, create a project and enable **Gmail API**.
2. Under **OAuth consent screen**:
   - User type **External** (works for personal Gmail and Google Workspace).
   - Add the scopes `openid`, `userinfo.email`, `userinfo.profile` and `gmail.modify`.
   - Click **Publish app**. In *Testing* status, refresh tokens expire after 7 days. An unverified app still works: users see a warning screen and the app is limited to fewer than 100 users.
   - On Google Workspace, the domain admin may need to allow the app under *Security → API controls*.
3. Create an **OAuth client ID** of type **Web application**:
   - Redirect URIs: `https://<NGROK_DOMAIN>/auth/callback`, plus `http://localhost:5000/auth/callback` if needed.
   - Put the client ID and secret in `.env`, or drop the downloaded JSON file into `data/credentials.json`.

> Google rejects LAN IP redirect URIs such as `http://192.168.x.x`. That is why the app uses ngrok, which provides a fixed HTTPS domain.

### A2. ngrok

1. Create an account at <https://dashboard.ngrok.com>.
2. Under **Domains**, copy the domain **assigned** to the account (e.g. `xxxx-yyyy-zzzz.ngrok-free.dev`). The free plan cannot choose a name; a custom name fails with `ERR_NGROK_313`.
3. Use that domain for `NGROK_DOMAIN`, for `APP_BASE_URL=https://…` and for the Google redirect URI (`https://…/auth/callback`).
4. **Authtoken**: if ngrok is already logged in on this PC (`ngrok config add-authtoken …`), leave `NGROK_AUTHTOKEN` empty. `start.bat` reads that token and passes it to the container, which cannot read the PC's ngrok config itself. Otherwise paste the Authtoken from the dashboard.

---

## B. User: install and run

1. Install **Docker Desktop**, open it once and wait for *Engine running*.
2. Double-click **`start.bat`**.
   - On the first run, `.env` opens in Notepad. Fill it in, **save**, then run `start.bat` again.
   - The browser opens automatically when the app is ready.
3. Sign in with Google.
4. An admin goes to **Mailboxes → Connect a Gmail mailbox**.
5. Click **▶️ Run sorting now**, or let sorting run automatically every `POLL_INTERVAL_MIN` minutes.

| Script | Purpose |
|---|---|
| `start.bat` | Checks Docker and `.env`, builds and starts the app |
| `stop.bat` | Stops the app |
| `update.bat` | Updates the app (`git pull` and rebuild) |
| `logs.bat` | Shows technical logs |
| `demo.bat` | Creates 15 sample emails (with `MAIL_SOURCE=local`) |

Switch the interface language with the **FR | VI | EN** buttons.

**Real OneDrive folder:** set `CHANTIERS_HOST_PATH` in `.env`, using `/` as the separator. For example:

```
CHANTIERS_HOST_PATH=C:/Users/Stacy/OneDrive - Ghezzi/Chantiers
```

**Test without Google:** put these values in `.env`:

```
MAIL_SOURCE=local
AUTH_DISABLED=true
COMPOSE_PROFILES=
APP_BASE_URL=http://localhost:5000
```

Then run `start.bat`, then `demo.bat`.

---

## C. Troubleshooting

| Symptom | Fix |
|---|---|
| Docker not running | Open Docker Desktop, wait for *Engine running*, run `start.bat` again |
| `Configuration invalide` | Fix the line reported in `.env` |
| `redirect_uri_mismatch` | The URI in Google Cloud must be exactly `APP_BASE_URL` + `/auth/callback` |
| `ERR_NGROK_105` / `ERR_NGROK_313` | Invalid ngrok token / domain not assigned to the account: leave `NGROK_AUTHTOKEN` empty (PC token) and use the domain from the **Domains** page |
| ngrok "You are about to visit…" page | This is the free-plan warning: click **Visit Site** |
| Sent back to login after signing in | Always use `APP_BASE_URL`; don't mix localhost and the ngrok domain |
| Mailbox shows "Reconnection required" | The token expired (see *Publish app* in A1). Click **Reconnect** |
| Accounting emails not sent | `FORWARD_ENABLED=false` by default (dry run). Set it to `true` when ready |

Development, folder layout and rule summary: see the Vietnamese [README.md](README.md#d-phát-triển-chạy-không-cần-docker).
