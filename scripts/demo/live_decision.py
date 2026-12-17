"""One real xAI chat turn in an isolated Alice session, then inspect the Vault decision."""
import asyncio
import json
import os
import re
from getpass import getpass
from pathlib import Path

root = Path(__file__).resolve().parents[2]
serie = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie"
book = json.loads((root/"05-portal-lumen.ipynb").read_text())
# Reuse the guarded Verify login supplied by notebook 05, retaining the browser page for UI checks.
login = next("".join(c["source"]) for c in book["cells"] if "async def sesion_portal(" in "".join(c["source"]))
exec(login.replace("yield contexto.request", "yield contexto.request, pagina"))


async def run():
    async with sesion_portal("alice") as (api, page):
        await peticion(api,"/api/chat/message", dict(text="Hola",route="xai-dynamic"))
        tid=(await peticion(api,"/api/traces"))["traces"][0]["traceId"]
        trace=await peticion(api,"/api/traces/"+tid)
        step=next((c for c in trace["calls"] if c.get("vault_path")=="xai/creds/lumen"), None)
        assert step, "El portal ha reutilizado la clave de xAI. Espera cinco minutos y repite la prueba."
        assert step["http_status"]==200 and step["workload"]=="serie-llm-xai"
        path="/api/traces/"+tid+"/steps/"+step["id"]
        decision=await peticion(api,path+"/intersection")
        evidence=await peticion(api,path+"/evidence")
        assert [x["key"] for x in decision["layers"]]==["agent","rar"]
        assert evidence["tokens"][0]["claims"]["authorization_details"][0]["path"]=="xai/creds/lumen"
        print("HTTP",step["http_status"],"ACL ∩ RAR",decision["computed"],"profile",bool(evidence.get("profile")))
        await page.goto(portal+"/trazas?id="+tid+"&llamada="+step["id"])
        await page.locator(".tf-detail .tf-layers").wait_for(timeout=15000)
        await page.locator(".tf-detail a").filter(has_text="Cómo decide Vault").click()
        await page.locator(".vd-figure").wait_for(timeout=15000)
        dialog = await page.locator("dialog.vd").inner_text()
        assert "serie-llm-xai" in dialog and "xai/creds/lumen" in dialog
        print("Chrome · lóbulos, diálogo, identidad y ruta visibles")
        if evidence.get("profile"):
            assert evidence["profile"]["registration"]["display_name"]=="serie-llm-xai"
            assert decision["computed"] is True and decision["agrees"] is True

if __name__=="__main__":
    asyncio.run(run())
