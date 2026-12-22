"""Portal local de Lumen · Dynamic Frontier. Un proceso, una sesión por navegador."""
import asyncio
import json
import base64
import hashlib
import secrets
import time
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Annotated
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import jwt
import requests
from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import servicios as svc
from . import trazas, observability, revocaciones, provider_permissions, evidencia
from . import permisos
from . import auditoria, idioma, laboratorio, registro, rar, ciba
from .idioma import t
from .formulario import DEMO_FORM, STEPS, document_hint, generate_demo_form, iban_hint, validate_form

ORIGIN = "http://localhost:28088"
CALLBACK = ORIGIN + "/auth/callback"
COOKIE, LOGIN = "lumen_serie_sesion", "lumen_serie_login"
ROOT = svc.serie / "portal-web/dist"
IDENTIDADES = svc.serie / "verify-registry"
USUARIOS = {(IDENTIDADES / f"{n}.id").read_text().strip(): n for n in ("alice", "bob")}
keys = jwt.PyJWKClient(svc.issuer + "/jwks", timeout=10)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@dataclass
class Sesion:
    sub: str
    nombre: str
    token: str = field(repr=False)
    exp: int
    agente: str = "legacy"
    mensajes: list = field(default_factory=list)
    propuesta: dict | None = None
    borrador: dict | None = None
    ultimo: str = ""
    ambito: str = ""
    actividad: list = field(default_factory=list)
    thread: str = field(default_factory=lambda: uuid4().hex)
    trazas: deque = field(default_factory=lambda: deque(maxlen=32))
    pruebas: dict = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def elegir(self, plan):
        self.propuesta = plan
        self.borrador = None

    def draft(self):
        if self.borrador is None:
            form = dict.fromkeys(DEMO_FORM, "")
            form["plan_id"] = self.propuesta["id"] if self.propuesta else 1
            self.borrador = dict(id=str(uuid4()), form=form, step=0, suggestions=generate_demo_form())
        return self.borrador


sesiones: dict[str, Sesion] = {}
pendientes: dict[str, dict] = {}


def fallo(status, mensaje, **extra):
    traza = trazas.actual.get()
    if traza is not None:
        traza.error = True
        extra.setdefault("trace", traza.id)
    if "title" in extra:
        extra["title"] = t(extra["title"])
    return JSONResponse({"message": t(mensaje), **extra}, status_code=status)


@app.middleware("http")
async def proteger(request, call_next):
    preferido = request.cookies.get(idioma.COOKIE, "es")
    elegido = request.headers.get("x-lumen-language", preferido) if request.url.path.startswith("/api/") else preferido
    marca = idioma.actual.set("en" if elegido == "en" else "es")
    try:
        if request.method == "POST" and (request.headers.get("x-lumen-request") != "1"
                or request.headers.get("origin") not in {ORIGIN, None}):
            return fallo(403, "Petición de otro origen.")
        response = await call_next(request)
    finally:
        idioma.actual.reset(marca)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def actual(request):
    sid = request.cookies.get(COOKIE, "")
    persona = sesiones.get(sid)
    if persona and persona.exp > time.time():
        return persona
    sesiones.pop(sid, None)
    return None


class LoginNecesario(Exception):
    pass


LLM_CASES = revocaciones.CASES | {"llm-permisos": "Permisos del LLM Provider"}
OPERACIONES = {
    "/api/ciba/borradores": "Leer los borradores de Alice",
    "/api/chat/message": "Consulta al asistente",
    "/api/applications": "Consultar la bandeja",
    "/api/applications/plans": "Consultar el catálogo",
    "/api/applications/reveal": "Revelar los datos protegidos",
    "/api/applications/submit": "Guardar la solicitud",
    **{"/api/laboratorio/" + k: v for k, v in LLM_CASES.items()},
    **{"/api/laboratorio/" + k: v for k, v in (laboratorio.ESCENARIOS | registro.ESCENARIOS | rar.ESCENARIOS | {"tareas":"Comprobar permisos por tarea"}).items()},
}

async def autorizada(request: Request):
    persona = actual(request)
    if not persona:
        raise LoginNecesario()
    async with persona.lock:
        if actual(request) is not persona:
            raise LoginNecesario()
        marca = svc.actividad_vault.set(persona.actividad)
        try:
            titulo = OPERACIONES.get(request.url.path)
            contexto = nullcontext()
            if titulo:
                traza = trazas.Traza(titulo)
                traza.thread = persona.thread
                persona.trazas.appendleft(traza)
                request.state.traza = traza.id
                contexto = traza.registrar()
            with contexto:
                yield persona
        finally:
            svc.actividad_vault.reset(marca)
            if titulo and traza.route:
                observability.submit(svc.serie, traza)


Usuario = Annotated[Sesion, Depends(autorizada)]


@app.exception_handler(LoginNecesario)
async def login_necesario(request, error):
    return fallo(401, "Entra con Verify para continuar.")


@app.exception_handler(ciba.AccesoCiba)
async def ciba_denegada(request, error):
    return fallo(403, "La sesión no puede solicitar esta aprobación.")


@app.exception_handler(PermissionError)
async def denegada(request, error):
    return fallo(403, str(error), denied=True, title="Acceso denegado por Vault",
                 trace=getattr(request.state, "traza", ""))


@app.exception_handler(ValueError)
async def dato_invalido(request, error):
    return fallo(400, str(error))


@app.exception_handler(requests.RequestException)
async def servicio_no_disponible(request, error):
    return fallo(502, "No se ha podido completar la operación con el servicio del laboratorio.")


@app.get("/auth/login")
async def login(request: Request, agent: str="legacy", volver: str="", caso: str=""):
    if agent not in svc.MODOS_TAREA:
        return fallo(400,"Identidad de agente desconocida.")
    if (p := actual(request)) and p.lock.locked():
        return fallo(409,"Espera a que termine la operación en curso.")
    try:
        cliente = svc.cliente_tarea(agent)
    except (OSError,ValueError,KeyError):
        return fallo(503,"Prepara los clientes de tarea en el cuaderno 09.")
    if request.url.hostname != "localhost":
        return RedirectResponse(ORIGIN + "/auth/login?"+urlencode({"agent":agent,"volver":volver,"caso":caso}))
    now = time.time()
    for key in [k for k, v in pendientes.items() if v["exp"] <= now]:
        pendientes.pop(key, None)
    for key in [k for k, v in sesiones.items() if v.exp <= now]:
        sesiones.pop(key, None)
    state, nonce, verifier, sid = (secrets.token_urlsafe(32) for _ in range(4))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    regreso = "/laboratorio" if volver == "laboratorio" else "/"
    if volver == "tareas":
        regreso = "/laboratorio#agentes-por-tarea"
    if regreso == "/laboratorio" and caso in (laboratorio.ESCENARIOS | registro.ESCENARIOS | rar.ESCENARIOS | LLM_CASES):
        regreso += "?" + urlencode({"caso":caso})
    pendientes[sid] = dict(state=state, nonce=nonce, verifier=verifier, exp=now+300, agente=agent, regreso=regreso)
    query = urlencode(dict(client_id=cliente["id"], response_type="code", redirect_uri=CALLBACK, ui_locales=idioma.actual.get(),
                           scope="openid profile email", state=state, nonce=nonce, code_challenge=challenge,
                           code_challenge_method="S256", prompt="login"))
    response = RedirectResponse(svc.issuer + "/authorize?" + query)
    response.set_cookie(LOGIN, sid, max_age=300, httponly=True, samesite="lax", path="/auth")
    return response


@app.get("/auth/callback")
def callback(request: Request, code: str = "", state: str = ""):
    pending = pendientes.pop(request.cookies.get(LOGIN, ""), None)
    if not pending or pending["exp"] <= time.time() or not secrets.compare_digest(pending["state"], state) or not code:
        return fallo(400, "El login ha caducado o no se ha completado. Vuelve al portal para entrar.")
    cliente = svc.cliente_tarea(pending["agente"])
    traza = trazas.Traza("Entrar con Verify")
    with traza.registrar(), trazas.paso("verify", "Canjear el código de autorización", "POST /oauth2/token") as paso:
        r = requests.post(svc.issuer + "/token", auth=(cliente["id"], cliente["secret"]), timeout=15,
                          data=dict(grant_type="authorization_code", code=code, code_verifier=pending["verifier"], redirect_uri=CALLBACK))
        trazas.recibir(paso, r)
    if not r.ok:
        return fallo(401, "Verify no ha completado el intercambio.")
    tokens = r.json()
    def validar(token, audience):
        return jwt.decode(token, keys.get_signing_key_from_jwt(token).key, algorithms=["RS256"],
                          issuer=svc.issuer, audience=audience,
                          options={"verify_aud": audience is not None, "require":["iat","sub","exp","iss"]})
    try:
        ident = validar(tokens["id_token"], cliente["id"])
        acceso = validar(tokens["access_token"], cliente["id"])
        sub = ident["sub"]
        if (not secrets.compare_digest(ident.get("nonce", ""), pending["nonce"])
                or acceso["sub"] != sub or sub not in USUARIOS
                or acceso.get("may_act", {}).get("client_id") != cliente["id"]):
            return fallo(403, "La identidad no corresponde al laboratorio de la serie.")
    except (jwt.PyJWTError, KeyError):
        return fallo(401, "No se pudo confirmar la identidad de Verify.")
    sesiones.pop(request.cookies.get(COOKIE, ""), None)
    sid = secrets.token_urlsafe(32)
    sesiones[sid] = Sesion(sub, USUARIOS[sub], tokens["access_token"], min(ident["exp"], acceso["exp"]), agente=pending["agente"])
    sesiones[sid].trazas.appendleft(traza)
    response = RedirectResponse(pending["regreso"], status_code=303)
    response.set_cookie(COOKIE, sid, max_age=max(1,int(acceso["exp"]-time.time())), httponly=True, samesite="lax")
    response.delete_cookie(LOGIN, path="/auth")
    return response


@app.get("/api/session")
async def sesion(request: Request):
    p = actual(request)
    return dict(authenticated=bool(p), name=p.nombre.capitalize() if p else "",
                task_agent=p.agente if p else "", task_agent_label=permisos.nombre_agente(p.agente) if p else "",
                role_label=("Escritora" if p.nombre=="alice" else "Supervisor") if p else "", lab_http=True,
                last_trace=p.trazas[0].id if p and p.trazas else "")


@app.get("/api/live-flow")
async def flujo(request: Request):
    p = actual(request)
    if p and p.trazas:
        return dict(authenticated=True, **p.trazas[0].vista())
    return dict(authenticated=bool(p), traceId="", operation="", busy=False, failed=False, actors=[], calls=[])


def inventario(p):
    return permisos.identidades(p.nombre, svc.serie, svc.vault_url, svc.ca, modo=p.agente)


@app.get("/api/session/identities")
def identidades(request: Request):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    try:
        return inventario(p)
    except (OSError, KeyError, ValueError, requests.RequestException):
        return fallo(503, "No se pudo leer el inventario de permisos de Vault.")


@app.get("/api/traces")
async def historial(request: Request):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    return {"traces": [t.vista(detalle=False) for t in p.trazas]}


@app.get("/api/traces/{ident}")
async def detalle_traza(request: Request, ident: str):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    traza = next((t for t in p.trazas if t.id == ident), None)
    return traza.vista() if traza else fallo(404, "Esta traza no está disponible en tu sesión.")


@app.get("/api/traces/{ident}/steps/{paso}/intersection")
def decision_vault(request: Request, ident: str, paso: str):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    traza = next((t for t in tuple(p.trazas) if t.id == ident), None)
    if traza:
        for numero, llamada in enumerate(traza.vista(traducir=False)["calls"], start=1):
            if llamada["id"] == paso and llamada["target"] == "vault" and llamada.get("layer_mode") in ("obo", "agent"):
                try:
                    if llamada.get("workload"):
                        ident = permisos.inventario_llm(llamada, svc.serie, svc.vault_url, svc.ca)
                    elif llamada["source"] == ciba.ACTOR:
                        ident = permisos.identidades("validador", svc.serie, svc.vault_url, svc.ca, modo="ciba")
                    elif llamada["source"] == "reader" and llamada["namespace"] == "serie-lab":
                        escenario = "registro-cruzadas" if llamada["layer_mode"] == "agent" else "registro-escalada"
                        ident = registro.politicas(escenario,p,llamada)
                    else:
                        ident = laboratorio.inventario() if llamada["layer_mode"] == "agent" else inventario(p)
                    return permisos.interseccion(ident, llamada, numero)
                except (OSError, KeyError, ValueError, requests.RequestException):
                    return fallo(503, "No se pudieron leer las políticas actuales de Vault para esta llamada.")
    return fallo(404, "Esta llamada de Vault no está disponible en tu sesión.")


def paso_sesion(request, ident, paso):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    traza = next((tr for tr in tuple(p.trazas) if tr.id == ident), None)
    return p, traza.detalle_paso(paso) if traza else None


@app.get("/api/traces/{ident}/steps/{paso}/evidence")
def evidencia_paso(request: Request, ident: str, paso: str):
    p, detalle = paso_sesion(request, ident, paso)
    if not detalle or not detalle[2]:
        return fallo(404, "Esta captura no está disponible en tu sesión.")
    _, llamada, captura = detalle
    es_vault = llamada["target"] == "vault" and bool(llamada.get("vault_path"))
    salida = dict(captura, audit_available=es_vault)
    if es_vault and llamada.get("layer_mode") in ("agent", "obo"):
        try:
            es_ciba = llamada["source"] == ciba.ACTOR
            salida["profile"] = permisos.perfil(llamada["namespace"], "validador" if es_ciba else p.nombre, svc.serie, svc.vault_url, svc.ca,
                                                workload=llamada.get("workload"), lector_lab=llamada["source"]=="reader", delegado=llamada["layer_mode"]=="obo", modo="ciba" if es_ciba else p.agente)
        except (OSError, KeyError, ValueError, requests.RequestException):
            salida["profile_error"] = True
    if actual(request) is not p:
        raise LoginNecesario()
    return salida


@app.get("/api/traces/{ident}/steps/{paso}/audit")
def auditoria_paso(request: Request, ident: str, paso: str):
    p, detalle = paso_sesion(request, ident, paso)
    if not detalle or not detalle[2] or detalle[1]["target"] != "vault" or not detalle[1].get("vault_path"):
        return fallo(404, "Esta captura no está disponible en tu sesión.")
    _, llamada, captura = detalle
    parent = f"00-{ident}-{paso}-01"
    headers = {k.lower(): v for k, v in captura["http"]["request"]["headers"].items()}
    if headers.get("traceparent") != parent or headers.get("x-vault-namespace") != llamada["namespace"]:
        return {"status": "unavailable", "events": []}
    resultado = auditoria.consultar(parent, llamada["namespace"], llamada["vault_path"],
                                   llamada.get("request_id"), llamada["started_ms"])
    if actual(request) is not p:
        raise LoginNecesario()
    return resultado


@app.post("/api/logout")
async def salir(request: Request):
    sesiones.pop(request.cookies.get(COOKIE,""),None)
    r = JSONResponse({"authenticated":False})
    r.delete_cookie(COOKIE)
    return r


@app.get("/api/chat")
def chat(p: Usuario):
    file = svc.serie / "frontier.json"
    cfg = json.loads(file.read_text()) if file.exists() else {"routes": {}}
    models = {route: cfg["agents"][route.split("-")[0]]["model"]
              for route, spec in cfg["routes"].items()
              if route in cfg.get("classifiers", {}) and all(spec.get("mapping", {}).values())
              and all(cfg["classifiers"][route].get("mapping", {}).values())}
    return {"messages": p.mensajes, "pending": p.propuesta, "models": models,
            "tracing": (svc.serie / "tracing-reader.json").is_file()}


@app.get("/api/actividad")
def actividad(p: Usuario):
    return {"ambito": p.ambito, "vault": list(p.actividad)}


@app.post("/api/chat/message")
def mensaje(p: Usuario, data: dict):
    texto = data.get("text")
    if not isinstance(texto,str) or not texto.strip() or len(texto)>700:
        raise ValueError("Escribe una consulta de hasta 700 caracteres.")
    ruta = data.get("route", svc.frontier.DEFAULT)
    if ruta not in svc.frontier.ROUTES:
        raise ValueError("Ruta de inferencia desconocida.")
    p.actividad.clear()
    p.ambito = ""
    trace = trazas.actual.get()
    try:
        reply = svc.conversar(p, texto, ruta)
    except RuntimeError:
        return fallo(502, "No se pudo completar la consulta del agente.")
    finally:
        if trace.route:
            trace.question = evidencia.texto_eval(texto, p.sub, p.token)
    if trace.route:
        trace.answer = evidencia.texto_eval(reply, p.sub, p.token)
    safe_text = t("Datos personales omitidos") if svc.datos_en_chat.search(texto) else texto
    p.mensajes = (p.mensajes + [dict(role="user",text=safe_text),dict(role="assistant",text=reply,route=ruta if not svc.datos_en_chat.search(texto) else None)])[-24:]
    return chat(p)


@app.get("/api/applications")
def bandeja(p: Usuario):
    return dict(supervisor=p.nombre=="bob",trace=trazas.actual.get().id,rows=[
        dict(application_id=f["referencia"],plan_name=f["tarifa"],status=f["estado"],
             dni_hint=f["dni_visible"],iban_hint=f["iban_visible"],created_at=str(f["creada"]))
        for f in svc.bandeja(p)])


@app.post("/api/applications/reveal")
def revelar(p: Usuario, data: dict):
    ref = str(UUID(str(data.get("application_id",""))))
    try:
        perfil = svc.revelar(p,ref)
    except LookupError:
        return fallo(404, "La solicitud no existe.")
    campos = [("Titular","full_name"),("DNI / NIE","dni"),("IBAN","iban"),("Correo","email"),
              ("Teléfono","phone"),("Calle","street"),("Número","number"),("Piso","floor"),
              ("Código postal","postal_code"),("Localidad","city"),("Provincia","province"),("Nota","note")]
    return {"trace":trazas.actual.get().id,"fields":[{"label":k,"value":perfil.get(v,"")} for k,v in campos]}


def estado(d):
    return dict(step=d["step"], steps=STEPS, form=d["form"], suggestions=d["suggestions"],
                hints={"dni":document_hint(d["form"]["dni"]), "iban":iban_hint(d["form"]["iban"])} if d["step"]==4 else None)


@app.get("/api/applications/wizard")
def wizard(p: Usuario):
    return estado(p.draft())


@app.get("/api/applications/plans")
def planes(p: Usuario):
    return {"plans":[dict(id=f["id"], name=f["tarifa"],price=f["eur_kwh"],
                         price_label=f["eur_kwh"]+" €/kWh",description=f["descripcion"]) for f in svc.catalogo(p)]}


@app.post("/api/applications/draft")
@app.post("/api/applications/draft/{action}")
def editar(p: Usuario, data: dict, action: str=""):
    d = p.draft()
    incoming = data.get("form",{})
    if not isinstance(incoming,dict):
        raise ValueError("Formulario inválido.")
    for key, value in incoming.items():
        if key == "plan_id" and type(value) is int and value in (1,2,3):
            d["form"][key] = value
        elif key in DEMO_FORM and key != "plan_id" and isinstance(value,str):
            d["form"][key] = value[:500]
    if action=="demo":
        d["form"].update({**d["suggestions"], "plan_id":d["form"]["plan_id"]})
    elif action=="next":
        validate_form(d["form"],d["step"])
        d["step"]=min(4,d["step"]+1)
    elif action=="back":
        target=data.get("to")
        if type(target) is not int or not 0<=target<=d["step"]:
            raise ValueError("Paso inválido.")
        d["step"]=target
    elif action:
        return fallo(404,"Operación de formulario desconocida.")
    return estado(d)


@app.post("/api/applications/submit")
def guardar(p: Usuario,data: dict):
    if data.get("confirmed") is not True:
        raise ValueError("Revisa y confirma la solicitud.")
    if not p.borrador and p.ultimo:
        return {"reference":p.ultimo, "trace":trazas.actual.get().id}
    d=p.draft()
    if d["step"]!=4:
        raise ValueError("Completa la revisión del formulario.")
    fields=validate_form(data.get("form") or {})
    plan=fields.pop("plan_id")
    svc.guardar(p,d["id"],fields,plan)
    p.ultimo=d["id"]
    p.propuesta=p.borrador=None
    return {"reference":p.ultimo, "trace":trazas.actual.get().id}


@app.get("/health")
def salud():
    return {"status":"ok","service":"lumen-serie","routes":svc.frontier.ROUTES}


@app.get("/api/laboratorio")
def resultados_lab(p: Usuario):
    models = chat(p)["models"]
    return {"results": {k: laboratorio.presentar(v) for k, v in p.pruebas.items()},
            "provider_models": models,
            "inference": models if (svc.serie / "llm-operadores.json").is_file() else {},
            "ciba": (svc.serie / "ciba.json").is_file()}


@app.get("/api/task-agents")
def agentes_tarea(request: Request):
    from . import tareas
    return tareas.vista(actual(request))


@app.get("/api/ciba/borradores")
def borradores_ciba(p: Usuario):
    permitido = ciba.elegible(p)
    return dict(eligible=permitido, drafts=ciba.solicitudes(p) if permitido else [],
                approval=ciba.actual(p) if permitido else None)


@app.post("/api/ciba/iniciar")
def iniciar_ciba(p: Usuario, data: dict):
    return ciba.iniciar(p, str(data.get("application_id", "")))


@app.post("/api/ciba/consultar")
def consultar_ciba(p: Usuario, data: dict):
    return ciba.consultar(p, str(data.get("id", "")))


@app.get("/api/laboratorio/{escenario}/permisos")
def permisos_lab(request: Request, escenario: str):
    p = actual(request)
    if not p:
        raise LoginNecesario()
    if escenario == "ciba":
        ident = permisos.identidades("validador", svc.serie, svc.vault_url, svc.ca, modo="ciba")
        contexto = dict(id="ciba", label=t("Aprobación del Validador"), mode="obo",
                        human=ident["human"], ceiling=ident["ceiling"], agent=ident["agent"],
                        variants=[dict(id="sql",label="GET " + ciba.RUTA,rar=ciba.RAR)])
        return dict(scenario="ciba",namespace="serie",checked_at=ident["checked_at"],contexts=[contexto],operator=None)
    if escenario not in (laboratorio.ESCENARIOS | registro.ESCENARIOS | rar.ESCENARIOS):
        return fallo(404, "Ejercicio desconocido.")
    try:
        if escenario in registro.ESCENARIOS:
            resultado = registro.politicas(escenario,p)
            resultado["login_required"] = p.agente != "legacy"
        elif escenario in rar.ESCENARIOS:
            resultado = rar.preparar(escenario,p)
        else:
            resultado = laboratorio.permisos_escenario(escenario)
    except (OSError, KeyError, ValueError, requests.RequestException, laboratorio.ErrorLaboratorio):
        return fallo(503, "No se pudo leer el inventario de permisos de Vault.")
    if actual(request) is not p:
        raise LoginNecesario()
    return resultado


@app.post("/api/laboratorio/llm-permisos")
@app.post("/api/laboratorio/llm-baja")
@app.post("/api/laboratorio/llm-oauth")
def prueba_llm(request: Request, p: Usuario, data: dict):
    caso = request.url.path.rsplit("/", 1)[-1]
    route = data.get("route")
    if set(data) != {"route"} or not isinstance(route, str) or route not in chat(p)["models"]:
        return fallo(400, "Ruta de inferencia desconocida.")
    try:
        with laboratorio.exclusivo():
            if caso == "llm-permisos":
                result = provider_permissions.execute(svc.serie, route)
            else:
                result = revocaciones.execute(svc.serie, caso, route)
    except laboratorio.Ocupado:
        return fallo(409, "Hay otra prueba en curso.")
    except revocaciones.RecoveryError:
        return fallo(503, "Comprueba el registro del agente antes de continuar. Ejecuta ./demo.sh frontier para restaurarlo.")
    except Exception:
        return fallo(503, "No se pudo completar la prueba. Consulta la traza de esta ejecución.")
    p.pruebas[caso + "/" + route if caso == "llm-permisos" else caso] = result
    return laboratorio.presentar(result)


@app.post("/api/laboratorio/{escenario}")
def ejecutar_lab(p: Usuario, escenario: str):
    if "/api/laboratorio/"+escenario not in OPERACIONES:
        return fallo(404, "Ejercicio desconocido.")
    try:
        if escenario in registro.ESCENARIOS:
            if p.agente != "legacy":
                return fallo(403,"Entra con el lector del laboratorio para esta prueba.")
            informe = registro.ejecutar(escenario,p)
        elif escenario in rar.ESCENARIOS:
            informe = rar.ejecutar(escenario,p)
        elif escenario == "tareas":
            informe = rar.comprobar_tarea(p)
        else:
            informe = laboratorio.ejecutar(escenario)
    except laboratorio.Ocupado:
        return fallo(409, "Hay otro ejercicio en curso. Vuelve a intentarlo cuando termine.")
    except (OSError, requests.RequestException, KeyError, ValueError, jwt.PyJWTError, laboratorio.ErrorLaboratorio):
        traza = trazas.actual.get()
        pasos = [dict(operation=c["title"], expected=c["expected_http"], http=c["http_status"], step_id=c["id"], ok=c["state"]!="running" and c["http_status"]==c["expected_http"])
                 for c in traza.vista(traducir=False)["calls"] if c.get("expected_http") is not None]
        informe = dict(ok=False,trace=traza.id,steps=pasos)
        p.pruebas[escenario] = informe
        return fallo(503, "No se pudo completar la prueba. Consulta la traza de esta ejecución.", **laboratorio.presentar(informe))
    informe["trace"] = trazas.actual.get().id
    p.pruebas[escenario] = informe
    return laboratorio.presentar(informe)


app.mount("/_astro",StaticFiles(directory=ROOT/"_astro"),name="assets")
app.mount("/icons",StaticFiles(directory=ROOT/"icons"),name="icons")


@app.get("/favicon.svg")
def icono():
    return FileResponse(ROOT/"favicon.svg")


@app.get("/")
@app.get("/solicitud")
@app.get("/solicitudes")
@app.get("/trazas")
@app.get("/laboratorio")
def pagina(request: Request):
    name = request.url.path.strip("/") or "chat"
    lang = idioma.actual.get()
    return FileResponse(ROOT/lang/(name+".html"), headers={"Content-Language": lang, "Vary": "Cookie"})


@app.get("/language/{lang}")
def cambiar_idioma(lang: str, next: str = "/"):
    if lang not in ("es", "en"):
        return fallo(404, "Idioma desconocido.")
    try:
        destino = urlsplit(next)
        seguro = (not destino.scheme and not destino.netloc and next.startswith("/") and not next.startswith("//")
                  and destino.path in {"/", "/solicitud", "/solicitudes", "/trazas", "/laboratorio"}
                  and "\\" not in next and all(ord(c) >= 32 for c in next))
    except ValueError:
        seguro = False
    response = RedirectResponse(next if seguro else "/", status_code=303)
    response.set_cookie(idioma.COOKIE, lang, max_age=31536000, httponly=True, samesite="lax")
    return response
