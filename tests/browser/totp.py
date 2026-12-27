"""Opt-in TOTP UI; synthetic account on isolated local stack only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import re

import pyotp
from playwright.sync_api import expect, sync_playwright

from tests.browser.support import WEB, account, call, user_password, api
from tests.local.guard import require_local_qa


def login_password(page, username):
    page.get_by_placeholder("admin").fill(username)
    page.locator("input[type=password]").fill(user_password)
    page.get_by_role("button", name="Войти", exact=True).click()


def backup_login(page, username, code):
    login_password(page, username)
    expect(page.get_by_text("Двухфакторная аутентификация", exact=True)).to_be_visible()
    assert page.evaluate("localStorage.getItem('msng_token')") is None
    page.get_by_label("Способ подтверждения").select_option("backup")
    page.get_by_label("Резервный код 2FA", exact=True).fill(code)
    with page.expect_response(lambda r:r.url.endswith("/auth/login/totp")) as exchange:
        page.get_by_role("button", name="Подтвердить вход").click()
    request=exchange.value.request
    assert "authorization" not in request.all_headers()
    assert request.post_data_json["method"] == "backup"
    assert request.post_data_json["code"] == code
    assert exchange.value.status in (200, 202)


async def leave_only_final_code(uid, username, code):
    # This fixture skips nine logins without clearing actual rate-limit state.
    # Only the disposable run marker and exact synthetic account authorize it.
    from sqlalchemy import delete, select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from app.crypto.totp import backup_digest
    from app.models.totp import TotpBackupCode, TotpCredential
    from app.models.user import User

    require_local_qa(os.environ)
    engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    try:
        async with async_sessionmaker(engine)() as db:
            user = await db.scalar(select(User).where(User.id == uid).with_for_update())
            assert user.username == username and username.startswith("qa_") and not user.is_bot
            credential = await db.get(TotpCredential, uid)
            digest = backup_digest(uid, credential.credential_id, code)
            await db.execute(delete(TotpBackupCode).where(
                TotpBackupCode.credential_id == credential.credential_id, TotpBackupCode.digest != digest,
            ))
            await db.commit()
    finally:
        await engine.dispose()


def assert_no_session(page):
    assert page.evaluate("localStorage.getItem('msng_token')") is None


def check_axe(page):
    axe_path = os.getenv("QA_VISUAL_AXE")
    if axe_path:
        page.add_script_tag(path=axe_path)
        findings = page.evaluate("async ()=> (await axe.run()).violations.map(v=>({id:v.id,targets:v.nodes.map(n=>n.target)}))")
        assert not findings, findings


def open_privacy(page):
    page.get_by_title("Профиль", exact=True).click()
    page.get_by_role("button", name="Конфиденциальность").click()
    return page.get_by_role("region", name="Двухфакторная аутентификация")


def configure(page, purpose, old_code=None):
    panel = open_privacy(page)
    panel.get_by_role("button", name=purpose).click()
    panel.get_by_label("Текущий пароль", exact=True).fill(user_password)
    if old_code:
        panel.get_by_label("Способ подтверждения").select_option("backup")
        panel.get_by_label("Резервный код 2FA", exact=True).fill(old_code)
    if purpose == "Отключить 2FA":
        panel.get_by_label("Я осознанно отключаю двухфакторную защиту").check()
        panel.get_by_role("button", name="Подтвердить действие").click()
        expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
        return []
    panel.get_by_role("button", name="Продолжить").click()
    expect(panel.get_by_label("Я сохранил новые резервные коды 2FA")).to_be_visible()
    expect(panel.get_by_role("button", name="Подтвердить действие")).to_be_disabled()
    secrets = panel.locator("code").all_text_contents()
    assert len(secrets) == (10 if purpose == "Обновить резервные коды 2FA" else 11)
    assert not any(secret in page.evaluate("JSON.stringify([localStorage,sessionStorage])") for secret in secrets)
    panel.get_by_label("Я сохранил новые резервные коды 2FA").check()
    if len(secrets) == 11:
        panel.get_by_label("Код аутентификатора").fill(pyotp.TOTP(secrets[0]).now())
    panel.get_by_role("button", name="Подтвердить действие").click()
    expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
    return secrets[-10:]


def new_page(browser, errors, width=1280):
    page = browser.new_context(viewport={"width": width, "height": 780}).new_page()
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(WEB)
    return page


def enrolled(browser, admin, errors, fixtures, width=1280):
    username, _, uid = account(admin)
    fixtures.append((uid, username))
    page = new_page(browser, errors, width)
    login_password(page, username)
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
    codes = configure(page, "Включить 2FA")
    return page, username, uid, codes


def run_recovery(browser, admin, errors, fixtures, disable=False):
    # Independent account: max five password logins/min and factor attempts
    # per pair/300s. No production limit adjustment or clearing counters.
    page, username, uid, codes = enrolled(browser, admin, errors, fixtures, 320 if disable else 360)
    # Playwright sync API owns a running event loop on this thread. Keep
    # the guarded async DB fixture on an independent worker.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: asyncio.run(leave_only_final_code(uid, username, codes[-1]))).result()
    backup_login(page, username, codes[-1])
    expect(page.get_by_text("Восстановление 2FA", exact=True)).to_be_visible()
    assert_no_session(page)
    expect(page.get_by_role("button", name="Восстановить 2FA")).to_be_disabled()
    expect(page.get_by_label("Код аутентификатора")).to_be_focused()
    check_axe(page)
    if disable:
        # Keep explicit proof cancellation on this separate account, so the
        # replacement account can exercise reload + successful new-code login
        # without spending a sixth shared factor attempt.
        page.get_by_role("button", name="Начать вход заново").click()
        expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
        backup_login(page, username, codes[-1])
        expect(page.get_by_text("Восстановление 2FA", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Отключить 2FA")).to_be_disabled()
        page.get_by_label("Я осознанно отключаю двухфакторную защиту").check()
        page.get_by_role("button", name="Отключить 2FA").click()
        expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
        assert_no_session(page)
        login_password(page, username)
        expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
        return
    # Enrollment confirm + initial recovery + recovery after reload +
    # replacement confirm + new backup login = exactly five factor attempts.
    page.reload()
    backup_login(page, username, codes[-1])
    expect(page.get_by_text("Восстановление 2FA", exact=True)).to_be_visible()
    replacement = page.locator("code").all_text_contents()
    assert len(replacement) == 11
    assert not any(secret in page.evaluate("JSON.stringify([localStorage,sessionStorage])") for secret in replacement)
    page.get_by_label("Я сохранил новые резервные коды 2FA").check()
    page.get_by_label("Код аутентификатора").fill(pyotp.TOTP(replacement[0]).now())
    page.get_by_role("button", name="Восстановить 2FA").click()
    expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
    assert_no_session(page)
    backup_login(page, username, replacement[1])
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()


def run_management(browser, admin, errors, fixtures, purpose):
    page, username, _, codes = enrolled(browser, admin, errors, fixtures)
    backup_login(page, username, codes[0])
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
    fresh = configure(page, purpose, codes[1])
    if fresh:
        backup_login(page, username, fresh[0])
    else:
        login_password(page, username)
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()


def run_setup_cancel(browser, admin, errors, fixtures):
    username, _, uid = account(admin)
    fixtures.append((uid, username))
    page = new_page(browser, errors)
    login_password(page, username)
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
    panel = open_privacy(page)
    panel.get_by_role("button", name="Включить 2FA").click()
    panel.get_by_label("Текущий пароль", exact=True).fill(user_password)
    with page.expect_response(lambda r:r.url.endswith("/auth/totp/setup")) as setup:
        panel.get_by_role("button", name="Продолжить").click()
    assert setup.value.status == 201
    expect(panel.get_by_label("Я сохранил новые резервные коды 2FA")).to_be_visible()
    seed = panel.locator("code").first.inner_text()
    otp = pyotp.TOTP(seed)
    import time
    incorrect = next(f"{i:06d}" for i in range(10) if f"{i:06d}" not in
                     [otp.at(time.time()+offset) for offset in (-30, 0, 30)])
    panel.get_by_label("Я сохранил новые резервные коды 2FA").check()
    panel.get_by_label("Код аутентификатора").fill(incorrect)
    with page.expect_response(lambda r:r.url.endswith("/auth/totp/confirm")) as confirm:
        panel.get_by_role("button", name="Подтвердить действие").click()
    assert confirm.value.status == 401
    expect(panel.locator("code")).to_have_count(0)
    with page.expect_response(lambda r:r.url.endswith("/auth/totp/cancel")) as cancel:
        panel.get_by_role("button", name="Отмена").click()
    assert cancel.value.status == 204
    expect(panel.get_by_text("2FA выключена", exact=True)).to_be_visible()


def run_replay(browser, admin, errors, fixtures):
    page, username, _, codes = enrolled(browser, admin, errors, fixtures)
    backup_login(page, username, codes[0])
    expect(page.get_by_title("Профиль", exact=True)).to_be_visible()
    other = new_page(browser, errors, 360)
    login_password(other, username)
    other.get_by_label("Способ подтверждения").select_option("backup")
    other.get_by_label("Резервный код 2FA", exact=True).fill(codes[0])
    requests = []
    other.on("request", lambda r: requests.append(r.url))
    with other.expect_response(lambda r:r.url.endswith("/auth/login/totp")) as response:
        other.get_by_role("button", name="Подтвердить вход").click()
    assert response.value.status == 401
    assert_no_session(other)
    expect(other.get_by_role("alert")).to_be_visible()
    other.get_by_label("Резервный код 2FA", exact=True).fill(codes[1])
    other.get_by_role("button", name="Подтвердить вход").click()
    expect(other.get_by_title("Профиль", exact=True)).to_be_visible()
    assert not any(url.endswith("/auth/refresh") for url in requests)


def run_wrong_and_rate(browser, admin, errors, fixtures):
    page, username, _, _ = enrolled(browser, admin, errors, fixtures)
    login_password(page, username)
    expect(page.get_by_text("Двухфакторная аутентификация", exact=True)).to_be_visible()
    page.get_by_label("Способ подтверждения").select_option("backup")
    # Well-formed invalid backup; durable and Redis budgets are genuine.
    wrong = "msng_2fa_" + "Z" * 32
    for _ in range(3):
        page.get_by_label("Резервный код 2FA", exact=True).fill(wrong)
        with page.expect_response(lambda r: r.url.endswith("/auth/login/totp")) as response:
            page.get_by_role("button", name="Подтвердить вход").click()
        assert response.value.status == 401
    page.get_by_role("button", name="Начать вход заново").click()
    expect(page.get_by_role("button", name="Войти", exact=True)).to_be_visible()
    login_password(page, username)
    page.get_by_label("Способ подтверждения").select_option("backup")
    # Enrollment confirmation already spent one attempt; the fourth invalid
    # code spends attempt five and the next two are denied by the pair limiter.
    for expected in [401, 429, 429]:
        page.get_by_label("Резервный код 2FA", exact=True).fill(wrong)
        with page.expect_response(lambda r: r.url.endswith("/auth/login/totp")) as response:
            page.get_by_role("button", name="Подтвердить вход").click()
        assert response.value.status == expected
    expect(page.get_by_role("alert")).to_contain_text("Слишком много попыток")
    assert_no_session(page)


def run_delayed_tab(browser, admin, errors, fixtures):
    page, username, _, codes = enrolled(browser, admin, errors, fixtures, 360)
    # Intercept the valid response, inject newer tab token identity, then let
    # old result reach the UI. An unrelated localStorage identity must survive.
    login_password(page, username)
    page.get_by_label("Способ подтверждения").select_option("backup")
    page.get_by_label("Резервный код 2FA", exact=True).fill(codes[0])
    new_token = "new-tab-identity"
    requests = []
    other = page.context.new_page()
    other.goto(WEB)
    other.on("pageerror", lambda e: errors.append(str(e)))
    def delayed(route):
        response = route.fetch()
        assert response.status == 200
        other.evaluate("(token)=>localStorage.setItem('msng_token',token)", new_token)
        route.fulfill(response=response)
    page.on("request", lambda r: requests.append(r.url))
    page.route(re.compile(r"/auth/login/totp$"), delayed)
    page.get_by_role("button", name="Подтвердить вход").click()
    expect(page.get_by_text("Сессия изменилась", exact=True)).to_be_visible()
    assert page.evaluate("localStorage.getItem('msng_token')") == new_token
    assert not any(url.endswith("/auth/refresh") for url in requests)
    other.close()


def run_english(browser, admin, errors, fixtures):
    page, username, _, _ = enrolled(browser, admin, errors, fixtures, 320)
    page.evaluate("localStorage.setItem('msng_language','en')")
    page.reload()
    page.get_by_placeholder("admin").fill(username)
    page.locator("input[type=password]").fill(user_password)
    # English tab and submit share visible text; keyboard Enter on the
    # password input is the actual sign-in action, never the tab button.
    page.locator("input[type=password]").press("Enter")
    expect(page.get_by_text("Two-factor authentication", exact=True)).to_be_visible()
    expect(page.get_by_label("Authenticator code")).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Restart sign-in")).to_be_visible()
    check_axe(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def main():
    require_local_qa(os.environ)
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    fixtures = []
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                run_recovery(browser, admin, errors, fixtures)
                run_recovery(browser, admin, errors, fixtures, disable=True)
                for purpose in ("Заменить аутентификатор", "Обновить резервные коды 2FA", "Отключить 2FA"):
                    run_management(browser, admin, errors, fixtures, purpose)
                run_delayed_tab(browser, admin, errors, fixtures)
                run_english(browser, admin, errors, fixtures)
                run_setup_cancel(browser, admin, errors, fixtures)
                run_replay(browser, admin, errors, fixtures)
                run_wrong_and_rate(browser, admin, errors, fixtures)
                assert not errors, errors
            finally:
                browser.close()
    finally:
        # Revoked registration bearers cannot clean these accounts. This is
        # exclusively the marked disposable stack; admin deactivates only
        # the exact synthetic fixture IDs (and the stack is then destroyed).
        require_local_qa(os.environ)
        for uid, username in fixtures:
            assert username.startswith("qa_")
            call(f"/admin/users/{uid}/active", admin, "PATCH", json={"active": False})
        api.close()


if __name__ == "__main__":
    main()
