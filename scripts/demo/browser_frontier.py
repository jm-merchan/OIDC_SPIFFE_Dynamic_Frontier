"""Browser smoke test against built assets and an isolated API fixture."""
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

import os
dist = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie/portal-web/dist"
dist = dist.resolve(strict=True)
routes = ["openai-oidc","openai-spiffe","claude-oidc","claude-spiffe","xai-dynamic"]
chat = {"messages":[], "tracing":True, "models": dict(zip(routes,["gpt-6-luna"]*2+["claude-haiku-5-5"]*2+["grok-4.3"]))}
sent = []
reports = {}


def permissions(route):
    provider = route.split("-")[0]
    steps = []
    for phase in ("classifier", "agent"):
        base = dict(phase=phase, target=provider, token_hash=phase + "-digest", duration_ms=20)
        endpoint = "/v1/messages" if provider == "claude" else "/v1/chat/completions"
        other = "/v1/models" if provider == "xai" else "/v1/files?limit=1"
        steps.append(dict(base, step_id=phase+"-post", operation="POST", http=200,
                          detail="POST "+endpoint, answer="OK"))
        steps.append(dict(base, step_id=phase+"-get", operation="GET", http=401 if provider=="openai" else 403,
                          detail="GET "+other, message="Missing scopes: api.files.read." if provider=="openai" else "Permission denied."))
    return dict(trace="fixture-trace", route=route, phases=dict(classifier=True, agent=True), steps=steps)


def respond(route):
    url = urlparse(route.request.url)
    if url.hostname != "fixture.invalid":
        return route.abort()
    path = url.path
    if path == "/api/laboratorio":
        return route.fulfill(json=dict(provider_models=chat["models"], results=reports))
    if path == "/api/laboratorio/llm-permisos":
        selected = route.request.post_data_json["route"]
        report = permissions(selected)
        reports["llm-permisos/" + selected] = report
        return route.fulfill(json=report)
    if path == "/api/task-agents":
        return route.fulfill(json=dict(ready=False, profiles=[], choices=[]))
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
        expect(page.locator(".tracing-note")).to_contain_text("LangSmith")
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
        reports.clear()
        page.goto("https://fixture.invalid/"+lang+"/laboratorio.html?caso=llm-permisos&ruta=openai-oidc")
        expect(page.locator("#family-provider")).to_have_attribute("aria-selected","true")
        expect(page.locator("#family-llm")).to_have_count(0)
        flow = page.locator(".permissions-flow")
        for i, route in enumerate(routes):
            if i:
                page.locator(".provider-lab .trigger").click()
                page.keyboard.press("ArrowDown")
                page.keyboard.press("Enter")
            expect(flow.locator(".exchange")).to_have_count(8 if route=="xai-dynamic" else 12)
            page.locator(".provider-lab .btn-accent").click()
            expect(flow.locator(".diagnostic")).to_have_count(2)
            expect(flow).to_contain_text("api.files.read" if route.startswith("openai") else "Permission denied.")
            expect(flow.locator("a.exchange").last).to_have_attribute("href", "/trazas?id=fixture-trace&llamada=agent-get")
            assert (flow.inner_text().count("classifier-digest"), flow.inner_text().count("agent-digest")) == (2, 2)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.reload()
        expect(flow).to_contain_text("GET /v1/models")
        expect(flow.locator(".diagnostic")).to_have_count(2)
        assert len(reports) == 5
        print(lang, width, "Permisos · selección, resultados, mensajes e historial por ruta")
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
