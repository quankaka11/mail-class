# Tri des mails — Menuiserie Ghezzi

🇫🇷 Français (cette page) · 🇻🇳 [Tiếng Việt](README.md) · 🇬🇧 [English](README.en.md)

Application web qui aide chaque utilisateur à trier ses propres mails de chantier.

1. L'utilisateur se connecte avec **Microsoft (Outlook)** ou **Google (Gmail)** et relie sa propre boîte.
2. Pour chaque pièce jointe des mails non lus, le système propose un **chantier et un dossier**, selon les règles de [docs/rule.md](docs/rule.md).
3. Dans **À valider**, l'utilisateur prévisualise, corrige si besoin, puis valide.
4. Il télécharge un **ZIP** qui reproduit l'arborescence (`HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/…`) et l'extrait dans son dossier Chantiers.
5. Les documents comptables sont transférés **après validation**, depuis la boîte de l'utilisateur.

**Aucun document n'est stocké sur le PC qui fait tourner le système.** Seuls les résultats du tri et des jetons chiffrés y sont conservés ; les fichiers sont relus dans la boîte mail au moment de l'aperçu ou du téléchargement. Chacun ne voit que ses propres documents. Les administrateurs gèrent la configuration et ne voient que des totaux.

---

## A. Développeur : préparation (une seule fois, avec SES comptes)

### A1. Google (optionnel)

1. Créez un projet Google Cloud et activez **Gmail API**.
2. Configurez l'écran de consentement :
   - Type External.
   - Scopes `openid`, `userinfo.email`, `userinfo.profile` et `gmail.modify`.
   - Cliquez **Publish app**. En mode *Testing*, le jeton expire au bout de 7 jours.
3. Créez un client OAuth *Web application*, avec le redirect URI `https://<NGROK_DOMAIN>/auth/callback`.

### A2. Microsoft (Outlook / Microsoft 365)

1. Connectez-vous sur <https://entra.microsoft.com> avec **n'importe quel compte Microsoft du développeur**. Aucun droit d'administration chez Ghezzi n'est nécessaire.
2. Créez une nouvelle inscription d'application :
   - Type de comptes : **comptes de tout annuaire organisationnel et comptes Microsoft personnels**.
   - URI de redirection (Web) : `https://<NGROK_DOMAIN>/auth/microsoft/callback`.
3. Dans **Certificats et secrets**, créez un secret et copiez sa **Valeur** dans `MS_CLIENT_SECRET`. Notez la date d'expiration.
4. Copiez l'*ID d'application* dans `MS_CLIENT_ID` et gardez `MS_TENANT=common`.
5. Dans **Autorisations d'API**, ajoutez les autorisations Microsoft Graph déléguées `User.Read`, `Mail.ReadWrite`, `Mail.Send`, `offline_access`, `openid`, `profile` et `email`.

Si un utilisateur voit « Approbation de l'administrateur requise », c'est la politique de **son** entreprise. Son administrateur Microsoft 365 approuve une seule fois, pour toute l'entreprise, via `https://login.microsoftonline.com/<tenant>/adminconsent?client_id=<MS_CLIENT_ID>`.

### A3. ngrok

1. Dans **Domains**, copiez le domaine attribué par ngrok (l'offre gratuite ne permet pas de le choisir).
2. Utilisez-le pour `NGROK_DOMAIN`, pour `APP_BASE_URL` et pour les redirect URI.
3. Le token et le domaine doivent appartenir au **même compte** ngrok.

### A4. Liste des chantiers

Éditez `rules/chantiers.yaml` : un chantier par ligne, avec exactement le nom du dossier OneDrive. Les alias sont dans `rules/aliases.yaml`. Les deux fichiers sont relus à chaque tri, sans redémarrage.

---

## B. Exploitation

- **Première fois :** lancez `start.bat`.
- **Ensuite :** rien à faire, les conteneurs redémarrent avec Docker Desktop. Après un arrêt ou une modification de `.env`, lancez `docker compose up -d`.

Côté utilisateur :
1. Se connecter.
2. Aller dans **Boîtes mail → Connecter ma boîte**.
3. Lancer le tri, puis ouvrir **À valider** : aperçu 👁, correction, **Valider**.
4. Télécharger le ZIP avec **⬇ Télécharger les nouveaux**, puis l'extraire dans le dossier Chantiers.

---

## C. Dépannage

| Symptôme | Solution |
|---|---|
| `redirect_uri_mismatch` / `AADSTS50011` | L'URI doit être exactement `APP_BASE_URL` + `/auth/callback` (Google) ou `/auth/microsoft/callback` (Microsoft) |
| `AADSTS7000215` | Mauvais secret : copiez la *Valeur*, pas l'*ID* |
| « Approbation administrateur requise » | Consentement de l'administrateur de l'entreprise de l'utilisateur (voir A2) |
| `ERR_NGROK_105` / `313` / `320` | Token invalide, ou domaine non attribué à ce compte ngrok |
| `_NON_INCLUS.txt` dans le ZIP | Le mail d'origine a été supprimé de la boîte |
| Pas de mail envoyé à la compta | `FORWARD_ENABLED=false` (simulation) par défaut |
