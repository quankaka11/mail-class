# Mail sorting — Menuiserie Ghezzi

🇬🇧 English (this page) · 🇻🇳 [Tiếng Việt](README.md) · 🇫🇷 [Français](README.fr.md)

A web app that helps each user sort their own construction-site emails.

1. Users sign in with **Microsoft (Outlook)** or **Google (Gmail)** and connect their own mailbox.
2. For each attachment in unread emails, the system proposes a **site and folder**, using the rules in [docs/rule.md](docs/rule.md).
3. On the **To validate** screen, users preview each document, correct it if needed, and validate.
4. They download a **ZIP** that mirrors the site folder tree and extract it into their Sites folder.
5. Accounting documents are forwarded **after validation**, from the user's own mailbox.

**No document is stored on the machine running the system.** It keeps only the sorting results and encrypted tokens; files are re-read from the mailbox when previewed or downloaded. Each user sees only their own documents. Admins manage the configuration and see totals only.

---

## A. Developer: one-time setup (with YOUR accounts)

- **Google** (optional):
  1. Create a Google Cloud project and enable Gmail API.
  2. Set up the consent screen as External, with the scopes `openid`, `userinfo.email`, `userinfo.profile` and `gmail.modify`, then publish the app.
  3. Create a Web OAuth client with the redirect URI `https://<NGROK_DOMAIN>/auth/callback`.
- **Microsoft**:
  1. Sign in to <https://entra.microsoft.com> with **any Microsoft account of the developer**. You need no admin rights in the customer's company.
  2. Register an app for *any organizational directory and personal Microsoft accounts*, with the Web redirect URI `https://<NGROK_DOMAIN>/auth/microsoft/callback`.
  3. Create a client secret and copy its **Value** into `MS_CLIENT_SECRET`.
  4. Copy the Application ID into `MS_CLIENT_ID`. Keep `MS_TENANT=common`.
  5. Add the delegated Microsoft Graph permissions `User.Read`, `Mail.ReadWrite`, `Mail.Send`, `offline_access`, `openid`, `profile` and `email`.

  If a user sees "Need admin approval", that is **their company's** policy. Their Microsoft 365 admin approves once for the whole company.
- **ngrok**: use the domain ngrok assigned to your account (the free plan cannot choose one). The token and the domain must belong to the same account.
- **Sites list**: `rules/chantiers.yaml` (one per line, exact OneDrive folder name). Aliases are in `rules/aliases.yaml`. Both are re-read on every run.

## B. Operations

- **First time:** run `start.bat`.
- **Afterwards:** nothing to do; the containers restart with Docker Desktop. After a stop or an `.env` change, run `docker compose up -d`.

Users:
1. Sign in.
2. Go to **Mailboxes → Connect my mailbox**.
3. Run sorting, then open **To validate**: preview, correct, **Validate**.
4. **Download new ones** (ZIP) and extract it into the Sites folder.

## C. Troubleshooting

| Symptom | Fix |
|---|---|
| `redirect_uri_mismatch` / `AADSTS50011` | The URI must be exactly `APP_BASE_URL` + `/auth/callback` or `/auth/microsoft/callback` |
| `AADSTS7000215` | Wrong secret: copy the *Value*, not the *ID* |
| "Need admin approval" | The user's company admin must consent once |
| `ERR_NGROK_105` / `313` / `320` | Invalid token, or domain not assigned to that ngrok account |
| `_NON_INCLUS.txt` in the ZIP | The original email was deleted from the mailbox |
