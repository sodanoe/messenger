"""Global mobile and scoped history search use explicit filters and file names."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, api, call, cleanup_users, photo, sign_in


def main():
    admin=call("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice,a,_=account(admin)
    bob,b,bid=account(admin)
    cid=call("/chats/group",a,json={"name":"Filtered search QA","member_ids":[bid]})["id"]
    path=f"/chats/{cid}"
    call(path+"/messages",a,json={"content":"Common alpha marker"})
    call(path+"/messages",b,json={"content":"Common beta marker"})
    file=call("/media/files",b,files={"file":("report-final.txt",b"report data","text/plain")})
    mid=call(path+"/messages",b,json={"content":"","media_id":file["id"]})["id"]
    image=call("/media/upload",a,files={"file":("search.png",photo.getvalue(),"image/png")})
    call(path+"/messages",a,json={"content":"Common picture marker","media_id":image["id"]})
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=sign_in(browser,alice,errors)
                page.set_viewport_size({"width":390,"height":800})
                page.get_by_title("Поиск",exact=True).click()
                page.get_by_role("button",name="Сообщения",exact=True).click()
                query=page.get_by_placeholder("Поиск по сообщениям...")
                query.fill("Common")
                results=page.get_by_role("region",name="Результаты поиска сообщений")
                expect(results.get_by_text("Common alpha marker",exact=True)).to_be_visible()
                expect(results.get_by_text("Common beta marker",exact=True)).to_be_visible()
                page.get_by_role("button",name="Фильтры",exact=False).first.click()
                page.get_by_label("Автор сообщения",exact=True).fill(bob)
                expect(results.get_by_text("Common alpha marker",exact=True)).to_have_count(0)
                expect(results.get_by_text("Common beta marker",exact=True)).to_be_visible()
                query.fill("")
                page.get_by_label("Вложения",exact=True).select_option("file")
                expect(results.get_by_text("report-final.txt",exact=True)).to_be_visible()
                expect(results.get_by_text("Common beta marker",exact=True)).to_have_count(0)
                page.get_by_label("В чате",exact=True).select_option(str(cid))
                page.get_by_label("С даты",exact=True).fill("2026-12-25")
                page.get_by_label("По дату",exact=True).fill("2026-12-24")
                expect(page.get_by_text("Проверьте диапазон дат",exact=True)).to_be_visible()
                page.get_by_label("С даты",exact=True).fill("")
                page.get_by_label("По дату",exact=True).fill("")
                query.fill("report-final")
                expect(results.get_by_text("report-final.txt",exact=True)).to_be_visible()
                results.get_by_text("report-final.txt",exact=True).click()
                expect(page.locator(f'[data-msg-id="{mid}"]')).to_be_visible()
                # Full history search inside a single chat shares the filters.
                page.get_by_title("Поиск по сообщениям",exact=True).click()
                page.get_by_role("button",name="Вся история",exact=True).click()
                page.get_by_role("button",name="Фильтры",exact=False).first.click()
                page.get_by_label("Вложения",exact=True).select_option("image")
                expect(results.get_by_text("Common picture marker",exact=True)).to_be_visible()
                expect(results.get_by_text("report-final.txt",exact=True)).to_have_count(0)
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                assert not errors,errors
                print("PASS: mobile global search filters, author, attachment, invalid dates, filename and scoped search")
            finally:
                browser.close()
    finally:
        api.delete(path,headers={"Authorization":"Bearer "+a})
        cleanup_users()


if __name__=="__main__":
    main()
