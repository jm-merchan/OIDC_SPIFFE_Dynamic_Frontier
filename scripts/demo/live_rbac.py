"""Opt-in positive + negative authorization checks on each credential, classifier and agent."""
import sys
import os
from pathlib import Path
import httpx

root = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/"frontier"))
from portal import frontier, trazas


def probe(state, route, phase):
    provider = route.split("-")[0]
    marker = trazas.stage.set(phase)
    try:
        with httpx.Client(timeout=35, trust_env=False) as net, httpx.Client(
                verify=str(state/"vault.ca"), trust_env=False, timeout=15) as vault:
            model, credential, _ = frontier.issue(state, route, net, vault)
            headers = {"Authorization":"Bearer "+credential}
            base = "https://"+frontier.HOSTS[provider]
            claude = provider == "claude"
            if claude:
                headers["anthropic-version"] = "2023-06-01"
            endpoint = "/v1/messages" if claude else "/v1/chat/completions"
            payload = dict(model=model, messages=[dict(role="user",content="Responde OK.")])
            payload["max_tokens" if claude else "max_completion_tokens"] = 24
            positive = net.post(base+endpoint,headers=headers,json=payload)
            if positive.status_code != 200:
                raise RuntimeError(f"{route} · {phase} · HTTP {positive.status_code} en inferencia")
            if claude:
                headers["anthropic-beta"] = "files-api-2025-04-14"
            other = "/v1/models" if provider=="xai" else "/v1/files?limit=1"
            with net.stream("GET",base+other,headers=headers) as res:
                if res.status_code not in (401,403):
                    hint = " · cambia la regla del agente a workspace:inference en Claude" if claude and phase=="agent" else ""
                    raise RuntimeError(f"{route} · {phase} · GET {other} · HTTP {res.status_code} inesperado{hint}")
                if provider=="openai" and res.status_code == 401:
                    res.read()
                    if "scope" not in res.json().get("error",{}).get("message","").lower():
                        raise RuntimeError("401 sin evidencia de ámbito insuficiente")
                print(route,phase,endpoint,positive.status_code,other,res.status_code,flush=True)
    finally:
        trazas.stage.reset(marker)


if __name__ == "__main__":
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie"
    failed = []
    for route in sys.argv[1:] or frontier.ROUTES:
        for phase in ("classifier", "agent"):
            try:
                probe(state, route, phase)
            except RuntimeError as exc:
                failed.append(str(exc))
    if failed:
        raise SystemExit("\n".join(failed))

