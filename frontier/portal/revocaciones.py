"""Two real turns. Keep the Verify JWT and provider credential separate and in memory."""
import json
import math
import ssl
import time
from contextlib import contextmanager

import httpx

from . import frontier, trazas
from .idioma import t

CASES = {"llm-baja": "Desregistrar el agente", "llm-oauth": "Revocar el token OAuth"}
LOGIN = "auth/serie-llm-lab/login"
REGISTER = "agent-registry/register"


class RecoveryError(RuntimeError):
    pass


class Experiment:
    def __init__(self, state, route, vault):
        self.state = state
        self.route = route
        self.provider = route.split("-")[0]
        self.name = "serie-llm-" + self.provider
        cfg = json.loads((state / "frontier.json").read_text())
        self.spec = cfg["routes"][route]
        self.expected = dict(display_name=self.name, entity_id=cfg["agents"][self.provider]["entity_id"],
                             ceiling_policies=[self.name], no_default_ceiling_policy=True,
                             optional_authorization_details=False)
        self.path = "agent-registry/registration/display-name/" + self.name
        self.trace = trazas.actual.get()
        self.vault = vault
        self.leases = []
        self.rows = []
        self.operator = None
        credentials = json.loads((state / "llm-operadores.json").read_text())[self.provider]
        self.operator = self.admin("Autenticar al operador", LOGIN, credentials).json()["auth"]["client_token"]

    def row(self, title):
        step = self.trace.llamadas[-1]
        self.rows.append(dict(operation=title, http=step["http_status"], step_id=step["id"], target=step["target"],
                              reason=step.get("reason"), offset=step["offset_ms"],
                              fingerprint=step.get("token_hash", "") if step["target"] == self.provider else ""))

    def admin(self, title, path, body=None, method="POST", *, missing=False):
        headers = {"X-Vault-Namespace": "serie"}
        if self.operator:
            headers["X-Vault-Token"] = self.operator
        with trazas.paso("vault", title, method + " /v1/" + path, origen="operator",
                         namespace="serie", vault_path=path) as step:
            response = self.vault.request(method, frontier.VAULT + path, json=body,
                                          headers={**headers, **step["headers"]})
            trazas.recibir(step, response)
            if missing and response.status_code in (400, 404):
                errors = response.json().get("errors", [])
                if any(e in ("invalid lease", "lease not found") or
                       (path == self.path and "agent with provided display_name does not exist" in e)
                       for e in errors):
                    step["ausente"] = True
                    return None
            response.raise_for_status()
            return response

    def track_lease(self, result):
        lease = result.get("lease_id")
        if self.provider == "xai" and result:
            if not lease or not lease.startswith("xai/creds/lumen/"):
                raise RuntimeError("Lease ajeno al ejercicio")
            self.leases.append(lease)

    def issued(self, grant, claims, result):
        self.track_lease(result)
        self.jwt = grant
        self.claims = claims

    def registration(self, missing=False):
        response = self.admin("Comprobar el registro", self.path, method="GET", missing=missing)
        if response is None:
            return False
        data = response.json()["data"]
        if (any(data.get(k) != v for k, v in self.expected.items()) or data.get("owner")
                or data.get("description") or data.get("local")):
            raise RuntimeError("Registro inesperado")
        return True

    @contextmanager
    def remove_registration(self):
        # Also gates ordinary mint() calls for this provider in the single portal process.
        with frontier.issuance_locks[self.provider]:
            self.registration()
            try:
                self.admin(CASES["llm-baja"], self.path, method="DELETE")
                self.row(CASES["llm-baja"])
                if self.registration(missing=True):
                    raise RuntimeError("El registro sigue presente")
                yield
            finally:
                # The DELETE or the register response may have been lost. Read before retrying.
                for attempt in range(3):
                    try:
                        if not self.registration(missing=True):
                            self.admin("Restaurar el registro", REGISTER, self.expected)
                            self.registration()
                        self.row("Registro restaurado y verificado")
                        break
                    except Exception:
                        if attempt == 2:
                            raise RecoveryError(self.name) from None
                        time.sleep(.25)

    def revoke(self):
        self.admin(CASES["llm-oauth"], "auth/token/revoke-oauth", dict(
            issuer=self.claims["iss"], unique_id=self.claims["jti"],
            exp=math.ceil(self.claims["exp"] - time.time()) + 15))
        self.row(CASES["llm-oauth"])

    def probe(self, revoke):
        marker = trazas.stage.set("agent")
        try:
            result = frontier.mint(self.vault, self.route, self.spec, self.name, self.jwt,
                                   self.claims["authorization_details"], probe=True)
            self.track_lease(result)
            self.row("Nueva emisión con el mismo JWT")
            self.rows[-1]["fingerprint"] = frontier.digest(self.jwt)
        finally:
            trazas.stage.reset(marker)
        if self.provider == "xai":
            # Never infer removal from a 400 alone, or delete the key before testing turn two.
            for attempt in range(6 if revoke else 1):
                active = self.admin("Consultar el lease original", "sys/leases/lookup",
                                    {"lease_id": self.leases[0]}, missing=True)
                if active is None:
                    break
                if active.json()["data"]["id"] != self.leases[0]:
                    raise RuntimeError("Lease inesperado")
                if revoke:
                    time.sleep(.25)
            self.row("Lease original activo" if active else "Lease original retirado")

    def turn(self, model, messages, second=False, retry=False):
        title = "Reintento del turno 2" if retry else "Turno 2 con la misma credencial" if second else "Turno 1"
        phase = frontier.phase.set(title)
        stage = trazas.stage.set("agent")
        before = len(self.trace.llamadas)
        try:
            try:
                reply = model.invoke(messages)
            except Exception:
                last = self.trace.llamadas[-1]
                if not (second and len(self.trace.llamadas) == before + 1 and last["target"] == self.provider
                        and (last["http_status"] in (401, 403) or last.get("reason") == "invalid_api_key")):
                    raise
                reply = None
            self.row(title)
            if second and self.rows[-1]["fingerprint"] != self.rows[0]["fingerprint"]:
                raise RuntimeError("La credencial ha cambiado")
            if reply:
                self.rows[-1]["answer"] = reply.text[:200]
            return reply
        finally:
            trazas.stage.reset(stage)
            frontier.phase.reset(phase)

    def run(self, case):
        revoke = case == "llm-oauth"
        messages = [("human", t("En Lumen la tarifa elegida es Luz Noche. Responde solo con el nombre de la tarifa."))]
        try:
            # One model instance, no chat cache, no SDK retry and no silent reauthentication.
            with frontier.model_for(self.state, self.route, experiment=self) as model:
                messages += [self.turn(model, messages), ("human", t("¿Qué tarifa elegí? Responde solo con el nombre."))]
                if self.claims["exp"] <= time.time() + 50:
                    raise RuntimeError("El JWT está próximo a caducar")
                if revoke:
                    self.revoke()
                    self.probe(True)
                    reply = self.turn(model, messages, True)
                    if self.provider == "xai" and reply:
                        time.sleep(6)
                        self.turn(model, messages, True, retry=True)
                else:
                    with self.remove_registration():
                        self.probe(False)
                        self.turn(model, messages, True)
            return dict(trace=self.trace.id, route=self.route, steps=self.rows)
        finally:
            for lease in self.leases:
                self.admin("Limpiar el lease de la prueba", "sys/leases/revoke", {"lease_id": lease, "sync": True})


def execute(state, case, route):
    if case not in CASES or route not in frontier.ROUTES:
        raise ValueError("Prueba desconocida")
    with httpx.Client(trust_env=False, timeout=12, verify=ssl.create_default_context(cafile=state / "vault.ca")) as vault:
        experiment = Experiment(state, route, vault)
        stage = trazas.stage.set("agent")
        try:
            return experiment.run(case)
        finally:
            trazas.stage.reset(stage)
