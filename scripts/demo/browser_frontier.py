"""Browser smoke test against built assets and an isolated API fixture."""
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

import os
dist = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie/portal-web/dist"
dist = dist.resolve(strict=True)
routes = ["openai-oidc","openai-spiffe","claude-oidc","claude-spiffe","xai-dynamic"]
chat = {"messages":[], "models": dict(zip(routes,["gpt-4.1-mini"]*2+["claude-haiku-5-5"]*2+["grok-4.3"]))}
sent = []


def respond(route):
    url = urlparse(route.request.url)
    if url.hostname != "fixture.invalid":
        return route.abort()
    path = url.path
    if path == "/api/chat/message":
        sent.append(route.request.post_data_json["route"])
    if path.startswith("/api/chat"):
        return route.fulfill(json=chat)
    if path.startswith("/api/"):
        return route.fulfill(json={"authenticated":True,"name":"Alice","vault":[],"calls":[],"actors":[]})
    file = dist / path.lstrip("/")
    if file.is_file() and dist in file.resolve().parents:
        return route.fulfill(path=file)
    return route.abort()


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome",headless=True)
    for lang,width in [("es",1440),("en",390)]:
        page = browser.new_page(viewport={"width":width,"height":920})
        page.set_default_timeout(5000)
        page.route("**/*", respond)
        page.goto("https://fixture.invalid/"+lang+"/chat.html")
        page.locator("#arch-tab-llm").click()
        menu = page.locator(".model-menu .trigger")
        menu.click()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(menu).to_contain_text("SPIFFE")
        for i,route in enumerate(routes):
            page.locator("#arch-panel .service").nth(i).click()
            expect(menu).to_contain_text(chat["models"][route])
            if width > 800:
                page.locator(".views button").nth(1).click()
            else:
                expect(page.locator("figure .steps")).to_be_visible()
            expect(page.locator("figure")).to_contain_text("mintjwt" if "spiffe" in route else "xai/creds" if "xai" in route else "identity/oidc")
            if width > 800:
                page.locator(".views button").first.click()
            field = page.locator("textarea")
            field.fill("Tarifas")
            with page.expect_response("**/api/chat/message"):
                field.press("Enter")
            assert sent[-1] == route
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print(lang,width,sent[-5:])
        page.close()
    chat["models"]={"xai-dynamic":"grok-4.3"}
    page=browser.new_page()
    page.route("**/*", respond)
    page.add_init_script("sessionStorage.setItem('lumen.frontier','openai-spiffe')")
    page.goto("https://fixture.invalid/es/chat.html")
    menu=page.locator(".model-menu .trigger")
    expect(menu).to_contain_text("xAI")
    page.locator("#arch-tab-llm").click()
    page.locator("#arch-panel .service").nth(1).click()
    expect(menu).to_contain_text("xAI")
    expect(page.locator("#arch-panel [role=status]")).to_contain_text("Solo vista previa")
    menu.click()
    expect(page.locator("[role=menuitemradio]:disabled")).to_have_count(4)
    expect(page.locator("[role=menuitemradio][aria-checked=true]")).to_contain_text("xAI")
    print("Preferencia antigua · solo xAI disponible · selección y diagrama correctos")
    browser.close()
