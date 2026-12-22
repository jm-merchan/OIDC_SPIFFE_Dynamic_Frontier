"""Proyección de intercambios HTTP observados para el inspector local de Lumen."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import requests

OCULTO = "[redacted]"
SIN_LECTURA = "[body not buffered]"
LIMITE = 128 * 1024
CORTADO = "[capture limit]"
RUTAS = {
    "xai/creds/lumen-classifier", "identity/oidc/token/serie-llm-openai-classifier",
    "identity/oidc/token/serie-llm-claude-classifier", "spiffe/role/serie-llm-openai-classifier/mintjwt",
    "spiffe/role/serie-llm-claude-classifier/mintjwt",
    "xai/creds/lumen", "identity/oidc/token/serie-llm-openai", "identity/oidc/token/serie-llm-claude",
    "spiffe/role/serie-llm-openai/mintjwt", "spiffe/role/serie-llm-claude/mintjwt",
    "database/creds/chatbot-readonly", "database/creds/chatbot-readwrite",
    "transit/encrypt/lumen-applications", "transit/decrypt/lumen-applications",
    "transform/encode/lumen-dni", "transform/encode/lumen-iban",
    "transform/decode/lumen-dni", "transform/decode/lumen-iban",
    "database/creds/serie-aprobacion", "transit/encrypt/serie-lab", "kv/data/permitido", "kv/data/restringido",
    "auth/token/revoke-oauth", "identity/entity/name/serie-lab-agente",
    "auth/serie-llm-lab/login", "agent-registry/registration/display-name/serie-llm-openai",
    "agent-registry/registration/display-name/serie-llm-claude", "agent-registry/registration/display-name/serie-llm-xai",
    "auth/serie-lab-operador/login", "identity/entity-alias",
    "agent-registry/register", "agent-registry/registration/display-name/serie-lab-agente",
    "sys/policies/acl/serie-lab-agente",
    "identity/entity/name/serie-lab-lector", "agent-registry/registration/display-name/serie-lab-lector",
    "auth/serie-registro-operador/login", "sys/leases/lookup", "sys/leases/revoke",
}
CAMPOS_TOKEN = {"access_token", "actor_token", "subject_token", "id_token", "refresh_token", "client_token"}
PARAMETROS = {"plaintext", "key_version", "batch_input","transformation","ciphertext","context"}
SINTETICOS = {"bHVtZW4tcmFyLWFwcHJvdmVk","bHVtZW4tcmFyLWJsb2NrZWQ=","bHVtZW4tcmFyLW90aGVy"}
CAPACIDADES = {"read", "update", "deny", "create", "delete", "list", "patch", "sudo"}
TIPOS_OAUTH = {
    "urn:openid:params:grant-type:ciba", "authorization_code", "client_credentials", "refresh_token", "Bearer", "bearer",
    "urn:ietf:params:oauth:grant-type:token-exchange",
    "urn:ietf:params:oauth:token-type:access_token",
    "urn:ietf:params:oauth:token-type:id_token",
}
CABECERAS = {s.lower(): s for s in (
    "Authorization", "X-Vault-Token", "X-Vault-Namespace", "Content-Type",
    "Content-Length", "traceparent", "Accept", "Cookie", "Set-Cookie", "X-Request-Id",
)}


def entero(valor):
    if type(valor) is int and abs(valor) < 2**53:
        return valor
    if isinstance(valor, str) and re.fullmatch(r"[0-9]{1,14}", valor):
        return valor
    return OCULTO


def huella(valor):
    return hashlib.sha256(valor.encode("utf-8", errors="replace")).hexdigest()


def identificador(valor):
    """Los IDs de SCIM, UUID y clientes de la serie son metadatos de la llamada."""
    if not isinstance(valor, str) or not valor:
        return OCULTO
    if (re.fullmatch(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", valor)
            or re.fullmatch(r"(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]{10}", valor)
            or valor in {"alice", "bob", "serie-agente", "serie-lab-agente"}):
        return valor
    return "sha256:" + huella(valor)


def origen_verify(valor):
    if not isinstance(valor, str):
        return OCULTO
    try:
        u = urlsplit(valor)
        if (u.scheme == "https" and u.hostname and re.fullmatch(r"[a-z0-9-]+\.verify\.ibm\.com", u.hostname)
                and u.path in {"", "/oauth2", "/oauth2/token", "/oauth2/ciba"} and not u.username and not u.password
                and not u.query and not u.fragment and u.port in {443, None}):
            return f"https://{u.netloc}{u.path}"
    except ValueError:
        pass
    return OCULTO


def scope(valor):
    # También se mantiene la forma de lista cuando el emisor la utiliza.
    if isinstance(valor, list):
        return [scope(v) for v in valor[:12] if isinstance(v, str)]
    if isinstance(valor, str) and len(valor) <= 128 and set(valor.split()) <= {"openid", "email", "profile", "offline_access"}:
        return valor
    return OCULTO


def rar(valor):
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except (ValueError, RecursionError):
            return OCULTO
    if not isinstance(valor, list):
        return OCULTO
    resultado = []
    for entrada in valor[:16]:
        if not isinstance(entrada, dict):
            resultado.append(OCULTO)
            continue
        fila = {}
        for k, v in entrada.items():
            if k == "type":
                fila[k] = v if v == "vault:path_access" else OCULTO
            elif k == "path":
                fila[k] = v if isinstance(v, str) and v in RUTAS else OCULTO
            elif k == "capabilities" and isinstance(v, list):
                fila[k] = [c if isinstance(c, str) and c in CAPACIDADES else OCULTO for c in v[:12]]
            elif k == "required_parameters" and isinstance(v, list):
                fila[k] = [p if isinstance(p, str) and p in PARAMETROS else OCULTO for p in v[:12]]
            elif k in {"allowed_parameters", "denied_parameters"} and isinstance(v, dict):
                fila[k] = {p: [valor_parametro(p,a) for a in valores[:12]]
                           for p, valores in v.items() if p in PARAMETROS and isinstance(valores, list)}
        resultado.append(fila)
    if len(valor) > 16:
        resultado.append(CORTADO)
    return resultado


def valor_parametro(campo, valor):
    if campo == "key_version":
        return entero(valor)
    if isinstance(valor,str):
        if campo == "plaintext" and valor in SINTETICOS:
            return valor
        if campo == "ciphertext" and valor.startswith("vault:v"):
            return "sha256:"+huella(valor)
    return OCULTO


def token_observado(valor, lugar, tokens, spec=None):
    if not isinstance(valor, str) or not valor or len(valor) > LIMITE:
        return OCULTO
    firma = huella(valor)
    cabecera, claims = {}, {}
    partes = valor.split(".")
    # Una referencia opaca sigue siendo correlacionable. La inspección de JWT nunca autentica.
    if len(partes) == 3 and all(re.fullmatch(r"[A-Za-z0-9_-]+", p) for p in partes[:2]):
        try:
            h, c = [json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))) for p in partes[:2]]
        except (ValueError, UnicodeError, RecursionError):
            h, c = {}, {}
        if isinstance(h, dict) and isinstance(c, dict):
            for k, v in h.items():
                if k == "alg" and isinstance(v, str) and re.fullmatch(r"(?:RS|ES|PS|HS)(?:256|384|512)|EdDSA", v):
                    cabecera[k] = v
                elif k == "typ" and v in ("JWT", "at+jwt"):
                    cabecera[k] = v
                elif k == "kid":
                    cabecera[k] = identificador(v)
            for k, v in c.items():
                if spec and k in {"iss", "sub", "aud"} and spec.get(k) and v in (spec[k], [spec[k]]):
                    claims[k] = v
                elif k in {"sub", "azp", "client_id", "jti"}:
                    claims[k] = identificador(v)
                elif k in {"iat", "nbf", "exp", "auth_time"}:
                    claims[k] = v if isinstance(v, float) and math.isfinite(v) and abs(v) < 2**53 else entero(v)
                elif k == "iss":
                    claims[k] = origen_verify(v)
                elif k == "aud":
                    def audiencia(a):
                        url = origen_verify(a)
                        return identificador(a) if url == OCULTO else url
                    claims[k] = [audiencia(a) for a in v[:8]] if isinstance(v, list) else audiencia(v)
                elif k in {"actor-token", "act", "may_act"} and isinstance(v, dict):
                    claims[k] = {n: identificador(a) for n, a in v.items() if n in {"sub", "client_id"}}
                elif k == "scope":
                    claims[k] = scope(v)
                elif k == "groups" and isinstance(v, list):
                    claims[k] = [g if isinstance(g, str) and g in {"vault-agentic-serie-writers",
                                 "vault-agentic-serie-supervisors"} else identificador(g) for g in v[:12]]
                elif k == "authorization_details":
                    claims[k] = rar(v)
    if len(json.dumps(claims)) > 4096 and "authorization_details" in claims:
        claims["authorization_details"] = CORTADO
    tokens.append(dict(location=lugar, sha256=firma, header=cabecera, claims=claims))
    return "sha256:" + firma


def servicio_y_url(request):
    try:
        u = urlsplit(str(request.url))
        host = u.hostname or ""
        sufijo = "?" + OCULTO if u.query else ""
        provider = {("api.openai.com", "/v1/chat/completions"): "openai",
                    ("api.x.ai", "/v1/chat/completions"): "xai",
                    ("api.anthropic.com", "/v1/messages"): "claude"}.get((host, u.path))
        if provider and u.scheme == "https" and u.port in {443, None}:
            return provider, f"https://{u.netloc}{u.path}{sufijo}" if not u.username and not u.password else OCULTO, u.path
        if u.path in ("/oauth2/token","/oauth2/ciba") and origen_verify("https://" + host + u.path) != OCULTO and u.scheme == "https" and u.port in {443, None}:
            return "verify", "https://" + host + u.path + sufijo, u.path
        if u.scheme == "https" and host in {"127.0.0.1", "localhost"} and u.port == 28443 and u.path.startswith("/v1/"):
            ruta = u.path.removeprefix("/v1/")
            return "vault", f"https://{host}:28443/v1/" + (ruta if ruta in RUTAS else OCULTO) + sufijo, ruta
    except ValueError:
        pass
    return "", OCULTO, ""


def headers(origen, servicio, lado, tokens):
    salida = {}
    for clave, valor in origen.items():
        k = CABECERAS.get(clave.lower())
        if not k:
            continue
        v = OCULTO
        if not isinstance(valor, str):
            salida[k] = OCULTO
            continue
        if k == "X-Vault-Token" and servicio == "vault" and lado == "request":
            v = token_observado(valor, "request.headers.X-Vault-Token", tokens)
        elif k == "Authorization":
            esquema = valor.partition(" ")[0].lower()
            if esquema in {"bearer", "basic"}:
                v = esquema.capitalize() + " " + OCULTO
        elif k == "X-Vault-Namespace" and valor in {"serie", "serie-lab"}:
            v = valor
        elif k == "Content-Length":
            v = entero(valor)
        elif k in {"Accept", "Content-Type"} and re.fullmatch(
                r"(?:application/(?:json|x-www-form-urlencoded)|text/(?:event-stream|plain)|\*/\*)(?:;\s*charset=utf-8)?", valor, re.I):
            v = valor
        elif k == "traceparent" and lado == "request" and re.fullmatch(r"00-(?!0{32}-)[0-9a-f]{32}-(?!0{16}-)[0-9a-f]{16}-01", valor):
            v = valor
        elif k == "X-Request-Id":
            v = identificador(valor)
        salida[k] = v
    return salida


def cuerpo_buffer(objeto, es_peticion):
    # requests.Response.content podría consumir el socket. En ambos clientes solo miramos bytes ya materializados.
    if isinstance(objeto, requests.Response):
        contenido = getattr(objeto, "_content", False)
        if contenido is False:
            return SIN_LECTURA
    elif isinstance(objeto, requests.PreparedRequest):
        contenido = objeto.body
    else:
        try:
            contenido = objeto.content
        except (httpx.RequestNotRead, httpx.ResponseNotRead, httpx2.RequestNotRead, httpx2.ResponseNotRead):
            return SIN_LECTURA
    if contenido is None or contenido == b"" or contenido == "":
        return None
    if not isinstance(contenido, (bytes, str)):
        return SIN_LECTURA
    if len(contenido) > LIMITE:
        return CORTADO
    try:
        if es_peticion and objeto.headers.get("Content-Type", "").lower().startswith("application/x-www-form-urlencoded"):
            if isinstance(contenido, bytes):
                contenido = contenido.decode("ascii")
            campos = parse_qs(contenido, keep_blank_values=True, max_num_fields=48)
            return {k: v[0] if len(v) == 1 else v for k, v in campos.items()}
        return json.loads(contenido)
    except (ValueError, UnicodeError, RecursionError):
        return OCULTO


def datos_verify(datos, lado, tokens):
    salida = {}
    for k, v in datos.items():
        if k in CAMPOS_TOKEN:
            salida[k] = token_observado(v, f"{lado}.body.{k}", tokens)
        elif k in {"grant_type", "token_type", "subject_token_type", "actor_token_type", "requested_token_type", "issued_token_type"}:
            salida[k] = v if isinstance(v, str) and v in TIPOS_OAUTH else OCULTO
        elif k == "authorization_details":
            salida[k] = rar(v)
        elif k == "scope":
            salida[k] = scope(v)
        elif k == "auth_req_id" or k == "login_hint":
            salida[k] = OCULTO
        elif k == "prompt" and lado == "request" and v == "consent":
            salida[k] = v
        elif k == "binding_message":
            salida[k] = v if isinstance(v,str) and re.fullmatch(r"Lumen serie [a-f0-9]{8} [a-f0-9]{6}",v) else OCULTO
        elif k == "error" and isinstance(v,str) and v in {"authorization_pending","slow_down","access_denied","expired_token","invalid_grant","invalid_binding_message","unauthorized_client","invalid_request"}:
            salida[k] = v
        elif k in {"interval", "requested_expiry", "expires_in", "refresh_token_expires_in"}:
            salida[k] = entero(v)
        elif k == "client_id":
            salida[k] = identificador(v)
        elif k in {"code", "client_secret", "code_verifier", "state", "nonce", "error_description", "error"}:
            salida[k] = OCULTO
        elif k == "redirect_uri":
            salida[k] = v if v in ("http://localhost:28088/auth/callback", "http://127.0.0.1:28088/auth/callback") else OCULTO
    return salida


_PRIVATE = re.compile(
    r"(?i)\b(?:bearer\s+\S+|(?:sk-|xai-|hvs\.|hvb\.|eyJ)[\w./+=-]{6,}|"
    r"ES(?:[ -]?\d){22}|(?:\d{8}|[XYZ]\d{7})[A-Z]|[\w.+-]+@[\w.-]+\.\w+)\b"
    r"|(?:password|client_secret|api[_-]?key|access_token|authorization)[\"']?\s*[:=]\s*[\"']?[^\s,}]+"
)


def texto_eval(text, subject, token):
    """Redact chat text before it is attached to a root run. Never serialize the session."""
    for value in (token, subject):
        if value:
            text = text.replace(value, OCULTO)
    text = _PRIVATE.sub(OCULTO, text)
    return _EVAL_PRIVATE.sub(OCULTO, text)


_EVAL_PRIVATE = re.compile(
    r"(?i)\b(?:alice|bob)\b|ES[•*]{2}(?: [•*]{4}){3} \d{4}|[•*]{6}\d{2}[A-Z]"
    r"|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b"
    r"|\b(?:lsv2_|ls__|lsk_|hvr\.|hvb\.|hvs\.|sk-|xai-|sess-)[\w./+=-]+"
    r"|\b(?:basic|bearer)\s+\S+"
    r"""|(?:contraseña|password|token|secret|api[ _-]?key|clave|cookie)["']?\s*[:=]\s*["']?[^\s,}]+"""
    r"|(?<!\w)(?:\+34[ -]?)?[6789](?:[ -]?\d){8}(?!\w)"
    r"|[A-Za-z0-9_=-]{32,}"
)


def mensajes_llm(request, response, bearer):
    """Solo para la evidencia privada del paso. Nunca incluir bloques de razonamiento."""
    sent = cuerpo_buffer(request, True)
    received = cuerpo_buffer(response, False)
    rows = []

    def add(role, text):
        if not isinstance(text, str) or not text:
            return
        if bearer:
            text = text.replace(bearer, OCULTO)
        text = _PRIVATE.sub(OCULTO, text)
        rows.append(dict(role=role, text=text[:32768] + (CORTADO if len(text) > 32768 else "")))

    def tool(name, args):
        if isinstance(name, str) and re.fullmatch(r"[\w.-]{1,100}", name):
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except (ValueError, RecursionError):
                    args = OCULTO
            if isinstance(args, dict):
                if name == "Ambito" and isinstance(args.get("peticiones"), list):
                    args = {"peticiones": [{k: entry[k] for k in ("fragmento", "operacion")
                                            if isinstance(entry.get(k), str)}
                                           for entry in args["peticiones"] if isinstance(entry, dict)]}
                else:
                    args = {k: v if k == "tarifa" and isinstance(v, str) else OCULTO for k, v in args.items()}
            else:
                args = OCULTO
            add("tool_call", name + "\n" + json.dumps(args, ensure_ascii=False, indent=2))

    def message(role, content):
        if isinstance(content, str):
            add(role, content)
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    add(role, block.get("text"))
                elif block.get("type") == "tool_use":
                    tool(block.get("name"), block.get("input"))

    if isinstance(sent, dict):
        message("system", sent.get("system"))
        for item in sent.get("messages") or []:
            if isinstance(item, dict) and item.get("role") in ("system", "developer", "user", "assistant", "tool"):
                message(item["role"], item.get("content"))
        for item in sent.get("tools") or []:
            if isinstance(item, dict):
                spec = item.get("function", item)
                if isinstance(spec, dict):
                    fields = {k: spec[k] for k in ("name", "description", "parameters", "input_schema") if k in spec}
                    add("tools", json.dumps(fields, ensure_ascii=False, indent=2))
        if sent.get("tool_choice"):
            add("tool_choice", json.dumps(sent["tool_choice"], ensure_ascii=False))
    if response.is_success and isinstance(received, dict):
        message("response", received.get("content"))
        for choice in received.get("choices") or []:
            msg = choice.get("message") if isinstance(choice, dict) else None
            if isinstance(msg, dict):
                message("response", msg.get("content"))
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function") if isinstance(call, dict) else None
                    if isinstance(fn, dict):
                        tool(fn.get("name"), fn.get("arguments"))
    return rows


def datos_modelo(datos):
    salida = {}
    for k in ("model", "usage"):
        if k == "model" and isinstance(datos.get(k), str):
            modelo = datos[k]
            salida[k] = modelo if re.fullmatch(r"(?:(?:grok|claude)-(?:haiku-|sonnet-|opus-)?[0-9.-]{1,18}|gpt-(?:3\.5-turbo|4o?|[45]\.[0-9]{1,2}|5)|o[134])(?:-(?:mini|nano|pro))?(?:-20[0-9]{2}-[0-9]{2}-[0-9]{2})?", modelo) else OCULTO
        if k == "usage" and isinstance(datos.get(k), dict):
            uso = datos[k]
            salida[k] = {n: entero(uso[n]) for n in ("prompt_tokens", "completion_tokens", "total_tokens", "input_tokens", "output_tokens") if n in uso}
    return salida


def datos_vault(datos, ruta, lab, tokens, lugar, cifrado_sintetico=False, nivel=0):
    """Sólo los valores de demostración conocidos se muestran en cuerpos del namespace de pruebas."""
    salida = {}
    for k, v in datos.items():
        if k == "errors" and isinstance(v, list):
            error = (r"(?:permission denied|invalid token|missing client token|agent with provided display_name does not exist"
                     r"|invalid request|OAuth credentials require the entity to have an agent registration"
                     r"|CEILING_POLICY_DENIED: Actor ceiling policy denied permission"
                     r"|RAR_PARAMETER_DENIED: Request parameters do not satisfy RAR constraints)")
            formato = rf"(?:{error}|[1-9] errors? occurred:(?:\s*\*\s*{error}){{1,4}})\s*"
            salida[k] = [s if isinstance(s, str) and len(s) <= 240 and re.fullmatch(formato, s, re.I)
                         else OCULTO for s in v[:4]]
        elif k == "request_id" or (k == "unique_id" and ruta == "auth/token/revoke-oauth"):
            salida[k] = identificador(v)
        elif k in {"lease_duration", "ttl", "version", "key_version", "exp"}:
            salida[k] = entero(v)
        elif k in {"disabled", "renewable", "destroyed", "optional_authorization_details", "no_default_ceiling_policy"} and type(v) is bool:
            salida[k] = v
        elif k == "display_name" and v in ("serie-llm-openai", "serie-llm-claude", "serie-llm-xai"):
            salida[k] = v
        elif k == "lease_id" and isinstance(v, str) and v.startswith("xai/creds/lumen/"):
            salida[k] = "sha256:" + huella(v)
        elif lab and k in {"id", "entity_id", "external_id", "canonical_id"}:
            salida[k] = identificador(v)
        elif lab and k in {"name", "display_name"}:
            salida[k] = v if v in ("serie-lab-agente","serie-lab-lector") else OCULTO
        elif lab and k in {"ceiling_policies", "policies", "token_policies", "group_ids"} and isinstance(v, list):
            salida[k] = [x if x in ("serie-lab-agente","serie-lab-operador","serie-lab-lectura","serie-lab-sin-datos","serie-registro-operador","default") else OCULTO for x in v[:12]]
        elif lab and k == "client_token" and ruta in {"auth/serie-registro-operador/login","auth/serie-lab-operador/login"} and lugar == "response.body.auth":
            salida[k] = token_observado(v, lugar + ".client_token", tokens)
        elif k == "plaintext":
            salida[k] = v if lab and ruta == "transit/encrypt/serie-lab" and v == "THVtZW4=" else valor_parametro(k,v)
        elif k == "context" and v == "ZGVtbw==":
            salida[k] = v
        elif k == "value" and v == "lumen-rar-synthetic-document":
            salida[k] = v
        elif k == "ciphertext" and ruta == "transit/decrypt/lumen-applications":
            salida[k] = valor_parametro(k,v)
        elif lab and k == "lease_id" and isinstance(v,str) and v.startswith("database/creds/chatbot-readonly/"):
            salida[k] = "sha256:"+huella(v)
        elif k == "ciphertext" and cifrado_sintetico:
            salida[k] = v if isinstance(v, str) and re.fullmatch(r"vault:v[0-9]{1,6}:[A-Za-z0-9+/=]{1,160}", v) else OCULTO
        elif k == "dato" and lab and ruta in {"kv/data/permitido", "kv/data/restringido"}:
            salida[k] = v if v == "Ejemplo de Lumen · " + ruta.rsplit("/", 1)[-1] else OCULTO
        elif k in {"batch_input", "batch_results", "aliases"} and isinstance(v, list) and nivel < 3:
            salida[k] = [datos_vault(x, ruta, lab, tokens, lugar + "." + k, cifrado_sintetico, nivel + 1) if isinstance(x, dict) else OCULTO for x in v[:8]]
        elif k in {"data", "metadata", "auth"} and isinstance(v, dict) and nivel < 3:
            salida[k] = datos_vault(v, ruta, lab, tokens, lugar + "." + k, cifrado_sintetico, nivel + 1)
        elif k == "issuer" and (ruta == "auth/token/revoke-oauth" or (lab and ruta == "identity/entity-alias")):
            salida[k] = origen_verify(v)
        elif k == "transformation":
            salida[k] = v if v in ("lumen-dni", "lumen-iban") else OCULTO
        elif k in {"username", "password", "value", "encoded_value", "decoded_value", "ciphertext", "lease_id", "role_id",
                   "secret_id", "client_token", "accessor", "data", "auth", "metadata", "warnings", "wrap_info"}:
            salida[k] = None if v is None else OCULTO
    return salida


def cuerpo(objeto, servicio, ruta, lab, lado, tokens, cifrado_sintetico=False):
    datos = cuerpo_buffer(objeto, lado == "request")
    if not isinstance(datos, dict):
        return datos if datos is None or (isinstance(datos, str) and datos in {SIN_LECTURA, CORTADO}) else OCULTO
    if servicio == "verify":
        return datos_verify(datos, lado, tokens)
    if servicio in ("openai","claude","xai"):
        return datos_modelo(datos)
    if servicio == "vault":
        return datos_vault(datos, ruta, lab, tokens, lado + ".body", cifrado_sintetico)
    return OCULTO


def intercambio(request, response):
    servicio, url, ruta = servicio_y_url(request)
    lab = servicio == "vault" and request.headers.get("X-Vault-Namespace") == "serie-lab"
    tokens = []
    peticion = dict(method=request.method if request.method in {"POST", "GET", "DELETE", "PUT", "PATCH", "LIST"} else OCULTO,
                    url=url, headers=headers(request.headers, servicio, "request", tokens),
                    body=cuerpo(request, servicio, ruta, lab, "request", tokens))
    respuesta = None
    if response is not None:
        prueba = False
        if lab and ruta == "transit/encrypt/serie-lab" and isinstance(peticion["body"], dict):
            datos = peticion["body"]
            if "batch_input" in datos:
                lote = datos["batch_input"]
                prueba = isinstance(lote, list) and 0 < len(lote) < 8 and all(
                    isinstance(item, dict) and item.get("plaintext") == "THVtZW4=" for item in lote)
            else:
                prueba = datos.get("plaintext") == "THVtZW4="
        respuesta = dict(status=response.status_code, headers=headers(response.headers, servicio, "response", tokens),
                         body=cuerpo(response, servicio, ruta, lab, "response", tokens, prueba))
    for mensaje in (peticion, respuesta):
        if mensaje is not None and len(json.dumps(mensaje["body"])) > 8192:
            mensaje["body"] = CORTADO
    return {"http": {"request": peticion, "response": respuesta}, "tokens": tokens}


def capturar(response):
    """Captura una respuesta con su propia petición preparada. Nunca consume un stream."""
    return intercambio(response.request, response)


def capturar_peticion(prepared_request):
    """Registra exclusivamente la petición observada cuando falla el transporte."""
    return intercambio(prepared_request, None)


def referencia(valor, lugar, tokens):
    """Opaque provider credentials are only ever represented by a digest."""
    if not isinstance(valor, str) or not valor:
        return OCULTO
    firma = huella(valor)
    tokens.append(dict(location=lugar, sha256=firma, header={}, claims={}))
    return "sha256:" + firma


# Error messages can interpolate a key, a tenant, an account or a request ID.
# Keep diagnostic vocabulary and known scope names, never arbitrary values.
_ERROR_WORDS = frozenset("""
a access account action actions active admin administrator all allowed an and any api
are assigned at authentication authorization authorized available bearer be been billing
by can cannot check completion configured contact correct could credentials current
denied developer do does enabled endpoint endpoints ensure error exceeded expired failed file files
for forbidden from get grant granted has have if in incorrect insufficient invalid is it
key keys lack lacks limit list listing manage member missing model models must necessary need needed
no not of on only operation or organization owner permission permissions please project
provided rate read reader request requested requests required requires resource restricted
right role roles scope scopes see service set team that the this to token tokens use used
user using valid verify was with workspace writer you your you're
acls ability accounts additional authenticate believe call calling configure console dashboard
enable enough execute how inference into least level log meet method mistake oauth one
perform performing policy requirement restrictions specify specified support sufficient teams
these try unauthorized unable unsupported update view viewer within workspaces write
api.files.read api.file.read api.models.read api.model.read workspace:inference workspace:developer
org:file_upload user:developer user:file_upload user:managed_agents user:managed_agents:connect
any_of anyof one_of oneof all_of allof https://console.x.ai https://console.x.ai/ console.x.ai
invalid_grant invalid_request unauthorized_client access_denied permission_error authentication_error
""".split())


def mensaje_error_llm(body, credential=""):
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    text = (error.get("message") if isinstance(error, dict) else
            body.get("error_description") or body.get("message") or error)
    if not isinstance(text, str) or not text or len(text) > 2048:
        return ""
    if credential:
        text = text.replace(credential, OCULTO)
    text = _PRIVATE.sub(OCULTO, text)

    def word(match):
        value = match.group().strip(".:'\"‘’\x60")
        return match.group() if value.lower() in _ERROR_WORDS else "…"

    text = re.sub(r"[^\s(),;!?]+", word, " ".join(text.split()))
    text = re.sub(r"(?:…\s*)+…", "…", text)
    return text if re.search("[a-z]", text, re.I) else ""


def captura_llm(target, request, response, spec):
    """Allowlist the actual requests and responses, including rejected exchanges."""
    tokens = []
    sent = cuerpo_buffer(request, True)
    received = cuerpo_buffer(response, False) if response is not None else None
    data = sent if isinstance(sent, dict) else {}
    result = received if isinstance(received, dict) else {}
    req = dict(method=request.method, url=str(request.url.copy_with(query=None)),
               headers=headers(request.headers, target, "request", tokens), body=None)
    reply = None
    if response is not None:
        reply = dict(status=response.status_code, headers=headers(response.headers, target, "response", tokens),
                     body=OCULTO if received is not None else None)
    if target == "verify":
        req["body"] = datos_verify(data, "request", tokens)
        if reply and result:
            reply["body"] = datos_verify(result, "response", tokens)
    elif target == "vault" and "X-Vault-Token" in request.headers:
        if data.get("audience") and data["audience"] == spec.get("aud"):
            req["body"] = {"audience": data["audience"]}
        if reply and response.is_success and isinstance(result.get("data"), dict):
            public = {}
            payload = result["data"]
            if "token" in payload:
                public["token"] = token_observado(payload["token"], "response.body.data.token", tokens, spec)
            if "api_key" in payload:
                public["api_key"] = referencia(payload["api_key"], "response.body.data.api_key", tokens)
            if "ttl" in payload:
                public["ttl"] = entero(payload["ttl"])
            reply["body"] = {"data": public}
            if "lease_duration" in result:
                reply["body"]["lease_duration"] = entero(result["lease_duration"])
            if type(result.get("renewable")) is bool:
                reply["body"]["renewable"] = result["renewable"]
    elif target == "vault":
        if reply and isinstance(result.get("keys"), list):
            reply["body"] = {"keys": [
                {"kid": identificador(k.get("kid")), **{f: k[f] for f, v in
                 (("alg", "RS256"), ("kty", "RSA"), ("use", "sig")) if k.get(f) == v}}
                for k in result["keys"][:32] if isinstance(k, dict)]}
    else:
        body = {}
        for field in ("grant_type", "subject_token_type"):
            if data.get(field) in ("urn:ietf:params:oauth:grant-type:token-exchange",
                                   "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "urn:ietf:params:oauth:token-type:jwt"):
                body[field] = data[field]
        for field in ("subject_token", "assertion"):
            if field in data:
                body[field] = token_observado(data[field], "request.body." + field, tokens, spec)
        for field in ("identity_provider_id", "service_account_id", "organization_id", "workspace_id", "federation_rule_id"):
            if field in data:
                body[field] = identificador(data[field])
        req["body"] = body
        if reply and result:
            safe = {k: entero(result[k]) for k in ("expires_in", "expires_at") if k in result}
            if result.get("token_type") in ("Bearer", "bearer"):
                safe["token_type"] = result["token_type"]
            if result.get("scope") in ("workspace:developer", "workspace:inference", "api.model.chat_completions.request"):
                safe["scope"] = result["scope"]
            if result.get("error") in ("invalid_grant", "invalid_request", "unauthorized_client", "access_denied"):
                safe["error"] = result["error"]
            if response.is_error and (message := mensaje_error_llm(result)):
                safe["message"] = message
            if response.is_success and "access_token" in result:
                safe["access_token"] = referencia(result["access_token"], "response.body.access_token", tokens)
            reply["body"] = safe or OCULTO
    return {"http": {"request": req, "response": reply}, "tokens": tokens}
