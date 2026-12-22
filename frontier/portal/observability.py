"""One redacted question/answer pair per chat turn. Child runs carry metadata only."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import BoundedSemaphore
from uuid import UUID, uuid4

import httpx

POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="lumen-export")
SLOTS = BoundedSemaphore(16)
PROJECT = re.compile(r"https://(?:eu[.])?smith[.]langchain[.]com/o/[0-9a-f-]{36}/(?:a/[a-zA-Z0-9_-]+/)?projects/p/[0-9a-f-]{36}")
LABEL = {"classifier": "Clasificador", "agent": "Deep Agent", "consultar_planes": "consultar_planes",
         "consultar_solicitudes": "consultar_solicitudes", "preparar_solicitud": "preparar_solicitud"}
SERVICES = {"verify": "IBM Verify", "vault": "Vault", "mysql": "MySQL",
            "openai": "OpenAI", "claude": "Claude", "xai": "xAI"}


def configuration(state):
    reader = json.loads((state/"tracing-reader.json").read_text())
    with httpx.Client(base_url="https://127.0.0.1:28443/v1/", verify=str(state/"vault.ca"),
                      headers={"X-Vault-Namespace":"serie"}, timeout=5, trust_env=False) as vault:
        token = vault.post("auth/serie-inspector/login", json=reader).raise_for_status().json()["auth"]["client_token"]
        return vault.get("secrets/data/serie/langsmith", headers={"X-Vault-Token":token}).raise_for_status().json()["data"]["data"]


def runs(trace, project):
    root = str(UUID(trace.id))
    result = []
    shared = {"lumen_trace_id":trace.id, "thread_id":trace.thread, "route":trace.route}

    def add(name, kind, start, end, failed, metadata, parent=None):
        ident = str(uuid4()) if parent else root
        dt = datetime.fromtimestamp(start/1000, timezone.utc)
        order = dt.strftime("%Y%m%dT%H%M%S%fZ") + ident
        run = dict(id=ident, trace_id=root, name=name, run_type=kind, session_name=project,
                   start_time=dt.isoformat(), end_time=datetime.fromtimestamp(end/1000, timezone.utc).isoformat(),
                   inputs={}, outputs={}, extra={"metadata":{**shared, **metadata}}, dotted_order=order)
        if parent:
            run.update(parent_run_id=parent["id"], dotted_order=parent["dotted_order"]+"."+order)
        if failed:
            run["error"] = "Operation failed"
        result.append(run)
        return run

    start = trace.inicio_ms
    end = start + round((trace.fin - trace.inicio)*1000)
    turn = add("Lumen · "+trace.route, "chain", start, end, trace.error, {"decision":trace.decision})
    if trace.question is not None:
        turn["inputs"] = {"question": trace.question}
    if trace.answer is not None:
        turn["outputs"] = {"answer": trace.answer}
    groups = {}
    for call in trace.llamadas:
        phase = call.get("phase")
        if phase in LABEL and call["target"] in SERVICES:
            groups.setdefault(phase, []).append(call)
    agent_run = turn
    for phase, calls in groups.items():
        tool = phase not in ("agent", "classifier")
        parent = agent_run if tool else turn
        first = start + min(c["offset_ms"] for c in calls)
        last = start + max(c["offset_ms"] + (c["duration_ms"] or 0) for c in calls)
        group = add(LABEL[phase], "tool" if tool else "chain", first, end if phase == "agent" else last,
                    any(c["state"]=="error" for c in calls), {"phase":phase}, parent)
        if phase == "agent":
            agent_run = group
        for c in calls:
            meta = {k:c[k] for k in ("http_status","request_id","vault_path","phase","provider_request_id",
                    "workload","api_key_id","service_account","entity_id","federation_rule","model","subject",
                    "issuer_path","audience","client_id_hash","scope","jti_hash","token_hash","lease_hash",
                    "ttl","issued_trace","policy","agent_name","input_tokens","output_tokens","step_kind") if c.get(k) is not None}
            meta["lumen_step_id"] = c["id"]
            when = start + c["offset_ms"]
            kind = c.get("step_kind", "Delegación" if c["target"]=="verify" else "Datos")
            add(SERVICES[c["target"]]+" · "+kind, "llm" if kind=="Inferencia" else "chain",
                when, when+(c["duration_ms"] or 0), c["state"]=="error", meta, group)
    return result


def deliver(state, trace):
    try:
        cfg = configuration(state)
        url = cfg["url"]
        if not PROJECT.fullmatch(url):
            raise ValueError("Invalid LangSmith project")
        base = "https://eu.api.smith.langchain.com" if url.startswith("https://eu.") else "https://api.smith.langchain.com"
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.post(base+"/runs/batch", headers={"x-api-key":cfg["key"]},
                                   json={"post":runs(trace,cfg["project"])})
            response.raise_for_status()
        trace.export = {"status":"sent", "url":url+"/r/"+str(UUID(trace.id))+"?poll=true"}
    except Exception as exc:
        trace.export = {"status":"error","code":exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else 0}
    finally:
        SLOTS.release()


def submit(state, trace):
    if not (state/"tracing-reader.json").is_file():
        return
    if not SLOTS.acquire(blocking=False):
        trace.export = {"status":"busy"}
        return
    trace.export = {"status":"pending"}
    try:
        POOL.submit(deliver, state, trace)
    except RuntimeError:
        SLOTS.release()
        trace.export = {"status":"error"}
