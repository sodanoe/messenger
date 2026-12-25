"""Conversation file index is bounded, search-safe, and membership scoped."""
from tests.support.api import auth
from tests.support.media import make_jpeg_bytes


def test_files_include_threads_and_exclude_images_and_deleted_messages(client, make_user):
    alice,bob,outsider = make_user(),make_user(),make_user()
    a,b,x = map(auth,(alice,bob,outsider))
    cid=client.post("/chats/group",headers=a,json={"name":"Shared files","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    path=f"/chats/{cid}"

    def upload(name,data,mime):
        return client.post("/media/upload" if mime.startswith("image/") else "/media/files",headers=a,files={"file":(name,data,mime)}).raise_for_status().json()["id"]

    def send(media, **fields):
        return client.post(path+"/messages",headers=a,json={"content":"", "media_id":media, **fields}).raise_for_status().json()["id"]

    def files(headers,**params):
        return client.get(path+"/files",headers=headers,params=params).raise_for_status().json()

    try:
        alpha=upload("Alpha Report.txt",b"report content","text/plain")
        beta=upload("Budget.csv",b"one,two\n1,2","text/csv")
        image=upload("picture.jpg",make_jpeg_bytes(),"image/jpeg")
        root=send(alpha)
        reply=send(beta,thread_root_id=root)
        photo=send(image)
        reused=send(alpha)
        assert client.get(path+"/files",headers=x).status_code==403
        assert client.get(path+"/files",headers=b,params={"limit":101}).status_code==422
        page=files(b,limit=1)
        assert page["files"][0]["message_id"]==reused
        assert page["next_cursor"]==reused
        rest=files(b,cursor=page["next_cursor"])["files"]
        assert [item["message_id"] for item in rest]==[reply,root]
        assert rest[0]["thread_root_id"]==root
        assert rest[0]["attachment"]["name"]=="Budget.csv"
        assert rest[0]["attachment"]["url"].endswith(".bin")
        assert rest[0]["sender_username"]==alice["username"]
        assert len(files(b,q="aLpHa")["files"])==2
        assert files(b,q="%")["files"]==[]
        assert [item["id"] for item in client.get(path+"/media",headers=b).raise_for_status().json()["media"]]==[photo]
        client.delete(path+f"/messages/{reused}",headers=a).raise_for_status()
        assert [item["message_id"] for item in files(b,q="report")["files"]]==[root]
        client.patch(path+"/archive",headers=a,json={"archived":True}).raise_for_status()
        assert len(files(b)["files"])==2
        client.patch(path+"/archive",headers=a,json={"archived":False}).raise_for_status()
        client.delete(path+f"/members/{bob['id']}",headers=a).raise_for_status()
        assert client.get(path+"/files",headers=b).status_code==403
    finally:
        client.patch(path+"/archive",headers=a,json={"archived":False})
        client.delete(path,headers=a).raise_for_status()
