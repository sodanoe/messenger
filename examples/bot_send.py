"""Send a message using a bot key scoped to messages:write."""
import argparse
from uuid import UUID, uuid4

from .http_api import ApiClient, secret, server_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chat_id",type=int)
    parser.add_argument("text")
    parser.add_argument("--client-id",type=UUID,help="Reuse the same UUID after an uncertain send")
    args = parser.parse_args()
    if args.chat_id <= 0 or not args.text.strip():
        parser.error("Provide a positive chat ID and nonempty message text")
    api = ApiClient(server_url(),secret("MESSENGER_BOT_TOKEN","Bot token: "))
    client_id = str(args.client_id or uuid4())
    # If delivery is uncertain, repeat this UUID rather than creating a duplicate.
    print("client_id:",client_id,flush=True)
    result = api.request(f"/bot/chats/{args.chat_id}/messages","POST",{"content":args.text,"client_id":client_id})
    print("message id:",result["id"])


if __name__ == "__main__":
    main()
