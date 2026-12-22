"""Pruebas del despliegue. Se ejecutan con el Python privado del portal."""
import json
import os
import secrets
import sys
import time
from pathlib import Path
from uuid import uuid4

import pymysql
import requests

state = Path(os.environ["SERIE_DIR"])
sys.path.insert(0,str(state/"portal-runtime"))
from portal import auditoria, permisos

url = "https://127.0.0.1:28443/v1/"
ca = str(state/"vault.ca")
issuer = (state/"verify-registry/tenant").read_text().strip()+"/oauth2"
http = requests.Session()
http.trust_env=False


def require(value, message):
    if not value:
        raise RuntimeError(message)


def cfg(name):
    return json.loads((state/name).read_text())


def admin(method, path, body=None, namespace="serie"):
    r=http.request(method,url+path,json=body,headers={"X-Vault-Namespace":namespace,
                   "X-Vault-Token":cfg("cluster-keys.json")["root_token"]},verify=ca,timeout=10)
    r.raise_for_status()
    return r.json() if r.content else {}


def run(inference):
    for ns, profile in [("serie","serie-verify"),("serie-lab","serie-lab")]:
        p=admin("GET","sys/config/oauth-resource-server/"+profile,namespace=ns)["data"]
        require(p["issuer_id"]==issuer and p["actor_claim"]=="actor-token.sub" and
                p["optional_authorization_details"] is False and p["use_jwks"], "Perfil OAuth inesperado: "+ns)
    for name in ("alice","bob"):
        for mode in ("legacy","read","write","reveal"):
            model=permisos.identidades(name,state,url,ca,modo=mode)
            require(model["human"]["name"]=="serie-"+name and bool(model["ceiling"]["policies"]), "Intersección incompleta")
    ciba=cfg("ciba.json")
    profile=permisos.perfil("serie","validador",state,url,ca,modo="ciba",delegado=True)
    by_name={e["name"]:e for e in profile["entities"]}
    for name,external in [("serie-validador",ciba["validator"]),("serie-ciba",ciba["id"])]:
        require(any(a["issuer"]==issuer and a["external_id"]==external for a in by_name[name]["aliases"]),"Alias CIBA incorrecto")
    print("Vault · dos perfiles OAuth, ocho combinaciones de usuario/agente y los dos alias CIBA")
    routes=["kv/data/permitido","kv/data/restringido"]
    rar=[{"type":"vault:path_access","path":p,"capabilities":["read"]} for p in routes]
    agent=cfg("laboratorio.json")["client"]
    r=http.post(issuer+"/token",auth=(agent["id"],agent["secret"]),data={"grant_type":"client_credentials",
                "scope":"openid","authorization_details":json.dumps(rar)},timeout=20)
    r.raise_for_status()
    token=r.json()["access_token"]
    for path,expected in zip(routes,[200,403]):
        parent="00-"+uuid4().hex+"-"+secrets.token_hex(8)+"-01"
        start=round(time.time()*1000)
        r=http.get(url+path,headers={"X-Vault-Namespace":"serie-lab","X-Vault-Token":token,"traceparent":parent},
                   verify=ca,timeout=10)
        require(r.status_code==expected,f"Vault {path}: HTTP {r.status_code}, esperado {expected}")
        rid=r.json().get("request_id")
        for _ in range(12):
            audit=auditoria.consultar(parent,"serie-lab",path,rid,start)
            if audit["status"]=="found":
                break
            time.sleep(.5)
        require(audit["status"]=="found","Falta la pareja de eventos de auditoría para "+path)
        print(f"Verify → Vault · {path} · HTTP {expected} · auditoría correlacionada")
    for role in ["chatbot-readonly","chatbot-readwrite","serie-aprobacion"]:
        require(admin("GET","database/roles/"+role)["data"]["db_name"]=="chatbot-mysql","Conexión SQL inesperada")
    lease=admin("GET","database/creds/chatbot-readonly")
    try:
        cred=lease["data"]
        with pymysql.connect(host="127.0.0.1",port=23306,user=cred["username"],password=cred["password"],
                             database="scripting",connect_timeout=8) as db, db.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM energy_plans")
            require(cur.fetchone()[0]>=3,"Faltan tarifas")
    finally:
        admin("PUT","sys/leases/revoke",{"lease_id":lease["lease_id"],"sync":True})
    print("MySQL · lectura del catálogo con un lease de prueba y revocación")
    for path in ["transit/keys/lumen-applications","transform/role/lumen-dni","transform/role/lumen-iban"]:
        require(bool(admin("GET",path)["data"]),path)
    if inference and "model" in http.get("http://127.0.0.1:28088/health",timeout=3).json():
        from portal.modelos import opciones_openai
        model=http.get("http://127.0.0.1:28088/health",timeout=3).json()["model"]
        r=http.post("https://api.openai.com/v1/chat/completions",
                    headers={"Authorization":"Bearer "+cfg("openai-serie.json")["api_key"]},
                    json={"model":model,"messages":[{"role":"user","content":"Responde OK."}],
                          "max_completion_tokens":12, **opciones_openai(model)},timeout=35)
        require(r.status_code==200 and bool(r.json()["choices"][0]["message"].get("content")),f"OpenAI · HTTP {r.status_code}")
        print("OpenAI · inferencia directa con "+model)
    elif inference:
        from portal import frontier, trazas
        require(http.get("http://127.0.0.1:28088/health",timeout=3).json().get("routes")==list(frontier.ROUTES),
                "El portal desplegado no tiene las cinco rutas")
        failed = []
        for route in frontier.ROUTES:
            # Cada fase del chat tiene su propia identidad. Si falla cualquiera, el turno se interrumpe.
            for stage, label in (("classifier", "clasificador"), ("agent", "agente")):
                marker = trazas.stage.set(stage)
                try:
                    with frontier.model_for(state, route) as model:
                        require(model.invoke("Responde OK.").text.strip(), "Respuesta vacía")
                    print(route, "·", label, "· inferencia correcta")
                except Exception:
                    failed.append(route + " (" + label + ")")
                finally:
                    trazas.stage.reset(marker)
        require(not failed, "Falló la inferencia en " + ", ".join(failed))
    print("CIBA · configuración comprobada. La confirmación humana se prueba desde Laboratorio.")


if __name__=="__main__":
    try:
        run("--inference" in sys.argv[1:])
    except Exception as e:
        print(f"Verificación interrumpida: {e}",file=sys.stderr)
        sys.exit(1)
