"""All local accent preferences, real computed contrast, system mode and narrow screens."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.support import account, call, cleanup_users, settings, sign_in

ACCENTS = (
    ("ai", "Ай (индиго)"), ("fuji", "Фудзи (глициния)"), ("sakura", "Сакура"),
    ("matcha", "Матча"), ("kaki", "Каки (хурма)"), ("teal", "Бирюза"),
    ("amber", "Янтарь"), ("red", "Красный"),
)


def verify_colors(page):
    # Canvas resolves modern CSS color-mix(), including compositing alpha.
    result = page.evaluate("""() => {
      const css = getComputedStyle(document.documentElement);
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 1;
      const ctx = canvas.getContext('2d', {willReadFrequently:true});
      const color = key => css.getPropertyValue(key).trim();
      const pixel = (...colors) => {
        ctx.clearRect(0,0,1,1);
        for (const value of colors) {
          ctx.fillStyle = value; ctx.fillRect(0,0,1,1);
        }
        return [...ctx.getImageData(0,0,1,1).data].slice(0,3);
      };
      const luminance = rgb => rgb.map(x => x/255).map(v =>
          v<=0.04045 ? v/12.92 : ((v+0.055)/1.055)**2.4)
          .reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
      const ratio = (x,y) => {
        const a=luminance(x),b=luminance(y);
        return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
      };
      const bad = [];
      const surfaces = ['--bg','--bg2','--work-sidebar','--work-sidebar-raised'];
      for (const surface of surfaces) {
        for (const fg of ['--text','--text2','--accent']) {
          for (const selected of [false,true]) {
            const bg = pixel(color(surface), ...(selected?[color('--accent-muted')]:[]));
            const contrast = ratio(pixel(color(fg)),bg);
            if(contrast<4.5) bad.push([surface,fg,selected,contrast]);
          }
        }
      }
      for(const bg of ['--accent','--accent-hover']){
        const contrast=ratio(pixel(color('--on-accent')),pixel(color(bg)));
        if(contrast<4.5) bad.push([bg,'--on-accent',contrast]);
      }
      return {color:color('--accent'), bad};
    }""")
    assert result["color"].startswith("#"), result
    assert not result["bad"], result
    return result["color"]


def main():
    admin = call("/auth/login", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})["access_token"]
    alice, _, _ = account(admin)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
            try:
                page = sign_in(browser, alice, errors)
                settings(page)
                html = page.locator("html")
                group = page.get_by_role("group", name="Цветовой акцент")
                expect(group.get_by_role("button")).to_have_count(8)
                page.evaluate("window.__appearanceNoReload = true")
                colors = {}
                for mode, name in (("light", "Светлая"), ("dark", "Тёмная")):
                    page.get_by_role("button", name=name, exact=True).click()
                    expect(html).to_have_attribute("data-theme", mode)
                    for key, label in ACCENTS:
                        control = group.get_by_role("button", name=label, exact=True)
                        control.click()
                        expect(control).to_have_attribute("aria-pressed", "true")
                        expect(group.locator('[aria-pressed="true"]')).to_have_count(1)
                        expect(html).to_have_attribute("data-accent", key)
                        colors[mode, key] = verify_colors(page)
                        assert page.evaluate("window.__appearanceNoReload === true")
                assert len(set(colors.values())) == 16, colors
                page.reload()
                expect(html).to_have_attribute("data-theme", "dark")
                expect(html).to_have_attribute("data-accent", "red")
                page.get_by_title("Профиль", exact=True).wait_for()
                settings(page)
                page.emulate_media(color_scheme="light")
                page.get_by_role("button", name="Системная", exact=True).click()
                expect(html).not_to_have_attribute("data-theme", "dark")
                assert verify_colors(page) == colors["light", "red"]
                page.emulate_media(color_scheme="dark")
                page.wait_for_function(
                    "(color) => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() === color",
                    arg=colors["dark", "red"],
                )
                assert verify_colors(page) == colors["dark", "red"]
                expect(html).to_have_attribute("data-accent", "red")
                assert page.evaluate("localStorage.getItem('theme')") is None
                page.evaluate("""() => {
                    localStorage.setItem('theme','purple');
                    localStorage.removeItem('messenger:accent');
                }""")
                page.reload()
                expect(html).to_have_attribute("data-theme", "dark")
                expect(html).to_have_attribute("data-accent", "fuji")
                assert page.evaluate("localStorage.getItem('theme')") == "dark"
                page.get_by_title("Профиль", exact=True).wait_for()
                settings(page)
                group = page.get_by_role("group", name="Цветовой акцент")
                for width in (320, 360):
                    page.set_viewport_size({"width": width, "height": 740})
                    for key, label in ACCENTS:
                        button = group.get_by_role("button", name=label, exact=True)
                        button.click()
                        expect(html).to_have_attribute("data-accent", key)
                        rect = button.bounding_box()
                        assert rect and rect["x"] >= 0 and rect["x"]+rect["width"] <= width+1, rect
                        assert rect["height"] >= 44
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                directory = os.getenv("QA_STYLE_SCREENSHOTS")
                if directory:
                    Path(directory).mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(Path(directory) / "accents-mobile.png"))
                assert not errors, errors
                print("PASS: 16 color pairs, computed contrast, no reload, persistence, system theme, legacy purple, 320/360 px controls")
            finally:
                browser.close()
    finally:
        cleanup_users()


if __name__ == "__main__":
    main()
