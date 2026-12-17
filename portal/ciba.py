"""Aprobación CIBA del cuaderno 10. Solo Verify puede confirmar el reto."""
import base64
import hashlib
import json
import math
import secrets
from dataclasses import dataclass, field
from threading import RLock
from time import time
from uuid import UUID, uuid4

import jwt
import requests

from . import servicios as svc, trazas
from .permisos import Delegacion

RUTA = "database/creds/serie-aprobacion"
ACTOR = "serie-ciba"
RAR = [svc.permiso(RUTA, "read")]
GRANT = "urn:openid:params:grant-type:ciba"
CLAVES = jwt.PyJWKClient(svc.issuer + "/jwks", timeout=10)


class AccesoCiba(Exception):
    pass


def configuracion():
    return json.loads((svc.serie / "ciba.json").read_text())


def elegible(p):
    return p.nombre == "alice" and p.agente in {"legacy", "write"}


def solicitudes(p, ref=None):
    """Proyección pública al listar. Para la huella leemos la fila protegida completa."""
    delegacion = svc.delegar(p, [svc.permiso(svc.RO, "read")])
    with svc.conexion(delegacion, svc.RO) as sql:
        if ref is None:
            svc.ejecutar(sql, "Leer los borradores de Alice", "SELECT · energy_applications",
                """SELECT a.application_id AS id, p.name AS plan FROM energy_applications a
                   JOIN energy_plans p ON p.id=a.plan_id WHERE a.subject_id=%s AND a.status='recibida'
                   ORDER BY a.created_at DESC, a.application_id""", (p.sub,))
            return sql.fetchall()
        svc.ejecutar(sql, "Comprobar la huella del borrador", "SELECT · energy_applications",
            """SELECT * FROM energy_applications WHERE application_id=%s AND subject_id=%s AND status='recibida'""",
            (ref, p.sub))
        fila = sql.fetchone()
        if fila is None:
            return None
        return hashlib.sha256(json.dumps(fila, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class Aprobacion:
    referencia: str
    huella: str
    creada: float = field(default_factory=time)
    id: str = field(default_factory=lambda: str(uuid4()))
    traza: trazas.Traza = field(default_factory=lambda: trazas.Traza("Aprobar una solicitud con Verify"))
    estado: str = "pending"
    reto: str = field(default="", repr=False)
    expira: float = 0
    intervalo: int = 5
    siguiente: float = 0
    lease_ttl: int = 0

    @property
    def mensaje(self):
        return "Lumen serie " + self.referencia[:8] + " " + self.id[:6]

    def terminar(self, estado):
        self.estado = estado
        self.reto = ""

    def publica(self):
        if self.estado == "pending" and self.expira and self.expira <= time():
            self.terminar("expired")
        return dict(id=self.id, application=self.referencia, digest=self.huella, binding=self.mensaje,
                    status=self.estado, trace=self.traza.id, expires_at=int(self.expira),
                    poll_after=max(1, math.ceil(self.siguiente-time())), lease_ttl=self.lease_ttl)


def enviar(config, endpoint, datos, titulo):
    with trazas.paso("verify", titulo, "POST /oauth2/" + endpoint, origen=ACTOR) as paso:
        r = requests.post(svc.issuer + "/" + endpoint, auth=(config["id"], config["secret"]),
                          data=datos, timeout=20, allow_redirects=False)
        trazas.recibir(paso,r)
        body = r.json()
        if r.status_code == 400 and body.get("error") in {"authorization_pending","slow_down","access_denied","expired_token"}:
            paso["ausente"] = True
            paso["result_label"] = body["error"]
        return r.status_code, body


# El portal de la serie admite una sola Writer y dos modos de creación.
# Un nuevo login de la misma identidad puede recuperar la petición si se cierra la pestaña.
_por_identidad = {}
_lock = RLock()


def recordar_traza(p, item):
    if item and item.traza not in p.trazas:
        p.trazas.appendleft(item.traza)


def actual(p):
    with _lock:
        item = _por_identidad.get((p.sub, p.agente))
        recordar_traza(p, item)
        return item.publica() if item else None


def iniciar(p, ref):
    with _lock:
        return _iniciar(p, ref)


def _iniciar(p, ref):
    if not elegible(p):
        raise AccesoCiba()
    ref = str(UUID(ref))
    for (sub, modo), otra in _por_identidad.items():
        if sub == p.sub and modo != p.agente and otra.publica()["status"] == "pending":
            raise ValueError("Ya hay una aprobación pendiente con otro agente.")
    anterior = _por_identidad.get((p.sub, p.agente))
    if anterior and anterior.publica()["status"] == "pending":
        if anterior.referencia != ref:
            raise ValueError("Ya hay una aprobación pendiente en esta sesión.")
        recordar_traza(p, anterior)
        return anterior.publica()
    config = configuracion()
    # Deja margen para el último sondeo antes de que expire la sesión de Alice.
    vigencia = min(300, int(p.exp - time()) - 15)
    if vigencia < 30:
        raise ValueError("Vuelve a entrar con Verify antes de iniciar la aprobación.")
    item = Aprobacion(ref, "")
    p.trazas.appendleft(item.traza)
    with item.traza.registrar():
        item.huella = solicitudes(p, ref)
        if not item.huella:
            raise AccesoCiba()
        _por_identidad[(p.sub, p.agente)] = item
        try:
            status, body = enviar(config, "ciba", dict(scope="openid profile", prompt="consent", login_hint=json.dumps(config["hint"]),
                binding_message=item.mensaje, requested_expiry=vigencia, authorization_details=json.dumps(RAR)), "Solicitar aprobación al Validador")
            if status != 200 or not isinstance(body.get("auth_req_id"), str) or not body["auth_req_id"]:
                item.terminar("error")
            else:
                ttl = int(body["expires_in"])
                if ttl <= 0:
                    raise ValueError("Vigencia CIBA inválida.")
                item.reto = body["auth_req_id"]
                item.expira = item.creada + min(vigencia, ttl)
                item.intervalo = max(5, int(body.get("interval", 5)))
                # Leave time for the email decision before the first poll. Never shorten Verify's interval.
                first = 45 if item.expira - time() > 60 else item.intervalo
                item.siguiente = time() + max(first, item.intervalo)
        except (KeyError, ValueError, TypeError, requests.RequestException):
            item.terminar("error")
    return item.publica()


def validar(config, item, body, solicitante):
    cid = config["id"]
    def firmado(tipo):
        token = body[tipo]
        return jwt.decode(token, CLAVES.get_signing_key_from_jwt(token).key, issuer=svc.issuer,
                          audience=cid, algorithms=["RS256"], options={"require":["exp","iat","aud","sub","iss"]})
    identidad, acceso = firmado("id_token"), firmado("access_token")
    if (identidad["sub"] != config["validator"] or acceso["sub"] != identidad["sub"] or acceso["sub"] == solicitante
            or identidad.get("azp", cid) != cid or identidad["iat"] < item.creada-60
            or identidad.get("urn:openid:params:jwt:claim:auth_req_id", item.reto) != item.reto
            or acceso.get("actor-token", {}).get("sub") != cid or acceso.get("authorization_details") != RAR
            or not isinstance(acceso.get("jti"), str) or not acceso["jti"]
            or acceso["iat"] < item.creada-60 or acceso["exp"]-acceso["iat"] > 121):
        raise ValueError("Los tokens no corresponden a esta aprobación.")
    if "at_hash" in identidad:
        h = hashlib.sha256(body["access_token"].encode()).digest()[:16]
        if not secrets.compare_digest(identidad["at_hash"], base64.urlsafe_b64encode(h).decode().rstrip("=")):
            raise ValueError("El access token no corresponde al ID token.")
    delegado = Delegacion.recibida(body["access_token"], identidad["sub"], cid, svc.issuer, {RUTA})
    delegado.origen = ACTOR
    return delegado


def consultar(p, identificador):
    with _lock:
        return _consultar(p, identificador)


def _consultar(p, identificador):
    item = _por_identidad.get((p.sub, p.agente))
    if not elegible(p) or item is None or item.id != identificador:
        raise AccesoCiba()
    recordar_traza(p, item)
    if item.publica()["status"] != "pending" or time() < item.siguiente:
        return item.publica()
    config = configuracion()
    with item.traza.registrar():
        item.siguiente = time() + item.intervalo
        try:
            status, body = enviar(config, "token", dict(grant_type=GRANT, auth_req_id=item.reto), "Consultar la decisión en Verify")
            if status == 400 and body.get("error") in ("authorization_pending","slow_down"):
                if body["error"] == "slow_down":
                    item.intervalo += 5
                item.siguiente = time() + item.intervalo
            elif status != 200:
                item.terminar({"access_denied":"denied","expired_token":"expired"}.get(body.get("error"), "error"))
            else:
                token = validar(config, item, body, p.sub)
                if time() >= item.expira:
                    item.terminar("expired")
                elif solicitudes(p, item.referencia) != item.huella:
                    item.terminar("changed")
                else:
                    issued = svc.vault(token, RUTA)
                    if not issued.get("lease_id") or not issued.get("data",{}).get("password"):
                        raise ValueError("Respuesta de credenciales incompleta.")
                    item.lease_ttl = int(issued["lease_duration"])
                    item.terminar("approved")
        except (ValueError, KeyError, TypeError, AttributeError, jwt.PyJWTError, requests.RequestException, PermissionError):
            item.terminar("error")
            item.traza.error = True
    return item.publica()
