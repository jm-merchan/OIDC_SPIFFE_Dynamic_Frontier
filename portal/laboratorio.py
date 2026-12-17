"""Ejercicios reales del cuaderno 06, exclusivamente en el namespace serie-lab."""
from contextlib import contextmanager
import fcntl
import json
import math
import os
import time
from datetime import datetime, timezone
from uuid import UUID

import jwt
import requests

from . import servicios as svc, trazas, permisos
from .idioma import t

ESCENARIOS = {"autonomo": "Identidad sin delegación", "rar": "Parámetros RAR",
              "revocacion": "Revocación selectiva", "deshabilitar": "Deshabilitar una identidad",
              "eliminar": "Eliminar una identidad"}
NOMBRE = "serie-lab-agente"
ENTIDAD = "identity/entity/name/" + NOMBRE
PERMITIDO, RESTRINGIDO = "kv/data/permitido", "kv/data/restringido"
CIFRAR = "transit/encrypt/serie-lab"
POLITICA = "sys/policies/acl/" + NOMBRE
REGISTRO = "agent-registry/registration/display-name/" + NOMBRE
CAPAS = {"human": "unused", "ceiling": "unused", "agent": "applied", "rar": "applied"}
LECTURA = svc.permiso(PERMITIDO, "read")
CIFRADO = svc.permiso(CIFRAR, "update")
# Cada entrada es la misma que se envía al pedir el JWT y que se presenta en el laboratorio.
TOKENS = {
    "dos_secretos": ("Solicitar el JWT del agente", [LECTURA, svc.permiso(RESTRINGIDO, "read")]),
    "control": ("Solicitar el JWT de control", [CIFRADO]),
    "obligatorio": ("Solicitar el JWT que exige key_version", [{**CIFRADO, "required_parameters": ["key_version"]}]),
    "version": ("Solicitar el JWT limitado a la versión 1", [{**CIFRADO, "allowed_parameters": {"plaintext": [], "key_version": ["1"]}}]),
    "sin_lotes": ("Solicitar el JWT que prohíbe los lotes", [{**CIFRADO, "denied_parameters": {"batch_input": []}}]),
    "a": ("Solicitar el JWT A", [LECTURA]),
    "b": ("Solicitar el JWT B de control", [LECTURA]),
    "identidad": ("Solicitar el JWT del agente", [LECTURA]),
}
VARIANTES = {"autonomo": ["dos_secretos"], "rar": ["control", "obligatorio", "version", "sin_lotes"],
             "revocacion": ["a", "b"], "deshabilitar": ["identidad"], "eliminar": ["identidad"]}
CAMBIOS = {
    "revocacion": [("POST", "auth/token/revoke-oauth")],
    "deshabilitar": [("GET", ENTIDAD), ("GET", REGISTRO), ("POST", ENTIDAD)],
    "eliminar": [("GET", ENTIDAD), ("GET", REGISTRO), ("DELETE", ENTIDAD), ("POST", ENTIDAD),
                 ("POST", "identity/entity-alias"), ("DELETE", REGISTRO), ("POST", "agent-registry/register")],
}


class Ocupado(Exception):
    pass


class ErrorLaboratorio(Exception):
    pass


@contextmanager
def exclusivo():
    with os.fdopen(os.open(svc.serie / "laboratorio.lock", os.O_CREAT | os.O_RDWR, 0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Ocupado() from None
        yield


def presentar(informe):
    return {**informe, "steps": [{**fila, "operation": t(fila["operation"])} for fila in informe["steps"]]}


class Ejercicio:
    def __init__(self, http):
        self.http = http
        self.config = json.loads((svc.serie / "laboratorio.json").read_text())
        self.cliente = self.config["client"]
        self.operador = None
        self.pasos = []

    def vault(self, metodo, ruta, token=None, datos=None, *, titulo=None, origen="operator", **contexto):
        headers = {"X-Vault-Namespace": "serie-lab"}
        if token:
            headers["X-Vault-Token"] = token
        with trazas.paso("vault", titulo or ruta, f"{metodo} /v1/{ruta}", origen=origen, namespace="serie-lab", vault_path=ruta,
                         **contexto) as paso:
            r = self.http.request(metodo, svc.vault_url + ruta, headers={**headers, **paso["headers"]}, json=datos,
                                  verify=svc.ca, timeout=8, allow_redirects=False)
            trazas.recibir(paso, r)
            if metodo == "GET" and (ruta == ENTIDAD or ruta.startswith("agent-registry/registration/display-name/")):
                paso["ausente"] = r.status_code == 404 or (ruta.startswith("agent-registry/registration/") and r.status_code == 400
                    and "agent with provided display_name does not exist" in r.json().get("errors", []))
            if ruta == "sys/leases/lookup" and r.status_code in (400,404):
                paso["ausente"] = any(e in ("invalid lease","lease not found") for e in r.json().get("errors",[]))
            esperado = contexto.get("expected_http")
            if esperado is not None:
                self.pasos.append(dict(operation=titulo, http=r.status_code, expected=esperado,
                                       ok=r.status_code == esperado, step_id=paso.get("step_id")))
            return r

    def operador_token(self):
        if self.operador is None:
            r = self.vault("POST", "auth/serie-lab-operador/login", datos=self.config["operator"])
            r.raise_for_status()
            self.operador = r.json()["auth"]["client_token"]
        return self.operador

    def jwt(self, variante):
        titulo, rar = TOKENS[variante]
        with trazas.paso("verify", titulo, "POST /oauth2/token", origen="agent") as paso:
            r = self.http.post(svc.issuer + "/token", auth=(self.cliente["id"], self.cliente["secret"]),
                               data={"grant_type": "client_credentials", "scope": "openid",
                                     "authorization_details": json.dumps(rar)}, timeout=15, allow_redirects=False)
            trazas.recibir(paso, r)
            r.raise_for_status()
        token = r.json()["access_token"]
        # La respuesta procede del STS por TLS. Vault valida el JWT en cada prueba.
        c = jwt.decode(token, options={"verify_signature": False})
        if (c.get("iss") != svc.issuer or c.get("sub") != self.cliente["id"] or c.get("actor-token")
                or c.get("authorization_details") != rar or c.get("exp", 0) <= time.time()+30
                or not isinstance(c.get("jti"), str) or not c["jti"]):
            raise ErrorLaboratorio("Verify no devolvió el token de control esperado.")
        return token, c

    def registrar(self, titulo, metodo, ruta, token, esperado, datos=None, **contexto):
        return self.vault(metodo, ruta, token, datos, titulo=titulo, expected_http=esperado, **contexto)

    def probar(self, titulo, par, ruta, esperado, datos=None, condicion=""):
        token, claims = par
        if claims["exp"] <= time.time():
            raise ErrorLaboratorio("El token de control ha caducado.")
        entradas = claims["authorization_details"]
        rar = [{"path": e["path"], "capabilities": e["capabilities"], "type": e["type"]} for e in entradas]
        parametros = {k: v for e in entradas if e["path"] == ruta for k, v in e.items()
                      if k in {"required_parameters", "allowed_parameters", "denied_parameters"}}
        return self.registrar(titulo, "GET" if datos is None else "POST", ruta, token, esperado, datos,
                              origen="agent", layer_mode="agent", layers=CAPAS,
                              rar=rar, rar_status="recorded", parameters=parametros, parameter_names=sorted(datos or {}),
                              condition=condicion)

    def auton(self):
        par = self.jwt("dos_secretos")
        self.probar("Leer el marcador permitido", par, PERMITIDO, 200)
        self.probar("Intentar leer el secreto restringido", par, RESTRINGIDO, 403)

    def rar(self):
        libre = self.jwt("control")
        limitado = self.jwt("obligatorio")
        sintetico = {"plaintext": "THVtZW4="}
        self.probar("Cifrar sin restricción de parámetros", libre, CIFRAR, 200, sintetico)
        version_uno = {**sintetico, "key_version": "1"}
        self.probar("Cifrar indicando la versión", limitado, CIFRAR, 200, version_uno)
        self.probar("Omitir la versión obligatoria", limitado, CIFRAR, 403, sintetico,
                    "El RAR exige el parámetro key_version y esta petición lo omite.")
        versiones = self.jwt("version")
        automatica = {**sintetico, "key_version": "0"}
        self.probar("Usar la versión permitida", versiones, CIFRAR, 200, version_uno)
        self.probar("Dejar que Transit elija la versión", libre, CIFRAR, 200, automatica)
        self.probar("Pedir una versión fuera de la lista", versiones, CIFRAR, 403, automatica,
                    "El RAR permite la versión 1 y la petición indica 0.")
        individual = self.jwt("sin_lotes")
        lote = {"batch_input": [sintetico]}
        self.probar("Cifrar un elemento sin batch_input", individual, CIFRAR, 200, sintetico)
        self.probar("Enviar un lote con el RAR de referencia", libre, CIFRAR, 200, lote)
        self.probar("Enviar un lote con batch_input prohibido", individual, CIFRAR, 403, lote,
                    "El RAR prohíbe el parámetro batch_input que incluye la petición.")

    def revocar(self):
        a = self.jwt("a")
        b = self.jwt("b")
        if a[1]["jti"] == b[1]["jti"]:
            raise ErrorLaboratorio("Los dos tokens deben ser distintos.")
        for titulo, par in [("Leer con A antes de revocar", a), ("Leer con B antes de revocar", b)]:
            if self.probar(titulo, par, PERMITIDO, 200).status_code != 200:
                return
        claims = a[1]
        r = self.registrar("Revocar sólo el token A", "POST", "auth/token/revoke-oauth", self.operador_token(), 200,
                           {"issuer": svc.issuer, "unique_id": claims["jti"], "exp": math.ceil(claims["exp"]-time.time())+15})
        if r.status_code not in (200, 204):
            return
        self.probar("Volver a leer con A antes de su caducidad", a, PERMITIDO, 403)
        self.probar("Volver a leer con el token B de control", b, PERMITIDO, 200)

    def entidad(self):
        r = self.vault("GET", ENTIDAD, self.operador_token())
        if r.status_code == 404:
            return None
        r.raise_for_status()
        ent = r.json()["data"]
        if ent.get("name") != NOMBRE or set(ent.get("policies") or []) != {NOMBRE} or ent.get("group_ids"):
            raise ErrorLaboratorio("La identidad encontrada difiere de la del cuaderno 06.")
        for alias in ent.get("aliases") or []:
            if alias.get("name") != NOMBRE or alias.get("canonical_id") != ent["id"]:
                raise ErrorLaboratorio("La entidad tiene un alias ajeno al ejercicio.")
        return ent

    def registro(self):
        respuesta = self.vault("GET", REGISTRO, self.operador_token())
        if respuesta.status_code == 404 or (respuesta.status_code == 400
                and "agent with provided display_name does not exist" in respuesta.json().get("errors", [])):
            return None
        respuesta.raise_for_status()
        datos = respuesta.json()["data"]
        if (datos.get("display_name") != NOMBRE or datos.get("ceiling_policies") != [NOMBRE]
                or datos.get("optional_authorization_details") is not False
                or datos.get("no_default_ceiling_policy") is not True):
            raise ErrorLaboratorio("El registro de laboratorio tiene una configuración inesperada.")
        return datos

    def reparar(self, journal):
        """Reconstruye únicamente el estado fijo de la identidad desechable del cuaderno."""
        pendiente = json.loads(journal.read_text())
        if pendiente.get("entity") != NOMBRE or str(UUID(pendiente["id"])) != pendiente["id"]:
            raise ErrorLaboratorio("La recuperación pendiente pertenece a otra identidad.")
        ent = self.entidad()
        if ent is None or ent.get("disabled"):
            r = self.vault("POST", ENTIDAD, self.operador_token(),
                           {"external_id": self.cliente["id"], "policies": [NOMBRE], "disabled": False})
            r.raise_for_status()
            ent = self.entidad()
        if ent is None:
            raise ErrorLaboratorio("La identidad de laboratorio sigue ausente.")
        if not ent.get("aliases"):
            r = self.vault("POST", "identity/entity-alias", self.operador_token(), {
                "name": NOMBRE, "canonical_id": ent["id"], "issuer": svc.issuer, "external_id": self.cliente["id"]})
            r.raise_for_status()
        registro = self.registro()
        if registro and registro["entity_id"] != ent["id"]:
            if registro["entity_id"] != pendiente["id"]:
                raise ErrorLaboratorio("El registro de laboratorio pertenece a otra entidad.")
            self.vault("DELETE", REGISTRO, self.operador_token()).raise_for_status()
            registro = None
        if registro is None:
            creado = self.vault("POST", "agent-registry/register", self.operador_token(), {
                "display_name": NOMBRE, "entity_id": ent["id"], "ceiling_policies": [NOMBRE],
                "no_default_ceiling_policy": True, "optional_authorization_details": False})
            creado.raise_for_status()
        confirmado = self.registro()
        if confirmado is None or confirmado["entity_id"] != ent["id"]:
            raise ErrorLaboratorio("El registro restaurado no corresponde a la entidad.")

    def cambiar_entidad(self, eliminar):
        par = self.jwt("identidad")
        if self.probar("Leer con la identidad activa", par, PERMITIDO, 200).status_code != 200:
            return
        ent = self.entidad()
        if not ent or ent.get("disabled") or len(ent.get("aliases") or []) != 1:
            raise ErrorLaboratorio("Falta la identidad operativa del ejercicio.")
        registro = self.registro()
        if registro is None or registro["entity_id"] != ent["id"]:
            raise ErrorLaboratorio("Falta el registro operativo del ejercicio.")
        journal = svc.serie / "laboratorio-pendiente.json"
        # Se crea antes de la mutación. Tras una interrupción el siguiente ejercicio
        # recupera la identidad en el namespace privado antes de emitir otro JWT.
        with os.fdopen(os.open(journal, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            json.dump({"entity": NOMBRE, "id": ent["id"]}, f)
        try:
            if eliminar:
                r = self.registrar("Eliminar la entidad desechable", "DELETE", ENTIDAD, self.operador_token(), 204)
            else:
                r = self.registrar("Deshabilitar la entidad desechable", "POST", ENTIDAD, self.operador_token(), 200,
                                   {"disabled": True})
            if r.status_code not in (200, 204):
                return
            self.probar("Leer con el mismo JWT tras el cambio", par, PERMITIDO, 403,
                        condicion=("La entidad se había eliminado al presentar este token." if eliminar
                                   else "La entidad estaba deshabilitada al presentar este token."))
        finally:
            self.reparar(journal)
            journal.unlink()
        self.probar("Leer tras restaurar la identidad", par, PERMITIDO, 200)


def ejecutar(escenario):
    with exclusivo(), requests.Session() as http:
        http.trust_env = False
        lab = Ejercicio(http)
        journal = svc.serie / "laboratorio-pendiente.json"
        if journal.exists():
            lab.reparar(journal)
            journal.unlink()
        if escenario == "autonomo":
            lab.auton()
        elif escenario == "rar":
            lab.rar()
        elif escenario == "revocacion":
            lab.revocar()
        else:
            lab.cambiar_entidad(escenario == "eliminar")
        return {"steps": lab.pasos, "ok": bool(lab.pasos) and all(f["ok"] for f in lab.pasos)}


def inventario():
    with requests.Session() as http:
        http.trust_env = False
        lab = Ejercicio(http)
        ent = lab.entidad()
        politicas = []
        if ent:
            r = lab.vault("GET", POLITICA, lab.operador_token())
            r.raise_for_status()
            hcl = r.json()["data"]["policy"]
            reglas = permisos.reglas(hcl)
            politicas.append(dict(name=NOMBRE, source="serie-lab", available=reglas is not None, rules=reglas or [], hcl=hcl))
        return dict(agent=dict(name=NOMBRE, policies=politicas, message="" if ent and not ent.get("disabled")
                               else t("La identidad no está activa en este momento.")),
                    checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def permisos_escenario(escenario):
    with permisos.lector("serie-lab", svc.serie, svc.vault_url, svc.ca) as leer:
        entidad = leer(ENTIDAD)
        if entidad["name"] != NOMBRE or entidad["policies"] != [NOMBRE] or entidad.get("group_ids"):
            raise ErrorLaboratorio("La identidad encontrada difiere de la del cuaderno 06.")
        agente = dict(name=entidad["name"], policy=NOMBRE, hcl=leer(POLITICA)["policy"], disabled=entidad["disabled"])
        operador = None
        if escenario in CAMBIOS:
            rol = leer("auth/serie-lab-operador/role/operador")
            politica = "serie-lab-operador"
            if rol["token_policies"] != [politica] or not rol.get("token_no_default_policy"):
                raise ErrorLaboratorio("El rol del operador difiere del cuaderno 06.")
            operador = dict(name="operador", policy=politica, hcl=leer("sys/policies/acl/" + politica)["policy"],
                            routes=[dict(method=metodo, path=ruta) for metodo, ruta in CAMBIOS[escenario]])
        variantes = [dict(id=k, label=t(TOKENS[k][0]), rar=TOKENS[k][1]) for k in VARIANTES[escenario]]
        return dict(scenario=escenario, namespace="serie-lab", agent=agente, operator=operador, variants=variantes,
                    checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
