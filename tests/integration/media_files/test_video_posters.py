"""Private, deduplicated and uploader-created derivatives never change the video."""
import io
from pathlib import Path

from PIL import Image

from tests.support.api import auth

VIDEO = (Path(__file__).resolve().parents[2] / "fixtures" / "inline-video.mp4").read_bytes()


def jpeg(color="teal", size=(128, 72)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG")
    return out.getvalue()


def upload(client, headers, name="video.mp4"):
    return client.post("/media/files", headers=headers, files={"file": (name, VIDEO, "video/mp4")}).raise_for_status().json()


def poster(media):
    return media["url"].replace("/media/", "/media/poster/", 1)


def put(client, path, headers, data):
    return client.post(path, headers=headers, files={"file": ("untrusted.jpg", data, "image/jpeg")})


def test_poster_acl_bounds_dedup_and_lifetime(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = map(auth, (owner, peer, outsider))
    chat = client.post("/chats/group", headers=a, json={"name":"Private video poster","member_ids":[peer["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{chat}"
    try:
        first = upload(client, a)
        alias = upload(client, a, "alias.mp4")
        foreign = upload(client, c)
        first_url, alias_url, foreign_url = map(poster, (first, alias, foreign))
        assert client.get(first_url, headers=a).status_code == 404
        assert client.get(first_url).status_code == 401
        assert put(client, first_url, c, jpeg()).status_code == 404
        assert put(client, first_url, a, jpeg(size=(321, 1))).status_code == 415
        assert put(client, first_url, a, b"<svg/>").status_code == 415
        assert put(client, first_url, a, b"x"*65537).status_code == 413
        assert put(client, first_url, a, jpeg()).status_code == 204
        stored = client.get(first_url, headers=a).raise_for_status()
        assert stored.headers["content-type"] == "image/jpeg"
        assert "no-store" in stored.headers["cache-control"]
        assert stored.headers["x-content-type-options"] == "nosniff"
        assert len(stored.content) <= 65536
        assert client.get(alias_url, headers=a).raise_for_status().content == stored.content
        assert client.get(foreign_url, headers=c).status_code == 404
        assert client.get(alias_url, headers=b).status_code == 404
        assert put(client, alias_url, a, jpeg("red")).status_code == 204
        assert client.get(first_url, headers=a).raise_for_status().content == stored.content
        msg = client.post(path+"/messages", headers=a, json={"media_id":first["id"]}).raise_for_status().json()
        assert client.get(first_url, headers=b).raise_for_status().content == stored.content
        assert client.get(first_url, headers=c).status_code == 404
        assert put(client, first_url, b, jpeg("red")).status_code == 404
        assert client.get(first["url"],headers=b).raise_for_status().content == VIDEO
        assert client.get(alias_url,headers=b).status_code == 404
        second = client.post(path+"/messages", headers=a, json={"media_id":alias["id"]}).raise_for_status().json()
        client.delete(path+f"/messages/{msg['id']}",headers=a).raise_for_status()
        assert client.get(first_url,headers=b).status_code == 404
        assert client.get(alias_url,headers=b).raise_for_status().content == stored.content
        client.delete(path+f"/messages/{second['id']}",headers=a).raise_for_status()
        assert client.get(alias_url,headers=b).status_code == 404
        fresh=upload(client,a,"new.mp4")
        # No stale poster is left when the last logical reference is gone.
        assert client.get(poster(fresh),headers=a).status_code == 404
    finally:
        client.delete(path,headers=a).raise_for_status()
