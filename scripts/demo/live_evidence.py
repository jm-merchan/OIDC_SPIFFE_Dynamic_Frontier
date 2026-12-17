"""Two real chat turns per selected route: issuance evidence first, then credential reuse."""
import asyncio
import json
import sys
from live_decision import sesion_portal, peticion, portal, serie


async def run(routes):
    async with sesion_portal("alice") as (api, page):
        page.set_default_timeout(12000)
        models = (await peticion(api, "/api/chat"))["models"]
        for route in routes or models:
            assert route in models, route
            await peticion(api, "/api/chat/message", dict(text="¿Qué tarifas ofrece Lumen?", route=route))
            tid = (await peticion(api, "/api/traces"))["traces"][0]["traceId"]
            path = "/api/traces/" + tid
            calls = (await peticion(api, path))["calls"]
            xai = route == "xai-dynamic"
            size = 3 if xai else 5
            assert not any(c.get("issued_trace") for c in calls), (
                route + " · el portal conserva una credencial anterior. Espera a que caduque o reinícialo.")
            assert len(calls) >= size*2, route
            assert any(c["target"]=="mysql" for c in calls)
            assert all(c["phase"]=="consultar_planes" for c in calls[size*2:])
            for offset,phase in ((0,"classifier"), (size,"agent")):
                batch = calls[offset:offset+size]
                assert all(c["phase"] == phase for c in batch)
                assert batch[-1]["provider_request_id"]
                assert batch[-1]["token_hash"] == batch[-2]["token_hash"]
                assert batch[1]["request_id"]
                assert batch[-1]["entity_id"]
                if xai:
                    assert batch[-1]["api_key_id"]
                decision = await peticion(api, path+"/steps/"+batch[1]["id"]+"/intersection")
                assert decision["observed"] and decision["computed"]
                if route.endswith("-spiffe"):
                    assert batch[1]["audience"] in decision["condition"]
                else:
                    assert decision["agrees"]
                captures = []
                for call in batch:
                    assert call.get("has_evidence") and call["http_status"] == 200, call["title"]
                    cap = await peticion(api,path+"/steps/"+call["id"]+"/evidence")
                    assert cap["http"]["response"]["status"] == 200
                    captures.append(cap)
                roles = {row["role"] for row in captures[-1]["messages"]}
                assert {"user","system","tool_call"} <= roles, roles
                assert "messages" not in batch[-1]
                assert captures[0]["tokens"][0]["steps"] == [offset+2]
                assert captures[-1]["tokens"][0]["steps"] == [offset+size-1]
                if not xai:
                    token = captures[3]["tokens"][0]
                    assert token["steps"] == [offset+2]
                    assert token["claims"]["iss"].endswith(("/serie/spiffe","/serie/identity/oidc"))
                    assert token["header"]["kid"] in [key["kid"] for key in captures[2]["http"]["response"]["body"]["keys"]]
                    assert not captures[2]["audit_available"]
            for key in ("agent_name","entity_id","token_hash","provider_request_id","api_key_id" if xai else "service_account"):
                assert calls[size-1][key] != calls[2*size-1][key],key
            for _ in range(25):
                link = (await peticion(api,path)).get("langsmith",{})
                if link.get("status") != "pending":
                    break
                await asyncio.sleep(.4)
            if link:
                from uuid import UUID
                assert link["status"]=="sent" and str(UUID(tid)) in link["url"],link.get("status")
                print(route,tid,"LangSmith OK",flush=True)
            await page.goto(portal + "/trazas?id=" + tid + "&llamada=" + calls[2*size-1]["id"])
            await page.get_by_role("button", name="Mensajes del LLM", exact=True).first.click()
            await page.locator(".llm-messages [data-role=tool_call]").filter(has_text="consultar_planes").wait_for()
            await page.locator(".llm-messages [data-role=system]").wait_for()
            step = calls[1 if xai else 3]
            await page.goto(portal + "/trazas?id=" + tid + "&llamada=" + step["id"])
            await page.locator(".tf-detail button[aria-expanded]").filter(has_text="Inspeccionar evidencia").click()
            inspector = page.locator(".tf-inspector")
            await inspector.locator(".sections button").nth(2).click()
            await inspector.get_by_text("Misma huella en la traza", exact=False).wait_for()
            if link:
                anchor = page.locator("a[href*='smith.langchain.com']").first
                assert await anchor.get_attribute("href") == link["url"]
            if link:
                await page.goto(portal + "/trazas")
                row = page.locator(".history-operation").first
                title = await row.locator("div > a:not(.btn)").first.bounding_box()
                button = await row.locator(".btn").bounding_box()
                assert button["x"] >= title["x"] + title["width"] + 20 or button["y"] >= title["y"] + title["height"] + 10
            if json.loads((serie/"frontier.json").read_text()).get("reuse", True):
                await peticion(api, "/api/chat/message", dict(text="¿Qué tarifas ofrece Lumen?", route=route))
                again = (await peticion(api, "/api/traces"))["traces"][0]["traceId"]
                second = (await peticion(api, "/api/traces/" + again))["calls"]
                assert again != tid and [c["phase"] for c in second[:2]] == ["classifier", "agent"], route
                assert not any(c["phase"] in ("classifier", "agent") for c in second[2:])
                for now, before in zip(second[:2], (calls[size-1], calls[2*size-1])):
                    assert now["step_kind"] == "Inferencia" and now["issued_trace"] == tid
                    assert all(now[k] == before[k] for k in ("token_hash", "agent_name", "entity_id"))
                    assert now["provider_request_id"] != before["provider_request_id"]
                spent = [(await peticion(api, "/api/traces/" + x))["duration_ms"] for x in (tid, again)]
                print(route, "reutilización OK ·", *spent, "ms", flush=True)
            print(route, len(calls), "pasos con evidencia · huellas y panel de Chrome OK", flush=True)


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1:]))
