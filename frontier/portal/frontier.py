"""One workload credential per phase, reused in memory while valid. Nothing is persisted."""
import json
import time
import re
import hashlib
import ssl
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock

import httpx
import httpx2
import jwt
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

from . import trazas, evidencia
from .modelos import opciones_openai

DEFAULT = "openai-oidc"
ROUTES = ("openai-oidc", "openai-spiffe", "claude-oidc", "claude-spiffe", "xai-dynamic")
HOSTS = {"openai": "api.openai.com", "claude": "api.anthropic.com", "xai": "api.x.ai"}
VAULT = "https://127.0.0.1:28443/v1/"
phase = ContextVar("phase", default="Inferencia del agente")
# Un turno puede encadenar varias llamadas de hasta 40 s. Con menos margen se emite otra credencial.
REUSE_MARGIN = 120
_cache = {}
issuance_locks = {provider: RLock() for provider in HOSTS}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def request_id(response):
    value = response.headers.get("request-id") or response.headers.get("x-request-id", "")
    return value if re.fullmatch(r"(?:req[_-])?[a-zA-Z0-9_-]{8,100}", value) else None


def call(client, target, label, method, url, *, spec=None, workload=None, grant_rar=None, probe=False, **kwargs):
    # Correlate issuance with Vault audit events without retaining credential bodies.
    issuance = target == "vault" and "X-Vault-Token" in kwargs.get("headers", {})
    meta = dict(namespace="serie", vault_path=url.removeprefix(VAULT)) if issuance else {}
    if issuance and workload and grant_rar:
        meta.update(layer_mode="agent", workload=workload, rar_status="recorded", rar=grant_rar,
                    layers=dict(human="unused", ceiling="unused", agent="applied", rar="applied"),
                    audience=kwargs.get("json", {}).get("audience"))
    kind = ("RAR" if target=="verify" else "Emisión" if issuance else
            "JWKS" if target=="vault" else "Canje")
    meta["step_kind"] = kind
    if probe:
        meta["observing"] = True
    with trazas.paso(target, label, method + " " + httpx.URL(url).path, **meta) as step:
        headers = {**kwargs.pop("headers", {}), **step["headers"]}
        try:
            try:
                response = client.request(method, url, headers=headers, **kwargs)
            except httpx.RequestError as exc:
                if "step_id" in step:
                    step["captura"] = evidencia.captura_llm(target, exc.request, None, spec)
                raise
            step["http"] = response.status_code
            if "step_id" in step:
                step["captura"] = evidencia.captura_llm(target, response.request, response, spec)
            if probe and response.status_code in (400, 401, 403):
                errors = response.json().get("errors", [])
                if any("require the entity to have an agent registration" in e for e in errors):
                    step["identity"] = {"reason": "registration_required", "registry_state": "registro-baja",
                                        "condition": "Vault exige que la entidad esté registrada como agente."}
                    if "captura" in step:
                        step["captura"]["http"]["response"]["body"] = {"errors": [
                            "OAuth credentials require the entity to have an agent registration …"]}
                elif response.status_code == 400:
                    response.raise_for_status()
                return {}
            response.raise_for_status()
            body = response.json()
            identity = step["identity"] = {}
            if target in HOSTS:
                identity["provider_request_id"] = request_id(response)
                if body.get("access_token"):
                    identity["token_hash"] = digest(body["access_token"])
                scope = body.get("scope")
                if isinstance(scope, str) and re.fullmatch(r"(?:workspace:(?:inference|developer)|api[.][a-z._ ]{1,160})",scope):
                    identity["scope"] = scope
            if issuance:
                data = body.get("data", {})
                if data.get("api_key"):
                    identity.update(lease_hash=digest(body["lease_id"]), ttl=body["lease_duration"],
                                    token_hash=digest(data["api_key"]))
                    if re.fullmatch(r"[a-fA-F0-9-]{36}", str(data.get("api_key_id"))):
                        identity["api_key_id"] = data["api_key_id"]
                elif data.get("token"):
                    identity["token_hash"] = digest(data["token"])
            if target == "vault" and body.get("request_id"):
                step["request_id"] = body["request_id"]
            return body
        except Exception:
            raise RuntimeError(label + " · " + str(step["http"] or "conexión")) from None


def mint(vault, route, spec, name, grant, rar, *, probe=False):
    write = route.endswith("-spiffe")
    path = spec["path"]
    with issuance_locks[route.split("-")[0]]:
        return call(vault, "vault", route + " · " + path, "POST" if write else "GET",
                    VAULT + path, spec=spec, workload=name, probe=probe, grant_rar=rar,
                    headers={"X-Vault-Namespace": "serie", "X-Vault-Token": grant},
                    **({"json": {"audience": spec["aud"]}} if write else {}))


def issue(state, route, net, vault, *, inspect_only=False, experiment=None):
    if route not in ROUTES:
        raise ValueError("Ruta de inferencia desconocida.")
    provider, mode = route.split("-")
    cfg = json.loads((state / "frontier.json").read_text())
    classifier = trazas.stage.get()=="classifier"
    if classifier and route not in cfg.get("classifiers", {}):
        raise RuntimeError("Falta la identidad del clasificador")
    key = provider + ("-classifier" if classifier else "")
    agent = cfg["agents"][key]
    spec = cfg["classifiers" if classifier else "routes"][route]
    name = "serie-llm-" + key
    trace = trazas.actual.get()
    mapping = spec.get("mapping", {})
    if trace and trazas.stage.get():
        context = dict(agent_name=name, policy=name, client_id_hash=digest(agent["id"]),
                       entity_id=agent.get("entity_id"), model=agent["model"],
                       subject=spec.get("sub"), audience=spec.get("aud"),
                       issuer_path=spec.get("iss","").partition("/v1/")[2],
                       service_account=mapping.get("service_account_id"),
                       federation_rule=mapping.get("federation_rule_id") or mapping.get("identity_provider_id"))
        trace.context = {k:v for k,v in context.items() if v}
    if classifier and (agent["id"] == cfg["agents"][provider]["id"] or spec["path"] == cfg["routes"][route]["path"]):
        raise RuntimeError("Se requieren roles y clientes de Verify independientes")
    if classifier and provider != "xai" and mapping.get("service_account_id") == cfg["routes"][route]["mapping"].get("service_account_id"):
        raise RuntimeError("La cuenta de clasificación debe ser independiente.")
    if not inspect_only and not all(spec.get("mapping", {}).values()):
        raise RuntimeError("Falta configurar la federación.")
    path = spec["path"]
    write = mode == "spiffe"
    rar = [{"type": "vault:path_access", "path": path, "capabilities": ["update" if write else "read"]}]
    grant = call(net, "verify", route + " · RAR", "POST", cfg["tenant"] + "/oauth2/token",
                 auth=(agent["id"], agent["secret"]), data={"grant_type": "client_credentials",
                 "scope": "openid", "authorization_details": json.dumps(rar)})["access_token"]
    # Verify returned the grant over TLS. Vault verifies the signature and Agent Registry policies.
    claims = jwt.decode(grant, options={"verify_signature": False})
    if (claims.get("iss") != cfg["tenant"] + "/oauth2" or claims.get("sub") != agent["id"]
            or claims.get("actor-token") or claims.get("exp", 0) <= time.time() + 30
            or claims.get("authorization_details") != rar):
        raise RuntimeError("Verify devolvió un permiso de inferencia inesperado.")
    started = time.time()
    result = mint(vault, route, spec, name, grant, rar)
    if experiment is not None:
        experiment.issued(grant, claims, result)
    if provider == "xai":
        if trace and trazas.stage.get():
            trace.context.update({k:v for k,v in trace.llamadas[-1].items() if k in ("api_key_id","ttl","lease_hash")})
        if not result.get("lease_id", "").startswith(path + "/"):
            raise RuntimeError("Lease xAI inválido.")
        if inspect_only:
            if not result["data"].get("api_key") or result["lease_duration"] <= 0:
                raise RuntimeError("Credencial xAI inválida")
            return dict(route=route, path=path, ttl=result["lease_duration"], renewable=result.get("renewable"))
        return agent["model"], result["data"]["api_key"], started + result["lease_duration"]

    assertion = result["data"]["token"]
    keys = call(vault, "vault", mode + " · JWKS", "GET", VAULT + "serie/" + spec["keys"])
    kid = jwt.get_unverified_header(assertion)["kid"]
    key = jwt.PyJWKSet.from_dict(keys)[kid]
    claims = jwt.decode(assertion, key.key, algorithms=["RS256"], issuer=spec["iss"],
                        audience=spec["aud"], options={"require": ["iat", "exp", "sub", "iss", "aud"]})
    if claims["sub"] != spec["sub"] or claims["aud"] not in (spec["aud"], [spec["aud"]]) or (
            write and not claims.get("jti")):
        raise RuntimeError("Identidad de inferencia inesperada.")
    if trace and trazas.stage.get():
        trace.context["ttl"] = claims["exp"] - claims["iat"]
        if claims.get("jti"):
            trace.context["jti_hash"] = digest(claims["jti"])
    if inspect_only:
        return dict(route=route, path=path, kid=kid, sub=claims["sub"], aud=claims["aud"], iss=claims["iss"],
                    ttl=claims["exp"]-claims["iat"], jti=bool(claims.get("jti")))
    if provider == "openai":
        response = call(net, provider, route + " · Token exchange", "POST",
                        "https://auth.openai.com/oauth/token", spec=spec, json={
                            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                            "subject_token": assertion, **spec["mapping"]})
        expires = min(response["expires_at"], claims["exp"])
    else:
        response = call(net, provider, route + " · JWT bearer", "POST",
                        "https://api.anthropic.com/v1/oauth/token", spec=spec, headers={"anthropic-version": "2023-06-01"},
                        json={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                              "assertion": assertion, **spec["mapping"]})
        if response.get("scope") != "workspace:inference":
            raise RuntimeError("Alcance de Claude inesperado.")
        expires = started + response["expires_in"]
    if provider == "openai" and response.get("scope") != "api.model.chat_completions.request":
        raise RuntimeError("Alcance de OpenAI inesperado.")
    if trace and trazas.stage.get() and response.get("scope") in ("workspace:inference","api.model.chat_completions.request"):
        trace.context["scope"] = response["scope"]
    if response["token_type"].lower() != "bearer":
        raise RuntimeError("Tipo de token inesperado.")
    return agent["model"], response["access_token"], expires


def credential(state, route, net, vault):
    """Return the credential of this phase, issuing a new one when the cached one is close to expiry.

    The key includes the phase and the whole configuration: a classifier never receives the agent's
    credential, and ./demo.sh frontier invalidates everything issued with the previous identities.
    """
    raw = (state / "frontier.json").read_bytes()
    if not json.loads(raw).get("reuse", True):
        return None, issue(state, route, net, vault)
    key = (str(state), route, trazas.stage.get() == "classifier", hashlib.sha256(raw).hexdigest())
    now = time.time()
    for old, (grant, *_) in list(_cache.items()):
        if grant[2] <= now:
            _cache.pop(old, None)
    trace = trazas.actual.get()
    grant, context, origin = _cache.get(key, (None, {}, None))
    if grant and grant[2] > now + REUSE_MARGIN:
        if trace:
            trace.context = {**context, "issued_trace": origin}
        return key, grant
    grant = issue(state, route, net, vault)
    _cache[key] = (grant, dict(getattr(trace, "context", {})), trace.id if trace else None)
    return key, grant


def inspect_identity(state, route):
    """Emit a credential and return only public metadata for the notebooks."""
    with httpx.Client(trust_env=False, timeout=25) as net, httpx.Client(
            trust_env=False, timeout=15, verify=ssl.create_default_context(cafile=state / "vault.ca")) as vault:
        return issue(state, route, net, vault, inspect_only=True)


class Inference:
    cache_key = None

    def send(self, request, **kwargs):
        path = "/v1/messages" if self.provider == "claude" else "/v1/chat/completions"
        if request.method != "POST" or str(request.url) != "https://" + HOSTS[self.provider] + path:
            raise RuntimeError("Destino de inferencia inesperado.")
        if time.time() + 10 >= self.expires:
            raise RuntimeError("Credencial de inferencia caducada.")
        request.headers.pop("x-api-key", None)
        request.headers["authorization"] = "Bearer " + self.bearer
        kwargs["follow_redirects"] = False
        with trazas.paso(self.provider, phase.get() + " · " + self.route, "POST " + path, step_kind="Inferencia",
                         token_hash=digest(self.bearer), **({"observing": True} if getattr(self, "experiment", False) else {})) as step:
            try:
                response = super().send(request, **kwargs)
                trazas.recibir(step, response)
                if response.status_code in (400, 401, 403):
                    # El proveedor puede haberla revocado. La siguiente pregunta emitirá otra.
                    _cache.pop(self.cache_key, None)
                identity = step["identity"] = dict(provider_request_id=request_id(response))
                if self.provider == "xai" and response.status_code == 400 and response.is_stream_consumed:
                    # xAI may include a key fragment in its error. Keep only the recognised reason.
                    try:
                        if str(response.json().get("error", "")).lower().startswith("incorrect api key provided"):
                            identity["reason"] = "invalid_api_key"
                            if "captura" in step:
                                step["captura"]["http"]["response"]["body"] = {"error": "Incorrect API key provided …"}
                    except (ValueError, AttributeError):
                        pass
                if response.is_stream_consumed and response.is_success:
                    try:
                        usage = response.json().get("usage") or {}
                        for key, alt in (("input_tokens","prompt_tokens"),("output_tokens","completion_tokens")):
                            value = usage.get(key, usage.get(alt))
                            if type(value) is int:
                                identity[key] = value
                    except (ValueError, AttributeError, httpx.ResponseNotRead):
                        pass
                if "captura" in step:
                    capture = step["captura"]
                    try:
                        capture["messages"] = evidencia.mensajes_llm(request, response, self.bearer)
                    except (ValueError, TypeError, RecursionError):
                        capture["messages"] = []
                    ref = evidencia.referencia(self.bearer, "request.headers.Authorization", capture["tokens"])
                    capture["http"]["request"]["headers"]["Authorization"] = "Bearer " + ref
                return response
            except (httpx.HTTPError, httpx2.HTTPError):
                raise RuntimeError("Error de transporte de inferencia.") from None
            finally:
                request.headers.pop("authorization", None)


class Completions(Inference, httpx.Client):
    pass


class Messages(Inference, httpx2.Client):
    pass


@contextmanager
def model_for(state, route, *, transport=None, messages_transport=None, observe=None, reuse=False, experiment=None):
    if route not in ROUTES:
        raise ValueError("Ruta de inferencia desconocida.")
    client_type = Messages if route.startswith("claude-") else Completions
    with httpx.Client(trust_env=False, timeout=25, transport=transport) as net, \
         httpx.Client(trust_env=False, timeout=15, verify=ssl.create_default_context(cafile=state / "vault.ca"), transport=transport) as vault, \
         client_type(trust_env=False, transport=messages_transport if client_type is Messages else transport) as client:
        # Las pruebas y los notebooks emiten siempre. Solo el chat reutiliza.
        if experiment is not None:
            client.experiment = True
            key, grant = None, issue(state, route, net, vault, experiment=experiment)
        else:
            key, grant = credential(state, route, net, vault) if reuse else (None, issue(state, route, net, vault))
        name, token, expires = grant
        if not isinstance(token, str) or not token or expires <= time.time() + 30:
            raise RuntimeError("Credencial de inferencia inválida.")
        if observe:
            client.event_hooks["request"].append(observe)
        client.provider, client.cache_key = route.split("-")[0], key
        client.route, client.bearer, client.expires = route, token, expires
        params = dict(model=name, api_key="runtime", http_client=client, max_retries=0, timeout=40,
                      base_url="https://" + HOSTS[client.provider])
        try:
            if client.provider == "claude":
                yield ChatAnthropic(**params, max_tokens=1024)
            else:
                params["base_url"] += "/v1"
                if client.provider == "openai":
                    params.update(opciones_openai(name))
                yield ChatOpenAI(**params, use_responses_api=False, max_completion_tokens=1024)
        finally:
            client.bearer = ""
