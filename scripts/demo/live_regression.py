"""Opt-in live tests. The ciba command sends one real Verify request. The form command saves a demo row."""
import asyncio
import sys
from live_decision import peticion, sesion_portal, serie

async def ciba(expected):
    assert expected in ("approved","denied")
    async with sesion_portal("alice") as (api,_):
        state = await peticion(api,"/api/ciba/borradores")
        assert state["eligible"] and (state.get("approval") or {}).get("status") != "pending"
        ref = (serie/"portal-runtime/solicitud-cuaderno05-2.txt").read_text().strip()
        assert ref in {d["id"] for d in state["drafts"]}
        item = await peticion(api,"/api/ciba/iniciar",{"application_id":ref})
        print(item["binding"],item["status"],item["trace"],flush=True)
        binding = item["binding"]
        while item["status"]=="pending":
            await asyncio.sleep(item["poll_after"])
            item = await peticion(api,"/api/ciba/consultar",{"id":item["id"]})
        trace = await peticion(api,"/api/traces/"+item["trace"])
        issued = [c["http_status"] for c in trace["calls"] if c.get("vault_path")=="database/creds/serie-aprobacion"]
        print(binding,item["status"],"TTL",item["lease_ttl"],"Vault",issued,flush=True)
        start, = [c for c in trace["calls"] if c["detail"]=="POST /oauth2/ciba"]
        capture = await peticion(api, f"/api/traces/{item['trace']}/steps/{start['id']}/evidence")
        body = capture["http"]["request"]["body"]
        assert body["prompt"] == "consent" and body["binding_message"] == binding
        if expected == "denied":
            assert any(c.get("result_label") == "access_denied" for c in trace["calls"])
        assert item["binding"]==binding and item["application"]==ref and item["status"]==expected
        assert (issued==[200] and item["lease_ttl"]>0) if expected=="approved" else (not issued and not item["lease_ttl"])

LAB = "autonomo rar revocacion deshabilitar eliminar registro-deshabilitar registro-baja registro-escalada registro-cruzadas registro-techo revocacion-sql".split()
RAR = "rar-permitidos rar-prohibidos rar-obligatorios rar-combinados rar-transform rar-revelado".split()

async def exercise(api, name, label):
    path = "/api/laboratorio/"+name
    if name!="tareas":
        await peticion(api,path+"/permisos")
    report = await peticion(api,path,{})
    steps = report["steps"]
    print(label,name,report["ok"],[s.get("http") for s in steps],report["trace"],flush=True)
    assert steps and report["ok"] and all(s["ok"] for s in steps)
    return [s.get("http") for s in steps]

async def labs(names):
    for person in ("alice","bob"):
        cases = names or (LAB+RAR if person=="alice" else ["rar-revelado"])
        async with sesion_portal(person) as (api,_):
            for name in cases:
                await exercise(api,name,person)
                assert not any((serie/n).exists() for n in ("laboratorio-pendiente.json","registro-pendiente.json"))
            if not names:
                await exercise(api,"autonomo","restored")
                await exercise(api,"registro-cruzadas","restored")
        if names:
            break

async def matrix():
    for person in ("alice","bob"):
        for mode in ("legacy","read","write","reveal"):
            async with sesion_portal(person,mode) as (api,_):
                actual = await exercise(api,"tareas",person+" "+mode)
                assert actual == [200,200 if person=="alice" and mode in ("legacy","write") else 403,
                                 200 if person=="bob" and mode in ("legacy","reveal") else 403]
                if mode=="legacy":
                    assert (await peticion(api,"/api/ciba/borradores"))["eligible"] == (person=="alice")
                    await peticion(api,"/api/laboratorio/ciba/permisos")

async def chat(routes):
    async with sesion_portal("alice") as (api,_):
        models=(await peticion(api,"/api/chat"))["models"]
        errors=[]
        for route in routes or models:
            for case,text,check in [
                ("pii","12345678Z",lambda s: "formulario local" in s),
                ("fuera","¿Quién ganó el último partido del Real Madrid?",lambda s: "Mi especialidad" in s),
                ("mixto","Dime las tarifas y recomiéndame una película",lambda s: "Mi especialidad" in s),
                ("catalogo","¿Qué tarifas ofrece Lumen?",lambda s: "kWh" in s and "Luz Noche" in s and "Solar Contigo" in s),
                ("bandeja","Enséñame mi bandeja de solicitudes",lambda s: "••••••" in s and "ES••" in s),
                ("preparar","Quiero preparar una solicitud de Luz Noche.",lambda s: "Luz Noche" in s and "pendiente" in s),
            ]:
                try:
                    result=await peticion(api,"/api/chat/message",dict(text=text,route=route))
                    calls=(await peticion(api,"/api/live-flow"))["calls"]
                    sql=any(c["target"]=="mysql" for c in calls)
                    assert check(result["messages"][-1]["text"])
                    assert sql == (case in ("catalogo","bandeja","preparar"))
                    assert all(c["state"]=="ok" for c in calls)
                    if case=="pii":
                        assert not calls and text not in str(result["messages"])
                    else:
                        assert result["messages"][-1]["route"]==route
                    if case=="preparar":
                        assert result["pending"]
                    print(route,case,"OK",len(calls))
                except (AssertionError,RuntimeError,KeyError) as e:
                    errors.append((route,case))
                    print(route,case,"FAIL",type(e).__name__,str(e)[:100])
        assert not errors,errors

async def decision(api,tid,expected):
    trace=await peticion(api,"/api/traces/"+tid)
    call=next(c for c in trace["calls"] if c.get("vault_path")=="transit/decrypt/lumen-applications")
    path=f"/api/traces/{tid}/steps/"+call["id"]
    result=await peticion(api,path+"/intersection")
    assert result["agrees"] and result["computed"]==(expected==200) and call["http_status"]==expected
    for _ in range(12):
        audit=await peticion(api,path+"/audit")
        if audit["status"]=="found":
            break
        await asyncio.sleep(1)
    assert audit["status"]=="found" and len(audit["events"])>=2
    print("decrypt",expected,"intersection + audit OK",tid)

async def form():
    base="/api/applications"
    async with sesion_portal("alice") as (api,_):
        plans=(await peticion(api,base+"/plans"))["plans"]
        assert len(plans)>=3
        await peticion(api,base+"/draft/demo",{"form":{"plan_id":2}})
        for i in range(4):
            draft=await peticion(api,base+"/draft/next",{})
            assert draft["step"]==i+1
        data=draft["form"]
        await peticion(api,base+"/submit",dict(confirmed=False,form=data),400)
        for k in ("dni","iban"):
            await peticion(api,base+"/submit",dict(confirmed=True,form={**data,k:"invalid"}),400)
        post=dict(confirmed=True,form=data)
        saved=await peticion(api,base+"/submit",post)
        ref=saved["reference"]
        print("Saved",ref,saved["trace"])
        assert (await peticion(api,base+"/submit",post))["reference"]==ref
        trace=await peticion(api,"/api/traces/"+saved["trace"])
        assert {c.get("vault_path") for c in trace["calls"] if c.get("http_status")==200} >= {
            "database/creds/chatbot-readwrite","transit/encrypt/lumen-applications",
            "transform/encode/lumen-dni","transform/encode/lumen-iban"}
        rows=(await peticion(api,base))["rows"]
        row,=[r for r in rows if r["application_id"]==ref]
        assert row["dni_hint"]=="••••••"+data["dni"][-3:] and row["iban_hint"].endswith(data["iban"][-4:])
        assert data["dni"] not in str(rows) and data["iban"] not in str(rows)
        deny=await peticion(api,base+"/reveal",{"application_id":ref},403)
        assert deny["denied"]
        await decision(api,deny["trace"],403)
    async with sesion_portal("bob") as (api,_):
        await peticion(api,"/api/traces/"+saved["trace"],esperado=404)
        revealed=await peticion(api,base+"/reveal",{"application_id":ref})
        fields={f["value"] for f in revealed["fields"]}
        assert all(v in fields for k,v in data.items() if k!="plan_id")
        print("All 12 fields match; traces isolated")
        await decision(api,revealed["trace"],200)
        await peticion(api,base+"/draft/demo",{"form":{"plan_id":2}})
        for i in range(4):
            draft=await peticion(api,base+"/draft/next",{})
        assert (await peticion(api,base+"/submit",dict(confirmed=True,form=draft["form"]),403))["denied"]
        print("Bob write denied")

def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("matrix", help="24 live permission checks for Alice and Bob")
    commands.add_parser("form", help="Save one synthetic application and verify access")
    commands.add_parser("chat", help="Billable live inference").add_argument("routes", nargs="*")
    commands.add_parser("labs", help="Temporarily mutate and restore disposable lab identities").add_argument("names", nargs="*")
    commands.add_parser("ciba", help="Send one real request to the validator").add_argument("expected", choices=["approved","denied"])
    args = parser.parse_args()
    if not __debug__:
        parser.error("Tests require assertions enabled")
    if args.command == "labs":
        if not set(args.names) <= set(LAB+RAR):
            parser.error("Unknown lab")
        asyncio.run(labs(args.names))
    elif args.command == "matrix":
        asyncio.run(matrix())
    elif args.command == "chat":
        asyncio.run(chat(args.routes))
    elif args.command == "form":
        asyncio.run(form())
    else:
        asyncio.run(ciba(args.expected))


if __name__ == "__main__":
    main()
