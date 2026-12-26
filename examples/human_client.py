"""Example interactive user login, list conversations and optional message."""
import argparse
from uuid import UUID, uuid4

from .http_api import ApiClient, secret, server_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--chat-id",type=int)
    parser.add_argument("--text")
    parser.add_argument("--client-id",type=UUID,help="Reuse the same UUID after an uncertain send")
    args = parser.parse_args()
    if (args.chat_id is None) != (args.text is None):
        parser.error("--chat-id and --text must be supplied together")
    if args.chat_id is not None and (args.chat_id <= 0 or not args.text.strip()):
        parser.error("Provide a positive chat ID and nonempty message text")
    api = ApiClient(server_url())
    result = api.request("/auth/login","POST",{"username":args.username,"password":secret("MESSENGER_PASSWORD","Password: ")})
    api.token = result["access_token"]
    try:
        if args.chat_id is None:
            for chat in api.request("/chats/")["chats"]:
                print(chat["id"],chat.get("name") or chat.get("other_username") or chat["type"])
        else:
            client_id = str(args.client_id or uuid4())
            print("client_id:",client_id,flush=True)
            data = api.request(f"/chats/{args.chat_id}/messages","POST",{"content":args.text,"client_id":client_id})
            print("message id:",data["id"])
    finally:
        try:
            api.request("/auth/logout","POST")
        except Exception:
            print("Could not confirm logout; revoke the example session in active sessions if needed.")


if __name__ == "__main__":
    main()
