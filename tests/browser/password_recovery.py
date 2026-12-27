"""Mobile reauthentication, one-time recovery code and cross-device logout."""
import os

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, cleanup_users, sign_in, users

NEW_PASSWORD = "browser-new-password-123!"


def main():
    admin = call("/auth/login", json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, a, aid = account(admin)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                old = sign_in(browser, alice, errors)
                root = browser.new_page(viewport={"width":390,"height":844})
                root.set_default_timeout(12000)
                root.on("pageerror", lambda e: errors.append(str(e)))
                root.goto(WEB)
                root.get_by_placeholder("admin").fill("admin")
                root.locator("input[type=password]").fill(os.environ["ADMIN_PASSWORD"])
                root.get_by_text("Войти",exact=True).click()
                root.get_by_title("Профиль",exact=True).click()
                root.get_by_role("button",name="Админ-панель",exact=False).click()
                root.get_by_role("button",name="Пользователи",exact=True).click()
                root.get_by_label("Поиск пользователей",exact=True).fill(alice)
                row = root.locator(f'[data-account-id="{aid}"]')
                row.get_by_role("button",name="Восстановить пароль",exact=True).click()
                form = root.get_by_role("region",name="Восстановление пароля",exact=True)
                expect(form).to_be_visible()
                password = form.get_by_label("Ваш пароль администратора",exact=True)
                expect(password).to_have_attribute("type","password")
                password.fill("wrong-password")
                form.get_by_role("button",name="Выдать код восстановления",exact=True).click()
                expect(form.get_by_role("alert")).to_contain_text("Неверный пароль администратора")
                password.fill(os.environ["ADMIN_PASSWORD"])
                form.get_by_role("button",name="Выдать код восстановления",exact=True).click()
                secret_box = form.get_by_role("status").filter(has_text="Сохраните код восстановления сейчас")
                expect(secret_box).to_be_visible()
                code = secret_box.locator("code").inner_text()
                assert code.startswith("msng_reset_")
                assert code not in root.evaluate("JSON.stringify(localStorage)")
                root.get_by_role("button",name="Готово",exact=True).click()
                expect(form).to_have_count(0)
                assert code not in root.locator("body").inner_text()
                expect(old.get_by_title("Профиль",exact=True)).to_be_visible()

                old.get_by_title("Профиль",exact=True).click()
                notice = old.get_by_role("region",name="Безопасность аккаунта")
                expect(notice.get_by_role("button",name="Отменить код восстановления")).to_be_visible()

                reset = browser.new_page(viewport={"width":390,"height":844})
                reset.set_default_timeout(12000)
                reset.on("pageerror",lambda e: errors.append(str(e)))
                reset.goto(WEB)
                reset.get_by_role("button",name="Забыли пароль?",exact=True).click()
                reset.get_by_label("Логин",exact=True).fill(alice)
                reset.get_by_label("Код восстановления",exact=True).fill(code)
                reset.get_by_label("Новый пароль",exact=True).fill(NEW_PASSWORD)
                reset.get_by_label("Повторите пароль",exact=True).fill(NEW_PASSWORD)
                reset.get_by_role("button",name="Сменить пароль",exact=True).click()
                expect(reset.get_by_text("Пароль изменён. Войдите с новым паролем.",exact=True)).to_be_visible()
                expect(reset.get_by_role("button",name="Войти",exact=True)).to_be_visible()
                expect(old.get_by_role("button",name="Войти",exact=True)).to_be_visible()
                assert code not in reset.evaluate("JSON.stringify(localStorage)")
                reset.get_by_placeholder("admin").fill(alice)
                reset.locator("input[type=password]").fill(NEW_PASSWORD)
                reset.get_by_role("button",name="Войти",exact=True).click()
                expect(reset.get_by_title("Профиль",exact=True)).to_be_visible()
                reset.get_by_title("Профиль",exact=True).click()
                expect(reset.get_by_role("region",name="Безопасность аккаунта")).to_contain_text("Восстановление пароля:")
                reset.get_by_role("button",name="Безопасность",exact=False).click()
                panel = reset.get_by_role("region",name="Коды восстановления пароля")
                expect(panel).to_be_visible()
                panel.get_by_label("Текущий пароль для кодов восстановления пароля").fill(NEW_PASSWORD)
                panel.get_by_role("button",name="Создать коды восстановления пароля").click()
                secret = panel.get_by_role("status").filter(has_text="Сохраните коды восстановления пароля сейчас")
                expect(secret).to_be_visible()
                personal = secret.locator("code").inner_text().splitlines()
                assert len(personal) == 5 and all(c.startswith("msng_saved_") for c in personal)
                assert personal[0] not in reset.evaluate("JSON.stringify(localStorage)")
                secret.get_by_role("button",name="Готово",exact=True).click()
                expect(secret).to_have_count(0)
                assert personal[0] not in reset.locator("body").inner_text()

                second = browser.new_page(viewport={"width":390,"height":844})
                second.set_default_timeout(12000)
                second.on("pageerror",lambda e: errors.append(str(e)))
                second.goto(WEB)
                second.get_by_role("button",name="Забыли пароль?",exact=True).click()
                second.get_by_label("Логин",exact=True).fill(alice)
                second.get_by_label("Код восстановления",exact=True).fill(personal[0])
                final_password = "browser-personal-recovery!"
                second.get_by_label("Новый пароль",exact=True).fill(final_password)
                second.get_by_label("Повторите пароль",exact=True).fill(final_password)
                second.get_by_role("button",name="Сменить пароль",exact=True).click()
                expect(second.get_by_text("Пароль изменён. Войдите с новым паролем.",exact=True)).to_be_visible()
                expect(reset.get_by_role("button",name="Войти",exact=True)).to_be_visible()
                new = call("/auth/login", json={"username":alice,"password":final_password})["access_token"]
                users.remove(a)
                users.append(new)
                assert not errors, errors
                print("PASS: mobile admin reauthentication, one-time code not stored, explicit login with new password, personal code recovery and previous socket logout")
            finally:
                browser.close()
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
