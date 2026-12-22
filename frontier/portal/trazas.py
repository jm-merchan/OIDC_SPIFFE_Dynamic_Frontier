"""Trazas de sesión con tiempos, estado HTTP y proyección del RAR por llamada OBO."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import monotonic, time
from uuid import UUID, uuid4
import httpx
import requests
from . import evidencia as inspeccion
from .idioma import t

SERVICIOS = {"serie-ciba": "Agente CIBA", "lumen": "Lumen", "agent": "Agente de prueba", "reader": "Agente de consulta", "operator": "Operador del portal", "openai": "OpenAI", "claude": "Claude", "xai": "xAI", "verify": "IBM Verify",
             "vault": "Vault", "mysql": "MySQL"}
stage = ContextVar("lumen_stage", default=None)
actual = ContextVar("traza_lumen", default=None)


class Traza:
    def __init__(self, titulo):
        self.id = uuid4().hex
        self.titulo = titulo
        self.inicio_ms = round(time() * 1000)
        self.inicio = monotonic()
        self.fin = None
        self.error = False
        self.route = None
        self.thread = uuid4().hex
        self.export = None
        self.question = None
        self.answer = None
        self.decision = "pending"
        self.llamadas = []
        self.capturas = {}
        self.lock = Lock()

    def detalle_paso(self, ident):
        with self.lock:
            for numero, paso in enumerate(self.llamadas, 1):
                if paso["id"] == ident:
                    capture = self.capturas.get(ident)
                    if capture and capture.get("tokens"):
                        links = {}
                        for index, other in enumerate(self.llamadas, 1):
                            if index != numero:
                                for item in self.capturas.get(other["id"], {}).get("tokens", []):
                                    links.setdefault(item["sha256"], set()).add(index)
                        capture = dict(capture, tokens=[
                            dict(item, steps=sorted(links.get(item["sha256"], ()))) for item in capture["tokens"]])
                    return numero, {**paso, "started_ms": self.inicio_ms + paso["offset_ms"]}, capture
        return None

    @contextmanager
    def registrar(self):
        self.fin = None
        token = actual.set(self)
        try:
            yield
        except BaseException:
            self.error = True
            raise
        finally:
            self.fin = monotonic()
            actual.reset(token)

    def vista(self, detalle=True, traducir=True):
        with self.lock:
            ahora = monotonic()
            salida = dict(traceId=self.id, operation=t(self.titulo) if traducir else self.titulo, started_ms=self.inicio_ms,
                          duration_ms=round(1000 * ((self.fin or ahora) - self.inicio)),
                          busy=self.fin is None, failed=self.error, count=len(self.llamadas))
            if self.export:
                salida["langsmith"] = self.export
            if detalle:
                llamadas = [dict(p) for p in self.llamadas]
                if traducir:
                    for p in llamadas:
                        p.update(title=t(p["title"]), detail=t(p["detail"]))
                actores = dict.fromkeys([*(p["source"] for p in llamadas), *(p["target"] for p in llamadas)])
                salida.update(actors=[dict(id=a, name=t(SERVICIOS.get(a, a)) if traducir else SERVICIOS.get(a, a)) for a in actores], calls=llamadas)
            return salida


@contextmanager
def paso(destino, titulo, detalle, *, origen="lumen", **evidencia):
    """Publica el inicio de la llamada y completa el mismo paso cuando termina."""
    traza = actual.get()
    resultado = {"http": None, "headers": {}}
    if traza is None:
        yield resultado
        return
    inicio = monotonic()
    llamada = dict(id=uuid4().hex[:16], source=origen, target=destino, title=titulo, detail=detalle,
                   offset_ms=round(1000 * (inicio - traza.inicio)), duration_ms=None,
                   active=True, state="running", http_status=None, response_recorded=False, **evidencia)
    if stage.get() and origen != "operator":
        llamada["phase"] = stage.get()
        if stage.get() not in ("agent", "classifier"):
            llamada.update(getattr(traza, "delegated", {}))
        if stage.get() in ("agent", "classifier"):
            for key, value in getattr(traza,"context",{}).items():
                llamada.setdefault(key,value)
    resultado["step_id"] = llamada["id"]
    if destino == "vault":
        resultado["headers"]["traceparent"] = f'00-{traza.id}-{llamada["id"]}-01'
    with traza.lock:
        traza.llamadas.append(llamada)
    fallo = False
    try:
        yield resultado
    except BaseException as exc:
        fallo = True
        if isinstance(exc, (requests.RequestException, httpx.RequestError)) and "captura" not in resultado:
            req = getattr(exc, "request", None)
            if req is not None:
                resultado["captura"] = inspeccion.capturar_peticion(req)
        raise
    finally:
        http = resultado["http"]
        error = fallo or (http is not None and http >= 400)
        with traza.lock:
            llamada.update(active=False, state="error" if error else "ok", http_status=http,
                           duration_ms=round(1000 * (monotonic() - inicio)),
                           response_recorded=http is not None or not fallo)
            llamada.update(resultado.get("identity", {}))
            if "request_id" in resultado:
                llamada["request_id"] = resultado["request_id"]
            if resultado.get("captura"):
                traza.capturas[llamada["id"]] = resultado["captura"]
                llamada["has_evidence"] = True
            if "result_label" in resultado:
                llamada.update(result_label=resultado["result_label"], state="error" if resultado.get("rejected") else "ok")
            esperado = evidencia.get("expected_http")
            if evidencia.get("observing") and http in (400, 401, 403):
                # El ejercicio mide el resultado. Una denegación completa la observación.
                esperado = http
            traza.error |= fallo or resultado.get("unexpected", False) or (http != esperado if esperado is not None else error and not resultado.get("ausente", False))


def recibir(paso, respuesta):
    paso["http"] = respuesta.status_code
    if actual.get() is not None:
        paso["captura"] = inspeccion.capturar(respuesta)
        if "traceparent" in paso["headers"]:
            body = paso["captura"]["http"]["response"]["body"]
            if isinstance(body, dict) and isinstance(body.get("request_id"), str):
                try:
                    paso["request_id"] = str(UUID(body["request_id"]))
                except ValueError:
                    pass
