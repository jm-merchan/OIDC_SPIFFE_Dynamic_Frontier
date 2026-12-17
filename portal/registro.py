"""Pruebas de Agent Registry en serie-lab. Los JWT y los leases pertenecen a una ejecución."""
import json
import math
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from uuid import UUID

import jwt
import pymysql
import requests

from . import evidencia, laboratorio as lab, permisos, servicios as svc, trazas
from .idioma import t

ESCENARIOS = {
    "registro-deshabilitar": "Desactivar el agente delegado",
    "registro-baja": "Agente sin registro",
    "registro-escalada": "Escalada entre agentes",
    "registro-cruzadas": "Identidades cruzadas",
    "registro-techo": "Cambiar el techo con una sesión abierta",
    "revocacion-sql": "Revocación de JWT y leases SQL",
}
LECTOR = "serie-lab-lector"
LECTURA, MINIMO, PERSONA = "serie-lab-lectura", "serie-lab-sin-datos", "serie-lab-persona"
ENTIDAD = "identity/entity/name/" + LECTOR
REGISTRO = "agent-registry/registration/display-name/" + LECTOR
MONTAR = "agent-registry/register"
LOGIN = "auth/serie-registro-operador/login"
PENDIENTE = svc.serie / "registro-pendiente.json"
OBO = {"human": "applied", "ceiling": "applied", "agent": "unused", "rar": "applied"}
MUTACIONES = {
    "registro-deshabilitar": [("POST", ENTIDAD)],
    "registro-baja": [("DELETE", REGISTRO), ("POST", MONTAR)],
    "registro-techo": [("POST", MONTAR)],
    "revocacion-sql": [("POST", "auth/token/revoke-oauth"), ("POST", "sys/leases/lookup"), ("POST", "sys/leases/revoke")],
}
CONDICION = {
    "registro-deshabilitar": "La entidad del lector estaba deshabilitada al presentar este JWT.",
    "registro-baja": "El lector conservaba su entidad, pero carecía de registro al presentar este JWT.",
    "registro-techo": "El registro solo incluía serie-lab-sin-datos al presentar este JWT.",
}

def rar(ruta):
    return [svc.permiso(ruta, "read")]


def validar_registro(datos, entidad):
    if (datos.get("display_name") != LECTOR or str(UUID(datos["entity_id"])) != entidad["id"]
            or entidad["name"] != LECTOR or entidad.get("policies") or entidad.get("group_ids")
            or datos.get("ceiling_policies") != [LECTURA] or datos.get("no_default_ceiling_policy") is not True
            or datos.get("optional_authorization_details") is not False):
        raise lab.ErrorLaboratorio("El registro no corresponde al lector aislado del cuaderno 07.")
    campos = ("display_name", "entity_id", "ceiling_policies", "no_default_ceiling_policy", "optional_authorization_details")
    return {k: datos[k] for k in campos}


class Prueba(lab.Ejercicio):
    def __init__(self, http, persona):
        super().__init__(http)
        self.persona = persona

    def operador_token(self):
        if self.operador is None:
            datos = json.loads((svc.serie / "registro-operador.json").read_text())
            r = self.vault("POST", LOGIN, datos=datos, titulo="Autenticar el operador del registro")
            r.raise_for_status()
            self.operador = r.json()["auth"]["client_token"]
        return self.operador

    def obo(self, ruta=svc.RO, titulo="Delegación OBO inicial"):
        d = svc.delegar(self.persona, rar(ruta), origen="reader", titulo=titulo)
        if d.estado_rar != "recorded" or d.rar != rar(ruta):
            raise lab.ErrorLaboratorio("La delegación no corresponde al lector, la persona y la ruta solicitada.")
        return d.token

    def solo(self, ruta, lector=False):
        cliente = svc.oidc if lector else self.cliente
        datos = {"scope": "openid", "grant_type": "client_credentials", "authorization_details": json.dumps(rar(ruta))}
        token = svc.token_verify(cliente, datos, origen="reader" if lector else "agent",
                                 titulo="Solicitar el JWT del lector sin persona" if lector else "Solicitar el JWT autónomo")
        c = jwt.decode(token, options={"verify_signature": False})
        if c.get("iss") != svc.issuer or c.get("sub") != cliente["id"] or c.get("actor-token") or c.get("authorization_details") != rar(ruta):
            raise lab.ErrorLaboratorio("El JWT autónomo no coincide con la petición.")
        return token

    def leer(self, titulo, token, esperado, ruta=svc.RO, modo="obo", origen="reader", estado=None):
        claims = jwt.decode(token, options={"verify_signature": False})
        if claims["exp"] <= time.time():
            raise lab.ErrorLaboratorio("El JWT de la prueba ha caducado.")
        return self.registrar(titulo, "GET", ruta, token, esperado, origen=origen, layer_mode=modo,
                              layers=OBO if modo == "obo" else lab.CAPAS, rar_status="recorded",
                              rar=evidencia.rar(claims["authorization_details"]), registry_state=estado,
                              condition=CONDICION.get(estado), parameter_names=[])

    def admin(self, titulo, metodo, ruta, datos=None):
        r = self.vault(metodo, ruta, self.operador_token(), datos, titulo=titulo)
        r.raise_for_status()
        return r.json().get("data") if r.content else None

    def restaurar(self):
        guardado = json.loads(PENDIENTE.read_text())
        ent = self.admin("Comprobar el lector que se restaura", "GET", ENTIDAD)
        body = validar_registro(guardado, ent)
        if ent["disabled"]:
            self.admin("Reactivar el agente delegado", "POST", ENTIDAD, {"disabled": False})
        r = self.vault("GET", REGISTRO, self.operador_token(), titulo="Comprobar el registro del lector")
        falta = r.status_code == 404 or (r.status_code == 400 and "agent with provided display_name does not exist" in r.json().get("errors", []))
        if not falta:
            r.raise_for_status()
            actual = r.json()["data"]
            if actual["entity_id"] != body["entity_id"] or actual["ceiling_policies"] not in ([LECTURA], [MINIMO]):
                raise lab.ErrorLaboratorio("El registro cambió fuera del ejercicio.")
        if falta or actual["ceiling_policies"] != body["ceiling_policies"]:
            self.admin("Restaurar el registro y su techo", "POST", MONTAR, body)
        confirmado = self.admin("Verificar el registro restaurado", "GET", REGISTRO)
        activo = self.admin("Verificar la entidad restaurada", "GET", ENTIDAD)
        if activo["disabled"] or validar_registro(confirmado, activo) != body:
            raise lab.ErrorLaboratorio("Vault aún no confirma la restauración del lector.")
        PENDIENTE.unlink()

    def cambio(self, escenario):
        entidad = self.admin("Comprobar la entidad del lector", "GET", ENTIDAD)
        datos = self.admin("Leer el registro del lector", "GET", REGISTRO)
        body = validar_registro(datos, entidad)
        if entidad["disabled"] or datos.get("description"):
            raise lab.ErrorLaboratorio("El lector no está en el estado inicial del cuaderno 07.")
        token = self.obo()
        if self.leer("Leer con el registro inicial", token, 200).status_code != 200:
            return
        with tempfile.NamedTemporaryFile(mode="w", dir=PENDIENTE.parent, delete=False) as f:
            json.dump(body, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, PENDIENTE)
        try:
            if escenario == "registro-deshabilitar":
                self.admin("Desactivar la entidad del lector", "POST", ENTIDAD, {"disabled": True})
            elif escenario == "registro-baja":
                self.admin("Dar de baja el registro del lector", "DELETE", REGISTRO)
            else:
                self.admin("Recortar el techo del lector", "POST", MONTAR, {**body,"ceiling_policies":[MINIMO]})
            rechazo = 400 if escenario == "registro-baja" else 403
            self.leer("Presentar el mismo JWT tras el cambio", token, rechazo, estado=escenario)
            nuevo = self.obo(titulo="Solicitar otra delegación durante el cambio")
            self.leer("Presentar el nuevo JWT durante el cambio", nuevo, rechazo, estado=escenario)
        finally:
            self.restaurar()
        self.leer("Presentar el primer JWT tras restaurar el lector", token, 200)

    def escalada(self):
        inicial = self.obo()
        self.leer("Control con la ruta de lectura", inicial, 200)
        self.leer("Presentar el JWT de lectura en la ruta de escritura", inicial, 403, svc.RW)
        amplio = self.obo(svc.RW, "Pedir una delegación para la ruta de escritura")
        self.leer("Solicitar la credencial de escritura con su RAR", amplio, 403, svc.RW)

    def cruzadas(self):
        self.leer("Agente autónomo ante la ruta delegada", self.solo(svc.RO), 403, modo="agent", origen="agent")
        self.leer("Lector sin persona ante la ruta delegada", self.solo(svc.RO, lector=True), 403, modo="agent")
        self.leer("Control autónomo en su propio KV", self.solo(lab.PERMITIDO), 200, lab.PERMITIDO, "agent", "agent")
        self.leer("Control delegado con persona y lector", self.obo(), 200)

    def sql(self, credencial, etiqueta, permite):
        """Nueva conexión en cada comprobación. Solo un rechazo de autenticación demuestra la baja."""
        titulo = ("Comprobar el acceso SQL de " if permite else "Comprobar el rechazo SQL de ") + etiqueta
        with trazas.paso("mysql", titulo, "SELECT 1", origen="reader", protocol="mysql") as paso:
            codigo = None
            try:
                with pymysql.connect(host="127.0.0.1", port=23306, user=credencial["data"]["username"],
                                     password=credencial["data"]["password"], connect_timeout=3,
                                     read_timeout=4, write_timeout=4) as conexion:
                    with conexion.cursor() as cur:
                        cur.execute("SELECT 1")
                        aceptada = cur.fetchone() == (1,)
            except pymysql.OperationalError as exc:
                if exc.args[0] not in (1045, 3118):
                    raise lab.ErrorLaboratorio("MySQL no pudo atender la comprobación.") from None
                codigo, aceptada = exc.args[0], False
            recibido = "SQL OK" if aceptada else f"MySQL {codigo}"
            paso.update(result_label=recibido, rejected=not aceptada, unexpected=aceptada != permite,
                        captura={"sql":{"statement":"SELECT 1","executed":codigo is None,"accepted":aceptada,
                                        "error_code":codigo, "credential_ref":etiqueta,
                                        "lease_ref":"sha256:"+evidencia.huella(credencial["lease_id"])},"tokens":[]})
            self.pasos.append(dict(operation=titulo, protocol="mysql", expected_label="SQL OK" if permite else "MySQL 1045/3118",
                                   received_label=recibido, http=None, expected=None, ok=aceptada == permite, step_id=paso.get("step_id")))
            return aceptada

    def revocar_sql(self):
        tokens = [self.obo(titulo="Delegación OBO para " + k) for k in ("A","B")]
        claims = [jwt.decode(tok, options={"verify_signature":False}) for tok in tokens]
        if (not all(c.get("iss") == svc.issuer and c.get("jti") and c["exp"] > time.time()+30 for c in claims)
                or claims[0]["jti"] == claims[1]["jti"]):
            raise lab.ErrorLaboratorio("La prueba requiere dos JWT vigentes y distintos.")
        leases = []
        originales = []
        plazos = []

        def credencial(r):
            r.raise_for_status()
            datos = r.json()
            if (not re.fullmatch(re.escape(svc.RO)+r"/[\w.-]+", datos.get("lease_id",""))
                    or not datos["data"].get("password") or not datos["data"].get("username")):
                raise lab.ErrorLaboratorio("Vault no devolvió una credencial propia de la prueba.")
            leases.append(datos["lease_id"])
            return datos

        def lookup(cred, titulo, activo):
            codigo = 200 if activo else 400
            r = self.registrar(titulo, "POST", "sys/leases/lookup", self.operador_token(), codigo, {"lease_id":cred["lease_id"]})
            body = r.json()
            ok = (r.status_code == 200 and body.get("data",{}).get("id") == cred["lease_id"]
                  and body["data"].get("ttl",0) > 0) if activo else (
                  r.status_code in (400,404) and any(e in ("invalid lease", "lease not found") for e in body.get("errors",[])))
            self.pasos[-1]["ok"] = ok
            return ok

        try:
            for k, token in zip(("A","B"),tokens):
                inicio = time.monotonic()
                cred = credencial(self.leer("Emitir la credencial SQL " + k, token, 200))
                originales.append(cred)
                plazos.append(inicio+cred["lease_duration"]-1)
                if not lookup(cred,"Comprobar el lease inicial " + k,True) or not self.sql(cred,k,True):
                    return
            if min(plazos)-time.monotonic() < 15:
                raise lab.ErrorLaboratorio("El TTL restante no permite atribuir el resultado a la revocación.")
            a = claims[0]
            self.registrar("Revocar sólo el token A", "POST","auth/token/revoke-oauth",self.operador_token(),200,
                           {"issuer":svc.issuer,"unique_id":a["jti"],"exp":math.ceil(a["exp"]-time.time())+15}).raise_for_status()
            self.leer("Volver a leer con A antes de su caducidad",tokens[0],403)
            credencial(self.leer("Volver a leer con el token B de control",tokens[1],200))
            # Revocar un JWT en Vault puede dejar la revocación de sus leases en cola.
            for intento in range(12):
                r = self.vault("POST","sys/leases/lookup",self.operador_token(),{"lease_id":originales[0]["lease_id"]},
                               titulo="Esperar la retirada del lease A")
                if r.status_code in (400,404) or time.monotonic() >= min(plazos):
                    break
                r.raise_for_status()
                time.sleep(.25)
            lookup(originales[0],"Comprobar la retirada del lease A",False)
            lookup(originales[1],"Comprobar que el lease B sigue activo",True)
            self.sql(originales[0],"A",False)
            self.sql(originales[1],"B",True)
            if time.monotonic() >= min(plazos) or min(c["exp"] for c in claims) <= time.time():
                raise lab.ErrorLaboratorio("La credencial caducó durante la comprobación.")
        finally:
            # Vault trata revoke sobre un lease ya retirado como idempotente.
            for lease in leases:
                self.admin("Limpiar el lease de la prueba","POST","sys/leases/revoke",{"lease_id":lease,"sync":True})


def ejecutar(escenario, persona):
    with lab.exclusivo(), requests.Session() as http:
        http.trust_env = False
        prueba = Prueba(http, persona)
        if PENDIENTE.exists():
            prueba.restaurar()
        if escenario in CONDICION:
            prueba.cambio(escenario)
        elif escenario == "registro-escalada":
            prueba.escalada()
        elif escenario == "registro-cruzadas":
            prueba.cruzadas()
        elif escenario == "revocacion-sql":
            prueba.revocar_sql()
        else:
            raise ValueError("Ejercicio desconocido.")
        return {"steps":prueba.pasos,"ok":bool(prueba.pasos) and all(f["ok"] for f in prueba.pasos)}


def politicas(escenario, persona, llamada=None):
    if persona.nombre not in ("alice","bob"):
        raise ValueError("Identidad ajena al laboratorio.")
    with permisos.lector("serie-lab", svc.serie, svc.vault_url, svc.ca) as leer:
        def principal(entidad, acl):
            return dict(name=entidad,policy=acl or "",hcl=leer("sys/policies/acl/"+acl)["policy"] if acl else "")
        def variante(ruta):
            return dict(id=ruta,label=ruta,rar=rar(ruta))
        usuario = leer("identity/entity/name/serie-lab-"+persona.nombre)
        lector = leer(ENTIDAD)
        if (usuario.get("policies") != [PERSONA] or usuario.get("group_ids")
                or lector.get("policies") or lector.get("group_ids") or lector["name"] != LECTOR):
            raise lab.ErrorLaboratorio("Los permisos del laboratorio han cambiado.")
        humano = principal(usuario["name"], PERSONA)
        if llamada is None:
            validar_registro(leer(REGISTRO), lector)
        techo = principal(LECTOR, LECTURA)
        propio = principal(LECTOR,None)
        vistas = []
        def contexto(id, label, mode, principal_agente, rutas, ceiling=None):
            return dict(id=id,label=t(label),mode=mode,human=humano if mode=="obo" else None,
                        agent=principal_agente,ceiling=ceiling,variants=[variante(r) for r in rutas])
        vistas.append(contexto("obo","Delegación con persona","obo",propio,[svc.RO,svc.RW] if escenario=="registro-escalada" else [svc.RO],techo))
        if escenario=="registro-techo" or (llamada or {}).get("registry_state")=="registro-techo":
            vistas.append(contexto("recorte","Durante el recorte del techo","obo",propio,[svc.RO],principal(LECTOR,MINIMO)))
        if escenario=="registro-cruzadas":
            ent = leer("identity/entity/name/"+lab.NOMBRE)
            if ent.get("policies") != [lab.NOMBRE] or ent.get("group_ids"):
                raise lab.ErrorLaboratorio("La ACL del agente autónomo ha cambiado.")
            vistas.extend([contexto("autonomo","Agente autónomo","agent",principal(lab.NOMBRE, lab.NOMBRE),[svc.RO,lab.PERMITIDO]),
                          contexto("sin-persona","Lector sin persona","agent",propio,[svc.RO])])
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if llamada is not None:
            v = vistas[0]
            if llamada.get("layer_mode") == "agent":
                v = next(x for x in vistas if x["id"] == ("autonomo" if llamada["source"]=="agent" else "sin-persona"))
            elif llamada.get("registry_state") == "registro-techo":
                v = next(x for x in vistas if x["id"]=="recorte")
            def capa(p):
                return {"name":p["name"],"message":"","policies":[{"name":p["policy"],"hcl":p["hcl"],
                        "source":p["name"],"available":permisos.reglas(p["hcl"]) is not None,"rules":permisos.reglas(p["hcl"]) or []}] if p["policy"] else []}
            return {**{k:capa(v[k]) for k in ("human","agent","ceiling") if v[k]}, "checked_at":ahora}
        operador = None
        if escenario in MUTACIONES:
            rol = leer("auth/serie-registro-operador/role/operador")
            if rol["token_policies"] != ["serie-registro-operador"] or not rol.get("token_no_default_policy"):
                raise lab.ErrorLaboratorio("El AppRole no corresponde al cuaderno 07.")
            operador = principal("operador","serie-registro-operador")
            rutas = MUTACIONES[escenario] if escenario=="revocacion-sql" else [("GET",ENTIDAD),("GET",REGISTRO),*MUTACIONES[escenario]]
            operador["routes"] = [dict(method=m,path=r) for m,r in rutas]
        return dict(scenario=escenario,namespace="serie-lab",checked_at=ahora,operator=operador,
                    contexts=vistas,agent=propio,variants=vistas[0]["variants"])
