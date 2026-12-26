"""Storage dashboard on phone and actual frontend upload preflight."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, _ = account(admin)
    group=call("/chats/group",a,json={"name":"Storage QA","member_ids":[]})["id"]
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                root=browser.new_page(viewport={"width":360,"height":800})
                root.set_default_timeout(12000)
                root.on("pageerror",lambda e: errors.append(str(e)))
                root.goto(WEB)
                root.get_by_placeholder("admin").fill("admin")
                root.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                root.get_by_text("Войти",exact=True).click()
                root.get_by_title("Профиль",exact=True).click()
                root.get_by_role("button",name="Админ-панель",exact=False).click()
                dialog=root.get_by_role("dialog",name="Админ-панель",exact=True)
                dialog.get_by_role("button",name="Хранилище",exact=True).click()
                panel=dialog.get_by_role("region",name="Хранилище и медиа",exact=True)
                expect(panel.get_by_text("Файловая система медиа",exact=True)).to_be_visible()
                expect(panel.get_by_text("Учтённые данные",exact=True)).to_be_visible()
                expect(panel.get_by_text("База данных",exact=False)).to_be_visible()
                assert root.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                cap=panel.get_by_label("Лимит, MiB",exact=True)
                cap.fill("1")
                form=panel.locator("form").filter(has_text="Максимальный размер загрузки")
                form.get_by_role("button",name="Сохранить",exact=True).click()
                expect(root.get_by_text("Сохранено",exact=True)).to_be_visible()
                assert call("/media/policy",a,"GET")["max_upload_mb"]==1

                member=sign_in(browser,alice,errors)
                member.locator("aside").get_by_text("Storage QA",exact=True).click()
                uploads=[]
                member.on("request",lambda req: uploads.append(req.url.rsplit("/", 1)[-1]) if req.method=="POST" and req.url.endswith(("/media/files", "/media/reuse")) else None)
                file=member.locator(".chat-area input[type=file]")
                file.set_input_files({"name":"too-large.txt","mimeType":"text/plain","buffer":b"x"*(1024**2+1)})
                expect(member.get_by_text("Файл слишком большой (макс 1 MiB)",exact=False)).to_be_visible()
                assert not uploads,uploads
                with member.expect_response(lambda res: res.request.method=="POST" and res.url.endswith("/media/files")) as transferred:
                    file.set_input_files({"name":"within-limit.txt","mimeType":"text/plain","buffer":b"safe synthetic text"})
                assert transferred.value.status==200
                expect(member.get_by_text("within-limit.txt",exact=False)).to_be_visible()
                assert uploads==["reuse","files"],uploads
                assert not errors,errors
                print("PASS: mobile storage metrics and primary policy editor, oversized file does not reach upload, valid file succeeds")
            finally:
                browser.close()
    finally:
        call("/admin/storage-policy",admin,"PATCH",json={"max_upload_mb":None})
        call(f"/chats/{group}",a,"DELETE")
        cleanup_users()


if __name__=="__main__":
    main()
