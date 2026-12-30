# Messenger

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/README.ru.md) ([local](README.ru.md))

**Your team just needs a browser. Your conversations and files stay on your server.**

Messenger is self-hosted web chat for teams and private groups. Give each project a channel, discuss the details in threads, and find files by name.

[**Get started**](docs/en/GETTING_STARTED.md) · [User guide](docs/en/USER_GUIDE.md) · [Security](docs/en/SECURITY.md) · [Changelog](CHANGELOG.md) · [Under the hood](#under-the-hood) · [MIT](LICENSE)

| Dark theme · Dam Repairs | Light theme · Forest News |
| --- | --- |
| [![Bruno shares the dam repair plan](docs/screenshots/forest-dam-dark-en.webp)](docs/screenshots/forest-dam-dark-en.webp) | [![Rusty announces the cheese race](docs/screenshots/forest-fox-light-en.webp)](docs/screenshots/forest-fox-light-en.webp) |
| **Search across conversations** | **Rich text editor · 22:30** |
| [![Find cheese-related messages across the forest](docs/screenshots/forest-search-en.webp)](docs/screenshots/forest-search-en.webp) | [![Night office with a dam design and formatted draft](docs/screenshots/forest-office-2230-en.webp)](docs/screenshots/forest-office-2230-en.webp) |

*The dam repair plan goes in the group chat. Who’s bringing the nuts? That’s a thread.*

These are real Messenger 1.3.2 screens with a fictional forest crew, conversations, and attachments. The interface is unchanged in the documentation release 1.3.3. Click any screenshot for the full-size view.

## First install on Linux

For a **fresh installation**, you’ll need Git, Docker Engine, Compose v2 with `up --wait`, Bash, curl, and OpenSSL. No host installation of Python, Node.js, or Nginx is required.

```bash
git clone --branch v1.3.4 https://github.com/sodanoe/messenger.git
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

The web app speaks English and Russian, fits phone screens, and can follow your system theme.

### Four replies about lunch. The repair plan stays in view

Reply in a thread. Each thread has its own attachments and draft. Type `@` and pick a teammate to bring them in. Their **Mentions** list takes them straight to the message. If all you need to say is “got it,” leave a reaction. [See the forest’s nut-planning thread](docs/screenshots/forest-thread-en.webp).

### From a rough note to tomorrow’s plan

Open **Aa** to make a list, add a link, or insert a code block. In the rich text editor, try typing `**Branch No. 7**`. The final asterisk turns the text bold: **Branch No. 7**. Press Backspace immediately to bring the asterisks back.

**Fresh installations start with Markdown** (`RICH_V1_WRITE_ENABLED=false`). Once an operator [verifies the deployment and enables rich text](docs/en/DEPLOYMENT.md#rich-v1-schema-48-migration-separate-from-activation), new messages start in the visual editor shown in the screenshots. Existing Markdown drafts and messages aren’t converted automatically.

*10:30 p.m. The owl has sent the sixth final version. Branch No. 7 has requested leave.* [See how the sign-off went in the thread →](docs/screenshots/forest-office-thread-en.webp)

### Find the file, even if it’s called “final” again

Search for `FINAL_6`, or choose **Files only** and narrow the results by sender and date. Messenger searches message text and filenames in chats and threads you can access. Open a result to jump back into the conversation. Images also appear in the chat gallery.

### Your workspace, your colors

Choose light, dark or system appearance and one of eight independent accent colors. Customize your avatar, status and notification preferences. The same web client adapts to phone screens.

<details>
<summary>More screenshots</summary>

| Profile and navigation | Themes and accent colors |
| --- | --- |
| [![Bruno's fictional profile](docs/screenshots/forest-profile-en.webp)](docs/screenshots/forest-profile-en.webp) | [![Appearance and notification settings](docs/screenshots/forest-appearance-en.webp)](docs/screenshots/forest-appearance-en.webp) |
| **Chat actions** | **Emoji reactions** |
| [![Conversation menu](docs/screenshots/forest-chat-menu-en.webp)](docs/screenshots/forest-chat-menu-en.webp) | [![Reaction picker](docs/screenshots/forest-reactions-en.webp)](docs/screenshots/forest-reactions-en.webp) |

</details>

| Mobile chat list | Mobile conversation |
| --- | --- |
| <a href="docs/screenshots/forest-mobile-chats-en.webp"><img src="docs/screenshots/forest-mobile-chats-en.webp" alt="Woodland chat list on a phone" width="210"></a> | <a href="docs/screenshots/forest-mobile-conversation-en.webp"><img src="docs/screenshots/forest-mobile-conversation-en.webp" alt="Bruno and Rusty talk on a phone" width="210"></a> |

### Decide who gets in and what stays

Admins manage invitations, accounts, and sessions. Privileged actions are recorded in an administrative audit log. Deactivating an account preserves the team’s history. Check free space in **Storage and media**. Set quotas and retention [on the server](docs/en/DEVELOPMENT.md#4-configuration). Retention limits apply even to files still attached to messages.

Connect other tools with dedicated bots, scoped API tokens, incoming webhooks, and signed outgoing webhooks. Outgoing webhooks are off by default. [Python examples](examples/README.en.md)

## Before you invite the team

- **Account protection.** Optional TOTP (2FA) is implemented, but new enrollment is off by default. [Safe activation requirements](docs/en/TOTP_BACKEND.md).
- **Server trust.** Messenger encrypts message text on the server with AES-256-GCM. The server holds the key, so this is **not end-to-end encryption (E2EE)**. The app checks access to attachments but does not encrypt the files themselves. [Data protection, sessions, and account recovery](docs/en/SECURITY.md)
- **Notifications.** Browser notifications and sound work while the tab is open and connected. There’s no Web Push when the tab is closed. Messages and unread counts sync when you return.
- **Validation.** The extended team pilot and testing on physical Android and iOS devices are not yet complete. [Roadmap](docs/en/ROADMAP.md)

## Under the hood

[![QA](https://github.com/sodanoe/messenger/actions/workflows/qa.yml/badge.svg?branch=master)](https://github.com/sodanoe/messenger/actions/workflows/qa.yml)

| Layer | Locked versions |
| --- | --- |
| Web client | React 19.3.1, Vite 8.4.6, Zustand 5.1.1, ProseMirror (view 1.45.0) |
| API | Python 3.15.3, FastAPI 0.168.5, SQLAlchemy 2.1.10, Alembic 1.20.1 |
| Data | PostgreSQL 19.0, Redis 8.12.2 |
| Delivery | HTTP and WebSocket, Docker Compose, Nginx |

PostgreSQL is the source of truth for history; Redis handles sessions, presence and events across API workers. The server and web build use pinned dependency locks and container base images.

**Verification:** GitHub Actions QA runs on pushes and pull requests with disposable PostgreSQL, Redis and two API workers. The completed full local 1.3.2 product gate passed 560 Python tests (plus 112 subtests), 239 Node tests and 74 browser scenarios, alongside the separate browser matrix, backup/restore, extended and fault checks. These are historical verified results for 1.3.2, not a claim that every CI run repeats the full suite. See the [test profiles](docs/en/TESTING.md). The 1.3.3 release changes documentation and version metadata, not runtime behavior.

## Operations and development

| Task | Where to start |
| --- | --- |
| Deploy, update, or restore a server | [Deployment and migrations](docs/en/DEPLOYMENT.md) · [Operations and troubleshooting](docs/en/OPERATIONS.md) · `bash install.sh --help` |
| Run the project locally | [Development and configuration](docs/en/DEVELOPMENT.md) · [Rebranding](docs/en/DEVELOPMENT.md#preparing-a-rebrand) · [Testing](docs/en/TESTING.md) |
| Build a client | [HTTP API v1 and WebSocket](docs/en/API.md) · [Realtime recovery tests](docs/en/REALTIME_RECOVERY.md) |
| Explore the design | [Architecture](docs/en/ARCHITECTURE.md) · [Data model](docs/en/DATA_MODEL.md) · [Decisions (RU)](docs/DECISIONS.md) · [1.0 audit (RU)](docs/AUDIT_1.0.md) |

Integration and browser tests create and delete data. Run them **only on a separate disposable stack**, never on a live installation.

Project code: [MIT](LICENSE) © Sergey Nogin (sodanoe) and contributors. [Third-party notices](THIRD_PARTY_NOTICES.md)
