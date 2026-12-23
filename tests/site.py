"""Smoke-test the offline site, lesson navigation and interactive counterexamples."""

from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright

site = Path("site").resolve()
with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=shutil.which("google-chrome") or shutil.which("chromium")
    )
    tab = browser.new_page()
    errors = []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    tab.on("requestfailed", lambda request: errors.append(request.url))
    files = sorted(site.glob("*.html"))
    assert len(files) >= 72
    for viewport in [dict(width=1440, height=960), dict(width=375, height=812)]:
        tab.set_viewport_size(viewport)
        for f in files:
            tab.goto(f.as_uri())
            assert tab.locator("h1").count() == 1, f
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                f,
                viewport,
            )
            if f.name.startswith("trace-"):
                assert "Violated" in tab.locator("#choose option:checked").inner_text()
                tab.locator("#next").click()
                assert tab.locator("#slider").input_value() == "1"
                tab.locator("#back").click()
                tab.select_option("#engine", "upstream")
                assert "Violated" in tab.locator("#choose option:checked").inner_text()
            elif f.name == "explorer.html":
                tab.select_option("#choose", index=2)
                end = int(tab.locator("#slider").get_attribute("max"))
                for i in range(end + 1):
                    tab.locator("#next").click()
                assert "repeats" in tab.locator("#position").inner_text()
            elif f.name == "rattle.html":
                guide = tab.locator("main")
                assert "RATTLE_COMPILER=guarded" in guide.inner_text()
                assert "mailbox" in guide.inner_text()
                assert guide.locator('a[href$="/rattle/channel.rt"]').count() >= 1
                assert guide.locator('a[href$="/rattle/mailbox.py"]').count() >= 1
                assert guide.locator('.switch a[aria-current="page"]').inner_text() == "Rattle"
            elif f.name == "index.html":
                card = tab.locator('main .cards a[href="rattle.html"]')
                assert card.count() == 1
                card.click()
                tab.wait_for_url("**/rattle.html", timeout=5000)
                assert "Rattle frontend" in tab.locator("h1").inner_text()
                tab.goto(f.as_uri())
                tab.fill("#q", "rattle frontend")
                tab.press("#q", "Enter")
                tab.wait_for_url("**/rattle.html", timeout=5000)
                tab.goto(f.as_uri())
                if viewport["width"] < 800:
                    tab.locator("#toggle").click()
                    assert tab.locator("aside").is_visible()
                    tab.locator("#toggle").click()
                tab.fill("#q", "commit python")
                tab.press("#q", "Enter")
                tab.wait_for_url("**/python-commit.html", timeout=5000)
                tab.locator(".switch").get_by_text("C++", exact=True).click()
                tab.wait_for_url("**/cpp-commit.html", timeout=5000)
                assert "forget decision" in tab.locator("main").inner_text()
        tab.goto((site / "rattle.html").as_uri())
        tab.locator('main a[href="rattle/case-studies/rattle-http1/index.html"]').first.click()
        tab.wait_for_url("**/rattle-http1/index.html", timeout=5000)
        assert tab.locator("figure").count() == 4
        assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
        tab.click("#start")
        assert tab.locator("input").input_value() == "0"
        for _ in range(9):
            tab.click("#next")
        assert "48 read · 94 unread" in tab.inner_text("#counts")
        assert tab.is_disabled("#next")
        assert not errors, errors
    print(
        len(files),
        "pages tested at desktop and mobile widths, including interactive traces",
    )
    browser.close()
