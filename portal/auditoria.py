"""Proyección de dos eventos del dispositivo HMAC del portal, correlacionados con un salto."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from time import time
from urllib.parse import urlsplit

import requests


DIRECTORIO = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "vault-agentic-serie/auditoria"
LOG = "/api/v1/namespaces/vault/pods/serie-auditoria-0/log"
VENTANA = 3600
BYTES = 4 * 1024 * 1024
COLA = 512
PARENT = re.compile(r"00-([0-9a-f]{32})-([0-9a-f]{16})-01")
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
HMAC = re.compile(r"hmac-sha256:[0-9a-f]{64}")
NOMBRE = re.compile(r"[A-Za-z0-9_.-]{1,120}")
RUTA = re.compile(r"[A-Za-z0-9_.:/-]{1,400}")
HORA = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)")
# También se restringen los nombres de campo. Un usuario podría controlar las claves de un mapa KV.
CAMPOS = {"plaintext", "ciphertext", "context", "data", "dato", "value", "encoded_value",
          "decoded_value", "username", "password", "key_version", "batch_input", "batch_results",
          "transformation", "policy", "name", "external_id", "role_id", "secret_id"}
MOTIVOS = ("RAR_PARAMETER_DENIED", "RAR_NO_MATCH", "CEILING_POLICY_DENIED",
           "OAuth credentials require the entity to have an agent registration",
           "entity is disabled", "revoked", "invalid token", "invalid request", "permission denied")


def _huellas(datos, prefijo="", nivel=0):
    """Conserva sólo valores con formato HMAC de Vault, nunca el valor de entrada o de salida."""
    resultado = {}
    if isinstance(datos, str) and prefijo and HMAC.fullmatch(datos):
        resultado[prefijo] = datos
    elif nivel < 4 and isinstance(datos, dict):
        for campo in sorted(CAMPOS.intersection(datos)):
            ruta = f"{prefijo}.{campo}" if prefijo else campo
            resultado.update(_huellas(datos[campo], ruta, nivel + 1))
    elif nivel < 4 and isinstance(datos, list):
        for i, elemento in enumerate(datos[:4]):
            resultado.update(_huellas(elemento, f"{prefijo}[{i}]", nivel + 1))
    return resultado


def _nombre(valor):
    return valor if isinstance(valor, str) and NOMBRE.fullmatch(valor) else ""


def _proyectar(evento, parent, namespace, path, request_id):
    solicitud = evento.get("request") or {}
    if not isinstance(solicitud, dict) or evento.get("type") not in {"request", "response"}:
        return None
    if ((solicitud.get("headers") or {}).get("traceparent") != [parent]
            or (solicitud.get("namespace") or {}).get("path") != namespace + "/"
            or solicitud.get("path") != path):
        return None
    ident = solicitud.get("id")
    if not isinstance(ident, str) or not UUID.fullmatch(ident) or (request_id and ident != request_id):
        return None
    hora = evento.get("time")
    if not isinstance(hora, str) or not HORA.fullmatch(hora):
        return None
    auth = evento.get("auth") or {}
    politica = auth.get("policy_results") or {}
    permisos = [p for p in auth.get("policies") or [] if _nombre(p)]
    conceden = [p["name"] for p in politica.get("granting_policies") or [] if isinstance(p, dict) and _nombre(p.get("name"))]
    respuesta = evento.get("response") or {}
    error = evento.get("error")
    motivo = next((texto for texto in MOTIVOS if isinstance(error, str) and texto.lower() in error.lower()), "")
    return dict(time=hora, type=evento["type"], request_id=ident, namespace=namespace,
                path=path, operation=_nombre(solicitud.get("operation")), traceparent=parent,
                entity_id=_nombre(auth.get("entity_id")), actor=_nombre((auth.get("metadata") or {}).get("actor_entity_name")),
                policies=permisos, policy_results=dict(
                    allowed=politica.get("allowed") if type(politica.get("allowed")) is bool else None,
                    granting_policies=conceden),
                data_hmac=dict(request=_huellas(solicitud.get("data")), response=_huellas(respuesta.get("data"))),
                error=motivo or ("vault_error" if error else ""))


def _buscar(http, url, parent, namespace, path, request_id, ventana, anterior=False):
    params = {"container": "lector", "limitBytes": BYTES, "timestamps": "true", **ventana}
    if anterior:
        params["previous"] = "true"
    coincidencias = []
    marca = parent.encode("ascii")
    # Para una CLI sin hora, recorre el histórico en bloques. El reloj aquí es el del log de Kubernetes.
    paginas = 4 if "sinceSeconds" in ventana and "tailLines" not in ventana else 1
    for _ in range(paginas):
        ultima = b""
        total = 0
        with http.get(url, params=params, timeout=(2, 4), stream=True, allow_redirects=False) as respuesta:
            if anterior and respuesta.status_code in {400, 404}:  # El primer contenedor carece de revisión anterior.
                return []
            if respuesta.status_code != 200:
                raise OSError("El lector de auditoría no está disponible.")
            for linea in respuesta.iter_lines(chunk_size=65536):
                total += len(linea) + 1
                fecha, espacio, contenido = linea.partition(b" ")
                if espacio:
                    ultima = fecha
                if marca not in contenido:
                    continue
                try:
                    evento = json.loads(contenido)
                    if isinstance(evento, dict):
                        paso = _proyectar(evento, parent, namespace, path, request_id)
                        if paso:
                            coincidencias.append(paso)
                except (ValueError, TypeError, AttributeError):
                    # El límite de Kubernetes o una rotación pueden cortar una línea.
                    continue
        cursor = ultima.decode("ascii", errors="ignore")
        if total < BYTES or not HORA.fullmatch(cursor) or cursor == params.get("sinceTime"):
            break
        params.pop("sinceSeconds", None)
        params["sinceTime"] = cursor
    return coincidencias


def consultar(traceparent, namespace, path, request_id=None, started_ms=None):
    """Recibe identificadores del paso de la sesión, nunca rutas de Kubernetes del navegador."""
    sin_fuente = {"status": "unavailable", "events": []}
    if not all(isinstance(s, str) for s in (traceparent, namespace, path)):
        return sin_fuente
    coincidencia = PARENT.fullmatch(traceparent)
    if not coincidencia or not all(int(i, 16) for i in coincidencia.groups()):
        return sin_fuente
    namespace = namespace.removesuffix("/")
    if (namespace not in {"serie", "serie-lab"} or not RUTA.fullmatch(path)
            or (request_id is not None and (not isinstance(request_id, str) or not UUID.fullmatch(request_id)))):
        return sin_fuente
    ahora = time()
    if started_ms is None:
        # Los clientes CLI también pueden consultar una llamada reciente sin conocer su hora.
        ventanas = ({"sinceSeconds": VENTANA, "tailLines": COLA}, {"sinceSeconds": VENTANA})
    elif type(started_ms) not in (int, float) or not (ahora - VENTANA <= started_ms / 1000 <= ahora + 5):
        return sin_fuente
    else:
        # Kubernetes entrega los PRIMEROS limitBytes desde sinceTime. El margen absorbe redondeo y reloj.
        desde = datetime.fromtimestamp(max(ahora - VENTANA, started_ms / 1000 - 2), tz=timezone.utc)
        ventanas = ({"sinceTime": desde.isoformat(timespec="milliseconds").replace("+00:00", "Z")},)
    try:
        config = json.loads((DIRECTORIO / "lector.json").read_text())
        servidor = urlsplit(config["server"])
        if (servidor.scheme != "https" or not servidor.hostname or servidor.username or servidor.password
                or servidor.path not in ("", "/") or servidor.query or servidor.fragment):
            return sin_fuente
        url = config["server"].rstrip("/") + LOG
        with requests.Session() as http:
            http.trust_env = False
            http.verify = str(DIRECTORIO / "kubernetes.ca")
            http.headers["Authorization"] = "Bearer " + config["token"]
            eventos = []
            for ventana in ventanas:
                eventos += _buscar(http, url, traceparent, namespace, path, request_id, ventana)
                if not request_id or {e["type"] for e in eventos} != {"request", "response"}:
                    eventos += _buscar(http, url, traceparent, namespace, path, request_id, ventana, anterior=True)
                if request_id and {e["type"] for e in eventos} == {"request", "response"}:
                    break
    except (OSError, requests.RequestException, ValueError, KeyError, TypeError):
        return sin_fuente
    if len({e["request_id"] for e in eventos}) > 1:
        return sin_fuente  # Cabecera repetida en dos peticiones distintas sin UUID nativo que las distinga.
    # tail -F puede reproducir la misma pareja al iniciar un contenedor. Exige coincidencia exacta entre copias.
    unicos = {}
    for evento in eventos:
        previo = unicos.setdefault(evento["type"], evento)
        if previo != evento:
            return sin_fuente
    lista = [unicos[t] for t in ("request", "response") if t in unicos]
    if len(lista) == 2:
        return {"status": "found", "events": lista}
    antigua = isinstance(started_ms, (int, float)) and time() - started_ms / 1000 > 30
    return {"status": "unavailable" if antigua else "pending", "events": lista}
