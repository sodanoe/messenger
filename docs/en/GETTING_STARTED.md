# Getting started with Messenger

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/GETTING_STARTED.md) ([local](../GETTING_STARTED.md))

This guide takes the owner of a new standalone server from installation to the first message. Developers should follow the separate [local development guide](DEVELOPMENT.md). If you already have Messenger installed, do not create a new project over existing data — follow [upgrades and migrations](DEPLOYMENT.md).

## 1. Prepare your server

- Linux, Git, Bash, curl and openssl.
- Working Docker Engine and Docker Compose v2 with support for `up --wait`. Your user must have access to Docker.
- For a small server, 2 vCPUs, 2 GB RAM and free disk space for builds, the database, attachments and backups are a reasonable starting point. This is a recommendation, not a guaranteed minimum.
- Internet access for the first build; an [offline installation](DEPLOYMENT.md#offline-installation) is available for isolated networks.

You do not need to install Python, Node.js, PostgreSQL, Redis or Nginx separately on the host: the entire application runs in containers. Make sure port 8080 is free.

Check your tools (no secrets need to be displayed):

```bash
git --version
docker info
docker compose version
docker compose up --help
curl --version
openssl version
```

The Compose help should list `--wait`. If Docker is unavailable, configure it first using the [official Docker documentation](https://docs.docker.com/engine/install/).

## 2. Install

In a terminal on the server:

```bash
git clone --branch v1.3.4 https://github.com/sodanoe/messenger.git
cd messenger
bash install.sh
```

The command uses the documented release v1.3.4. To install a different version, select its [release](https://github.com/sodanoe/messenger/releases) and use the matching Git commit and instructions. The first build downloads dependencies and may take several minutes.

The installer creates a separate Compose project named `messenger-selfhost`, a private `.env.selfhost` file (mode 600), independent random keys, the database, Redis, API and web client. **You choose the administrator password** when the terminal displays «Пароль локального администратора:» (local administrator password). Typed password characters are not displayed. Choose a long, unique password (between 12 Unicode characters and 72 UTF-8 bytes) and save it in your password manager. There is no preset default password; the installer does not print it or store its plaintext in the env file.

Wait for `Messenger готов: http://127.0.0.1:8080` (Messenger is ready). Re-running the same version preserves the existing administrator's password and keys. For a new release, use the update procedure instead of the ordinary installer.

## 3. Sign in for the first time

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) in a browser on the installation machine. On the sign-in tab:

- Username: `admin`.
- Password: the one you entered in the terminal.

A fresh server has only the primary administrator. By default, ordinary HTTP is available only on loopback. For a remote server, you can use an SSH tunnel from a trusted computer for initial setup (replace the username and address with your own):

```bash
ssh -N -L 8080:127.0.0.1:8080 your-user@messenger.example.com
```

While the tunnel is open, visit the same local address in your browser. For other users, configure HTTPS as described in section 6; do not expose plain HTTP to the internet.

## 4. Invite your team and send the first message

Our fictional woodland team: Bruno, Sonya and Rusty (usernames `bruno`, `sonya`, `ryzhik`). Each has their own password and invitation code.

1. Click your avatar in the chat-list header → **Admin panel → Invitations**.
2. Select a validity period (24 hours, 7 or 30 days) and click **Create invite**. In the active invitation card, select **Copy code**. Create a separate code for each participant; each code registers one account.
3. Give Sonya, Bruno and Rusty the address of your instance and their codes through a trusted channel. Do not publish the codes. If testing by yourself, use a separate private window or browser profile so you retain your administrator session.
4. On the sign-in screen the participant selects **Registration**, enters a username, their own password and the invite code, then clicks **Register**. The workspace opens after successful registration.
5. In Bruno's account, click **+ → New conversation**, find `sonya` in the People tab, open her profile and click **Message**. Send: “Sonya, shall we meet by the old oak?” Check the reply in Sonya's separate session.
6. For team conversation, click **+ → Create channel**, choose the name “Woodland council”, address `woodland-council` (lowercase Latin letters, digits and hyphens), and its visibility, then create it. Participants can find and join public channels in the directory; private channels are available to invited members. Do not post confidential information in a public channel.

## 5. Basic settings

**Profile.** Click your avatar to change your photo and status; regular users can also change their username. Under **Settings**, choose a language, light/dark/system theme and color accent. Configure notification mode, Do Not Disturb if necessary, and browser notification permission. Notifications arrive only while the connected web client is open — server-side Web Push is not implemented.

[![Bruno adjusts the theme, accent and notifications](../screenshots/forest-appearance-en.webp)](../screenshots/forest-appearance-en.webp)

**Security.** Open **Security** in the profile to manage your password, active sessions and blocked users. Regular users should create personal password recovery codes and store them outside Messenger. Primary administrator recovery uses a local server utility (see [Operations](OPERATIONS.md)); protect the administrator password. New 2FA enrollment is disabled by default.

**Storage.** Under **Admin panel → Storage**, the primary administrator can check data usage and media settings. The default maximum upload is 20 MiB, total media limit is 2048 MiB, and attachment retention is 365 days. Confirm that these settings suit your team. Do not increase ceilings without accounting for available disk space and proxy limits.

**Formatting.** A fresh self-hosted installation uses ordinary Markdown formatting. The new visual rich-v1 editor is available when the operator explicitly enables `RICH_V1_WRITE_ENABLED`, which is off by default. See [Deployment](DEPLOYMENT.md) for controlled activation; do not blindly enable experimental features. Existing rich-v1 history remains readable if the flag is disabled.

## 6. Before allowing network access

For a team's use, set up your own domain, HTTPS and an external reverse proxy supporting WebSocket; leave the internal Messenger binding on loopback. Configure same-origin proxy routing and trusted proxy handling, then set `COOKIE_SECURE=true` in the existing `.env.selfhost` and apply the configuration:

```bash
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml up -d --wait --no-build --pull never
```

This applies settings for the **same version**, not an upgrade. HTTPS, proxy limits and the security checklist are described in [Deployment](DEPLOYMENT.md). Do not expose PostgreSQL, Redis or the internal API. Do not use `MESSENGER_BIND=0.0.0.0` as a substitute for HTTPS.

Messages are encrypted on the server (AES-256-GCM), but this is not E2EE: the server holds the key. Never publish `.env.selfhost`, lose `CRYPTO_KEY` or generate a new key for existing history. Restrict access to the server and backups.

## 7. Maintenance

Run the following commands from the Messenger directory. Check status:

```bash
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml ps
bash deploy/check-ready.sh http://127.0.0.1:8080
```

If something goes wrong, inspect logs without sharing sensitive data:

```bash
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml logs --tail=100 app
```

This HTTP check assumes the default port and route; use the actual address for a different port or TLS proxy. The installer stores data in named volumes. Do not delete these with `down -v`.

Make your first backup. Use an **absolute path outside the repository** that does not yet exist, with a writable parent directory. For example, for a regular user:

```bash
bash install.sh backup "$HOME/messenger-backup-01"
```

Backup temporarily stops the API and SPA and includes the database, media, persistent Redis state and secrets. Keep an encrypted copy off the server and test recovery in a **new empty project**. Never restore over a running server. To upgrade, first choose and verify the desired release and check out its Git commit, then run from that checkout:

```bash
bash install.sh update "$HOME/messenger-before-update-01"
```

Use a new path for each update. The script builds a candidate, preserves old images, stops writes, backs up the data, runs migrations and checks readiness. If a failure occurs after migrations have started, do not run the old image on the modified database. See [Deployment](DEPLOYMENT.md) and [Operations](OPERATIONS.md).

## Where next

- [User guide](USER_GUIDE.md) — channels, threads, reactions, search, formatting and profile.

- [Deployment](DEPLOYMENT.md) — HTTPS, custom installations, updates, offline mode, backup and restore.
- [Operations](OPERATIONS.md) — maintenance, diagnostics and data storage.
- [Development](DEVELOPMENT.md) — local development and environment variable reference.
- [Security](SECURITY.md) — security model and limitations.
- [API](API.md) — API and integrations; interactive documentation on your server at `/api/v1/docs`.
