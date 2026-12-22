"""Use one fresh credential for both operations in each phase of the provider lab."""
import json
import re
import ssl

import httpx
import jwt

from . import evidencia, frontier, trazas
from .modelos import opciones_openai

PHASES = ("classifier", "agent")
PROMPT = "Responde OK."


def error_message(response, credential):
    # A successful listing may contain private files. Never read or store it.
    if not response.is_error:
        return ""
    data = bytearray()
    for chunk in response.iter_bytes(chunk_size=4096):
        data.extend(chunk)
        if len(data) > 16384:
            return ""
    try:
        return evidencia.mensaje_error_llm(json.loads(data), credential)
    except (ValueError, RecursionError):
        return ""


def confirmed_denial(provider, code, message):
    if code == 403:
        return True
    # An expired or invalid bearer can also yield a 401.
    return provider == "openai" and code == 401 and bool(re.search(
        r"\b(?:missing|insufficient|required) scopes?\b", message, re.I))


def request(net, provider, path, credential, payload=None):
    inference = payload is not None
    method = "POST" if inference else "GET"
    kind = "Inferencia" if inference else "Consulta adicional"
    headers = {"Authorization": "Bearer " + credential}
    if provider == "claude":
        headers["anthropic-version"] = "2023-06-01"
        if not inference:
            headers["anthropic-beta"] = "files-api-2025-04-14"
    url = "https://" + frontier.HOSTS[provider] + path
    with trazas.paso(provider, kind, method + " " + path, step_kind=kind,
                     token_hash=frontier.digest(credential), observing=not inference) as step:
        with net.stream(method, url, headers=headers, json=payload, follow_redirects=False) as response:
            code = step["http"] = response.status_code
            message = error_message(response, credential)
            ok = code == 200 if inference else confirmed_denial(provider, code, message)
            step["unexpected"] = not ok
            if "step_id" in step:
                tokens = []
                ref = evidencia.referencia(credential, "request.headers.Authorization", tokens)
                sent = {**headers, "Authorization": "Bearer " + ref}
                req = dict(method=method, url=url, headers=sent, body=payload)
                body = {"message": message} if message else evidencia.OCULTO
                if inference and code == 200:
                    response.read()
                    # Keep only the answer to the fixed prompt, never arbitrary generated text.
                    result = evidencia.cuerpo_buffer(response, False)
                    try:
                        answer = (result["content"][0]["text"] if provider == "claude"
                                  else result["choices"][0]["message"]["content"])
                        if isinstance(answer, str) and answer.strip().upper() in ("OK", "OK."):
                            body = {"content": answer.strip()}
                    except (KeyError, TypeError, IndexError):
                        pass
                reply = dict(status=code, headers=evidencia.headers(response.headers, provider, "response", tokens),
                             body=body)
                step["captura"] = {"http": {"request": req, "response": reply}, "tokens": tokens}
                step["identity"] = dict(provider_request_id=frontier.request_id(response))
            return code, ok


def probe(state, route, phase, *, transport=None):
    if route not in frontier.ROUTES or phase not in PHASES:
        raise ValueError("Ruta de inferencia desconocida.")
    provider = route.split("-")[0]
    marker = trazas.stage.set(phase)
    try:
        with httpx.Client(timeout=35, trust_env=False, transport=transport) as net, httpx.Client(
                verify=ssl.create_default_context(cafile=state / "vault.ca"),
                trust_env=False, timeout=15, transport=transport) as vault:
            model, credential, _ = frontier.issue(state, route, net, vault)
            claude = provider == "claude"
            endpoint = "/v1/messages" if claude else "/v1/chat/completions"
            payload = dict(model=model, messages=[dict(role="user", content=PROMPT)])
            payload["max_tokens" if claude else "max_completion_tokens"] = 24
            if provider == "openai":
                payload.update(opciones_openai(model))
            positive, ok = request(net, provider, endpoint, credential, payload)
            if not ok:
                raise RuntimeError(f"{route} · {phase} · HTTP {positive} en inferencia")
            other = "/v1/models" if provider == "xai" else "/v1/files?limit=1"
            negative, denied = request(net, provider, other, credential)
            if not denied:
                raise RuntimeError(f"{route} · {phase} · GET {other} · HTTP {negative} sin denegación confirmada")
            return endpoint, positive, other, negative
    finally:
        trazas.stage.reset(marker)


def execute(state, route, *, transport=None):
    trace = trazas.actual.get()
    outcomes = {}
    for phase in PHASES:
        try:
            probe(state, route, phase, transport=transport)
            outcomes[phase] = True
        except (RuntimeError, ValueError, KeyError, OSError, httpx.HTTPError, jwt.PyJWTError):
            # Preserve the steps already observed, even if issuance or inference failed.
            trace.error = True
            outcomes[phase] = False
    steps = []
    for call in trace.llamadas:
        row = {key: call[key] for key in ("phase", "target", "detail", "duration_ms", "token_hash",
                                          "scope", "agent_name", "ttl", "model") if key in call}
        capture = trace.capturas.get(call["id"], {})
        reply = capture.get("http", {}).get("response") or {}
        if call["step_kind"] == "Inferencia":
            row["prompt"] = PROMPT
        body = reply.get("body")
        if call["target"] in frontier.HOSTS and isinstance(body, dict):
            if body.get("message"):
                row["message"] = body["message"]
            if body.get("content"):
                row["answer"] = body["content"]
        steps.append(dict(row, operation=call["step_kind"], step_id=call["id"], http=call["http_status"]))
    return dict(trace=trace.id, route=route, phases=outcomes, ok=all(outcomes.values()), steps=steps)
