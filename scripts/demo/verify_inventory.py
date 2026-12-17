"""Inventario y retirada de los recursos Verify de la serie por ID y propietario."""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request


class Verify:
    def __init__(self, state):
        self.state = state
        self.tenant = os.environ.get("VERIFY_TENANT", "").rstrip("/")
        if not re.fullmatch(r"https://[a-zA-Z0-9-]+\.verify\.ibm\.com", self.tenant):
            raise ValueError("Configura VERIFY_TENANT con el tenant HTTPS de IBM Verify")
        recorded = self.read("verify-registry/tenant")
        if recorded and self.tenant != recorded:
            raise ValueError("VERIFY_TENANT difiere del inventario privado")
        self.admin = os.environ["VERIFY_ADMIN_CLIENT_ID"]
        secret = os.environ["VERIFY_ADMIN_CLIENT_SECRET"]
        basic = base64.b64encode(f"{self.admin}:{secret}".encode()).decode()
        auth = self.call("/oauth2/token", "POST", basic="Basic "+basic, data=b"grant_type=client_credentials")
        self.header = "Bearer " + auth["access_token"]

    def read(self, name):
        p = self.state / name
        return p.read_text().strip() if p.exists() else ""

    def call(self, path, method="GET", basic=None, data=None, missing=False):
        media = "application/scim+json" if path.startswith("/v2.0/") else "application/json"
        req = urllib.request.Request(self.tenant + path, data=data, method=method, headers={
            "Authorization": basic or self.header, "Accept":media,
            "Content-Type":"application/x-www-form-urlencoded" if basic else media})
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                raw = res.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if missing and e.code == 404:
                return None
            raise ValueError(f"Verify devolvió HTTP {e.code} en {method} {path.split('?')[0]}") from None

    def inventory(self):
        apps = self.call("/v1.0/applications")
        listed = apps["_embedded"]["applications"]
        if len(listed) != apps["totalCount"]:
            raise ValueError("Inventario de aplicaciones paginado o incompleto")
        reg = self.read("tareas/identificador")
        lab = self.read("serie-lab/propietario")
        marker = "Serie de Vault · " + reg
        specs = [("oidc","verify-registry/oidc.id","Laboratorio Vault Agentic Serie"),
                 ("lab","serie-lab/app.id","Vault Agentic · cuaderno 06 · "+lab),
                 ("ciba","tareas/ciba.id","Vault Agentic · cuaderno 10 · "+reg)]
        specs += [("tarea-"+m, "tareas/"+m+".id",marker) for m in ("read","write","reveal")]
        specs += [("llm-"+m, "tareas/llm-"+m+".id",marker) for m in ("openai","claude","xai","openai-classifier","claude-classifier","xai-classifier")]
        targets = []
        for suffix, receipt, description in specs:
            name = "vault-agentic-serie-"+suffix
            hits = [a for a in listed if a["name"] == name]
            if len(hits)>1:
                raise ValueError("Nombre duplicado en Verify: "+name)
            if not hits:
                continue
            aid = hits[0]["_links"]["self"]["href"].rstrip("/").split("/")[-1]
            saved = self.read(receipt)
            # Los cuadernos antiguos de lab/CIBA guardaban clientId y marca, sin el ID de aplicación.
            credential = ""
            if suffix in ("lab","ciba") and not saved:
                private = self.read("laboratorio.json" if suffix=="lab" else "ciba.json")
                if private:
                    d = json.loads(private)
                    credential = (d["client"] if suffix=="lab" else d)["id"]
            if (saved != aid and (saved or not credential)) or (suffix=="lab" and not lab) or (suffix not in ("lab","oidc") and not reg):
                raise ValueError("Falta acreditar la propiedad de "+name)
            targets.append(("app",name,aid,description,credential))
        sts = self.call("/v1.0/sts/oauth/clients")
        if len(sts["clients"]) != sts["total"]:
            raise ValueError("Inventario de clientes STS incompleto")
        for kind,name,key in [("sts","vault-agentic-serie-sts","sts"),
                              ("group","vault-agentic-serie-writers","writers"),("group","vault-agentic-serie-supervisors","supervisors"),
                              ("user","alice","alice"),("user","bob","bob")]:
            ident = self.read("verify-registry/"+key+".id")
            if kind=="sts":
                found=[v["clientId"] for v in sts["clients"] if v["clientName"]==name]
            else:
                collection,attr=("Groups","displayName") if kind=="group" else ("Users","userName")
                query=urllib.parse.urlencode({"filter":f'{attr} eq "{name}"'})
                listing=self.call("/v2.0/"+collection+"?"+query)
                found=[v["id"] for v in listing["Resources"]]
                if listing["totalResults"]!=len(found):
                    raise ValueError("Inventario SCIM incompleto")
            if found and found!=[ident]:
                raise ValueError("Nombre sin ID de propiedad coincidente: "+name)
            if ident:
                targets.append((kind,name,ident,"",""))
        return [t for t in targets if self.validate(t)]

    @staticmethod
    def path(t):
        kind,_,ident,_,_ = t
        if not re.fullmatch(r"[a-zA-Z0-9_-]+",ident):
            raise ValueError("ID de Verify no válido")
        prefix = {"app":"/v1.0/applications/","sts":"/v1.0/sts/oauth/clients/","group":"/v2.0/Groups/","user":"/v2.0/Users/"}
        return prefix[kind] + ident

    def validate(self,t):
        kind,name,ident,description,credential = t
        obj = self.call(self.path(t),missing=True)
        if obj is None:
            return False
        if kind=="app":
            cid=obj["providers"]["oidc"]["properties"]["clientId"]
            ok=obj["name"]==name and obj["description"]==description and cid!=self.admin and (not credential or cid==credential)
        elif kind=="sts":
            ok=obj["clientName"]==name and obj["clientId"]==ident and ident!=self.admin
        elif kind=="group":
            members={m["value"] for m in obj.get("members",[])}
            owner=self.read("verify-registry/"+("alice.id" if name.endswith("writers") else "bob.id"))
            ok=obj["displayName"]==name and obj["id"]==ident and members.issubset({owner})
        else:
            ext="urn:ietf:params:scim:schemas:extension:ibm:2.0:User"
            ok=(obj["userName"]==name and obj["id"]==ident and obj[ext]["realm"]=="cloudIdentityRealm"
                and any(e.get("value")==name+"@example.invalid" for e in obj.get("emails",[])))
        if not ok:
            raise ValueError("La identidad actual difiere del inventario: "+name)
        return True

    def remove(self,targets):
        for t in targets:
            if not self.validate(t):
                continue
            path=self.path(t)
            self.call(path+("?notifyType=NONE" if t[0] in ("user","group") else ""), "DELETE",missing=True)
            for _ in range(5):
                if self.call(path,missing=True) is None:
                    break
                time.sleep(1)
            else:
                raise ValueError("Sigue presente en Verify: "+t[1])
            print("  Eliminado en Verify:", t[1],flush=True)
