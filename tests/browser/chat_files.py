"""Private file tab lists filenames without fetching binary until requested."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, chat_action, cleanup_users, photo, sign_in


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Shared files QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"

    def upload(name,data,mime="text/plain"):
        return call("/media/upload" if mime.startswith("image/") else "/media/files",a,files={"file":(name,data,mime)})["id"]

    root=call(path+"/messages",a,json={"content":"File thread root"})["id"]
    call(path+"/messages",a,json={"content":"","media_id":upload("Report.txt",b"report bytes")})
    reply=call(path+"/messages",a,json={"content":"","media_id":upload("Budget.csv",b"1,2"),"thread_root_id":root})["id"]
    call(path+"/messages",a,json={"content":"","media_id":upload("Photo.png",photo.getvalue(),"image/png")})
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=sign_in(browser,bob,errors)
                downloads=[]
                page.on("request",lambda req: downloads.append(req.url) if req.url.endswith(".bin") else None)
                page.locator("aside").get_by_text("Shared files QA",exact=True).click()
                page.set_viewport_size({"width":390,"height":800})
                chat_action(page,"Профиль группы").click()
                page.get_by_role("button",name="Файлы",exact=True).click()
                files=page.get_by_role("region",name="Файлы",exact=True)
                expect(files.get_by_role("button",name="Скачать Report.txt",exact=True)).to_be_visible()
                expect(files.get_by_role("button",name="Скачать Budget.csv",exact=True)).to_be_visible()
                expect(files.get_by_text("Photo.png",exact=True)).to_have_count(0)
                assert not downloads
                search=files.get_by_role("searchbox",name="Поиск по имени файла")
                search.fill("budget")
                expect(files.get_by_role("button",name="Скачать Report.txt",exact=True)).to_have_count(0)
                expect(files.get_by_role("button",name="Скачать Budget.csv",exact=True)).to_be_visible()
                with page.expect_download() as downloaded:
                    files.get_by_role("button",name="Скачать Budget.csv",exact=True).click()
                assert downloaded.value.suggested_filename=="Budget.csv"
                assert downloaded.value.path().read_bytes()==b"1,2"
                search.fill("not present")
                expect(files.get_by_text("Файлы не найдены",exact=True)).to_be_visible()
                search.fill("")
                expect(files.get_by_role("button",name="Скачать Report.txt",exact=True)).to_be_visible()
                new=call(path+"/messages",a,json={"content":"","media_id":upload("Live.txt",b"live file")})["id"]
                expect(files.get_by_role("button",name="Скачать Live.txt",exact=True)).to_be_visible()
                api.delete(path+f"/messages/{new}",headers={"Authorization":"Bearer "+a}).raise_for_status()
                expect(files.get_by_role("button",name="Скачать Live.txt",exact=True)).to_have_count(0)
                row=files.locator("article").filter(has_text="Budget.csv")
                row.get_by_role("button",name="Перейти к сообщению",exact=True).click()
                panel=page.get_by_role("region",name="Треды",exact=True)
                expect(panel.locator(f'[data-thread-message-id="{reply}"]').get_by_role("button",name="Скачать Budget.csv",exact=True)).to_be_visible()
                assert not errors,errors
                print("PASS: files tab, filename search, no automatic binary fetch, live add/delete and mobile thread jump")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
