# Messenger

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/README.ru.md) ([local](README.ru.md))

**Your team just needs a browser. Your conversations and files stay on your server.**

Messenger is self-hosted web chat for teams and private groups. Give each project a channel, discuss the details in threads, and find files by name.

[**Get started**](docs/en/GETTING_STARTED.md) · [User guide](docs/en/USER_GUIDE.md) · [Security](docs/en/SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT](LICENSE)

[![Messenger: the forest crew discusses dam repairs, a cheese race, an acorn thread and a late-night office with the visual editor](docs/screenshots/forest-overview.webp)](docs/screenshots/forest-overview.webp)

*The dam repair plan goes in the group chat. Who’s bringing the nuts? That’s a thread.*

These are real Messenger 1.3.2 screens in Russian, with a fictional forest crew, conversations, and attachments. Click any screenshot for the full-size view or [open the full conversation with its thread](docs/screenshots/forest-thread.webp).

## First install on Linux

For a **fresh installation**, you’ll need Git, Docker Engine, Compose v2 with `up --wait`, Bash, curl, and OpenSSL. No host installation of Python, Node.js, or Nginx is required.

```bash
git clone --branch v1.3.2 https://github.com/sodanoe/messenger.git
cd messenger
bash install.sh
```

1. Set a password when prompted. On the same machine, open [127.0.0.1:8080](http://127.0.0.1:8080) and sign in as `admin`.
2. Go to **Profile → Admin panel → Invitations → Create invite**. Each code registers one account. Try it in a second browser profile.
3. To connect from another device, keep the service on loopback, set up an HTTPS reverse proxy, set `COOKIE_SECURE=true`, and restart the stack. [Step-by-step setup](docs/en/GETTING_STARTED.md) · [HTTPS and backups](docs/en/DEPLOYMENT.md)

> **Already running Messenger?** Read the [update and restore instructions](docs/en/DEPLOYMENT.md) first. Don’t run the new Compose files over PostgreSQL 16 / Redis 7. Make and verify a backup with the previous release, restore into a separate project, and keep the old volumes for rollback.

## A day at the forest office

### A channel for the news, a group for the crew

The fox’s cheese race is news for the whole forest. The dam repair plan is just for the crew. People can join public channels from the directory. Only members can see the history and files. For smaller conversations, use private channels, groups, or direct messages.

| [![Light theme: a fox posts an illustration and race rules in the Forest News channel](docs/screenshots/forest-fox-light.webp)](docs/screenshots/forest-fox-light.webp) | [![Dark theme: Bruno shares an image of the dam and the hedgehog mentions him after inspecting the bank](docs/screenshots/forest-dam-dark.webp)](docs/screenshots/forest-dam-dark.webp) |
| --- | --- |
| **Light theme.** The public `#forest-news` channel. | **Dark theme.** The private Dam Repairs group. |

The web app speaks English and Russian, fits phone screens, and can follow your system theme.

### Four replies about lunch. The repair plan stays in view

Reply in a thread. Each thread has its own attachments and draft. Type `@` and pick a teammate to bring them in. Their **Mentions** list takes them straight to the message. If all you need to say is “got it,” leave a reaction.

### From a rough note to tomorrow’s plan

Open **Aa** to make a list, add a link, or insert a code block. In the rich text editor, try typing `**Branch No. 7**`. The final asterisk turns the text bold: **Branch No. 7**. Press Backspace immediately to bring the asterisks back.

**Fresh installations start with Markdown** (`RICH_V1_WRITE_ENABLED=false`). Once an operator [verifies the deployment and enables rich text](docs/en/DEPLOYMENT.md#rich-v1-schema-48-migration-separate-from-activation), new messages start in the visual editor shown in the screenshots. Existing Markdown drafts and messages aren’t converted automatically.

[![Forest Office at 22:30: a dam design, a separate PDF attachment, tomorrow’s list, and a draft with bold and italic text](docs/screenshots/forest-office-2230.webp)](docs/screenshots/forest-office-2230.webp)

*10:30 p.m. The owl has sent the sixth final version. Branch No. 7 has requested leave.* [See how the sign-off went in the thread →](docs/screenshots/forest-office-thread.webp)

### Find the file, even if it’s called “final” again

Search for `FINAL_6`, or choose **Files only** and narrow the results by sender and date. Messenger searches message text and filenames in chats and threads you can access. Open a result to jump back into the conversation. Images also appear in the chat gallery.

### Your workspace, your colors

Choose light, dark or system appearance and one of eight independent accent colors. Customize your avatar, status and notification preferences. The same web client adapts to phone screens.

| [![Bruno’s profile and settings menu](docs/screenshots/forest-profile.webp)](docs/screenshots/forest-profile.webp) | [![Eight accent colors and quiet-hours settings](docs/screenshots/forest-appearance.webp)](docs/screenshots/forest-appearance.webp) |
| --- | --- |
| **Profile and navigation** | **Themes, accents and notifications** |

<p align="center">
  <a href="docs/screenshots/forest-mobile-chats.webp"><img src="docs/screenshots/forest-mobile-chats.webp" alt="Woodland chat list on a mobile screen" width="210"></a>
  <a href="docs/screenshots/forest-mobile-conversation.webp"><img src="docs/screenshots/forest-mobile-conversation.webp" alt="Bruno and Rusty’s direct conversation on a phone" width="210"></a>
</p>

[View chat actions](docs/screenshots/forest-chat-menu.webp) · [Choose an emoji reaction](docs/screenshots/forest-reactions.webp)

### Decide who gets in and what stays

Admins manage invitations, accounts, and sessions. Privileged actions are recorded in an administrative audit log. Deactivating an account preserves the team’s history. Check free space in **Storage and media**. Set quotas and retention [on the server](docs/en/DEVELOPMENT.md#4-configuration). Retention limits apply even to files still attached to messages.

Connect other tools with dedicated bots, scoped API tokens, incoming webhooks, and signed outgoing webhooks. Outgoing webhooks are off by default. [Python examples](examples/README.en.md)

## Before you invite the team

- **Account protection.** Optional TOTP (2FA) is implemented, but new enrollment is off by default. [Safe activation requirements](docs/en/TOTP_BACKEND.md).
- **Server trust.** Messenger encrypts message text on the server with AES-256-GCM. The server holds the key, so this is **not end-to-end encryption (E2EE)**. The app checks access to attachments but does not encrypt the files themselves. [Data protection, sessions, and account recovery](docs/en/SECURITY.md)
- **Notifications.** Browser notifications and sound work while the tab is open and connected. There’s no Web Push when the tab is closed. Messages and unread counts sync when you return.
- **Validation.** The extended team pilot and testing on physical Android and iOS devices are not yet complete. [Roadmap](docs/en/ROADMAP.md)

## Operations and development

The React client talks to FastAPI over HTTP and WebSocket. PostgreSQL stores history. Redis handles sessions, presence, and events between API workers.

| Task | Where to start |
| --- | --- |
| Deploy, update, or restore a server | [Deployment and migrations](docs/en/DEPLOYMENT.md) · [Operations and troubleshooting](docs/en/OPERATIONS.md) · `bash install.sh --help` |
| Run the project locally | [Development and configuration](docs/en/DEVELOPMENT.md) · [Rebranding](docs/en/DEVELOPMENT.md#preparing-a-rebrand) · [Testing](docs/en/TESTING.md) |
| Build a client | [HTTP API v1 and WebSocket](docs/en/API.md) · [Realtime recovery tests](docs/en/REALTIME_RECOVERY.md) |
| Explore the design | [Architecture](docs/en/ARCHITECTURE.md) · [Data model](docs/en/DATA_MODEL.md) · [Decisions (RU)](docs/DECISIONS.md) · [1.0 audit (RU)](docs/AUDIT_1.0.md) |

Integration and browser tests create and delete data. Run them **only on a separate disposable stack**, never on a live installation.

Project code: [MIT](LICENSE) © Sergey Nogin (sodanoe) and contributors. [Third-party notices](THIRD_PARTY_NOTICES.md)
