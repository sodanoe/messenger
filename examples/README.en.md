# External client examples for Messenger

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/examples/README.md) ([local](README.md))

Run from repository root with Python 3.12+; no third-party libraries needed. Use **your own** server. Default is local standalone installation at http://127.0.0.1:8080; set the HTTPS origin for a different server.

```bash
export MESSENGER_URL=https://messenger.example.com
```

## Bot

Create a bot in the admin panel, add it to the desired group/channel, and issue a token scoped to messages:write only. Specify a numeric ID of an accessible chat. The example prompts for the token without echoing it.

```bash
python -m examples.bot_send 123 "Сборка завершена"
```

If a network error leaves the result unknown, repeat with the same displayed --client-id UUID. A new UUID means a new message.

## Incoming webhook

Create an incoming webhook for a fixed chat and obtain the key shown once. Send a simple JSON message:

```bash
python -m examples.incoming_webhook "Сервис восстановлен"
```

If retries are possible, provide a stable event identifier:

```bash
python -m examples.incoming_webhook "Резервная копия готова" --event-id backup-2026-12-26
```

The external source must POST /api/v1/hooks/incoming with JSON {"text":"..."} and Authorization: Bearer <key>. For GitLab, Grafana, TeamCity and similar systems, configure that template when customizable JSON/headers are supported; otherwise an adapter is needed. Without event_id, every successful POST creates a new message. Credentials in URLs are unsupported.

## Human client

```bash
python -m examples.human_client username
python -m examples.human_client username --chat-id 123 --text "Привет из клиента"
```

Password is requested interactively, token stays in memory; the client attempts to log out its own session on exit. Do not use the primary administrator account for automation.

For automated runs, source MESSENGER_BOT_TOKEN, MESSENGER_WEBHOOK_TOKEN or MESSENGER_PASSWORD from an environment secret store; never put them in Git, URLs, logs or command-line arguments. Examples never forward Bearer tokens across redirects, automatically retry, or print secrets.

Full contracts: [API](../docs/en/API.md), [Security](../docs/en/SECURITY.md).
