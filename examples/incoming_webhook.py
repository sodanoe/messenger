"""Deliver text to the one conversation bound to an incoming webhook."""
import argparse

from .http_api import ApiClient, secret, server_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text")
    parser.add_argument("--event-id",help="Optional stable identifier for deduplication")
    args = parser.parse_args()
    if not args.text.strip() or args.event_id is not None and not args.event_id.strip():
        parser.error("Text and an explicitly supplied event ID must not be blank")
    api = ApiClient(server_url(),secret("MESSENGER_WEBHOOK_TOKEN","Incoming webhook token: "))
    body = {"text":args.text}
    if args.event_id is not None:
        body["event_id"] = args.event_id
    result = api.request("/hooks/incoming","POST",body)
    print("message id:",result["id"],"deduplicated:",result["deduplicated"])


if __name__ == "__main__":
    main()
