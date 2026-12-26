"""Explicit quarantine and restore confirmation on synthetic loopback files."""
import os
from pathlib import Path
import time
import uuid

from playwright.sync_api import expect, sync_playwright
from tests.browser.support import WEB, cleanup_users
from urllib.parse import urlparse


def main():
    api = urlparse(os.environ["BASE_URL"])
    if api.hostname != "127.0.0.1" or api.port in (None,8000,80,443):
        raise SystemExit("Disposable non-default loopback API only")
    media=Path(os.environ["MEDIA_DIR"])
    relative=Path("blobs/2025/01/01/"+uuid.uuid4().hex+".bin")
    file=media/relative
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_bytes(b"synthetic browser fixture")
    old=time.time()-2*86400
    os.utime(file,(old,old))
    errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page=browser.new_page(viewport={"width":360,"height":800})
                page.set_default_timeout(12000)
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(WEB)
                page.get_by_placeholder("admin").fill("admin")
                page.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                page.get_by_text("Войти",exact=True).click()
                page.get_by_title("Профиль",exact=True).click()
                page.get_by_role("button",name="Админ-панель",exact=False).click()
                dialog=page.get_by_role("dialog",name="Админ-панель",exact=True)
                dialog.get_by_role("button",name="Хранилище",exact=True).click()
                panel=dialog.locator('article[aria-label="Управление карантином"]')
                for label in ("Поместить потеряшки в карантин","Восстановить из карантина"):
                    panel.get_by_role("button",name=label,exact=True).click()
                    preview=panel.get_by_role("region",name="Предпросмотр действия",exact=True)
                    expect(preview.get_by_text("Выбрано файлов: 1",exact=False)).to_be_visible()
                    # Preview is strictly nonmutating.
                    assert file.exists() == (label=="Поместить потеряшки в карантин")
                    confirm=preview.get_by_role("button",name="Подтвердить действие")
                    expect(confirm).to_be_disabled()
                    preview.get_by_label("Текущий пароль",exact=True).fill(os.environ["ADMIN_PASSWORD"])
                    with page.expect_response(lambda response:response.url.endswith("/admin/storage/orphan-execute")) as action:
                        confirm.click()
                    assert action.value.status==200,action.value.status
                    result=panel.get_by_role("region",name="Результат действия",exact=True)
                    expect(result.get_by_text("Обработано файлов: 1",exact=False)).to_be_visible()
                assert file.read_bytes()==b"synthetic browser fixture"
                assert not list((media/".orphaned").glob("*/"+relative.as_posix()))
                assert not errors,errors
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            finally:
                browser.close()
        print("PASS: mobile primary-only preview, password-confirmed quarantine and restore, no mutation before confirmation")
    finally:
        file.unlink(missing_ok=True)
        for path in (media/".orphaned").glob("*/"+relative.as_posix()):
            path.unlink(missing_ok=True)
        cleanup_users()


if __name__=="__main__":
    main()
