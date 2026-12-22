"""Offline exercise of both SDKs, signed workload grants and the real Deep Agent."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

import certifi
import httpx
import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"frontier"))
from portal import evidencia, frontier, observability, trazas, revocaciones, provider_permissions


class Routes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)/"vault-agentic-serie"
        (self.state/"verify-registry").mkdir(parents=True)
        (self.state/"verify-registry/tenant").write_text("https://verify.invalid")
        (self.state/"portal-clientes.json").write_text('{"oidc":{},"sts":{}}')
        (self.state/"vault.ca").write_bytes(Path(certifi.where()).read_bytes())
        self.keys = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        self.cfg = dict(tenant="https://verify.invalid", agents={}, routes={})
        for route in frontier.ROUTES:
            p,m = route.split("-")
            self.cfg["agents"][p] = dict(id=p,secret="fixture",model={"claude":"claude-haiku-5-5","openai":"gpt-6-luna","xai":"grok-4.3"}[p])
            self.cfg["routes"][route] = dict(path=route,keys="jwks",iss="issuer",aud=p,sub=m,mapping={})
        self.cfg["classifiers"] = {}
        for route,spec in self.cfg["routes"].items():
            p = route.split("-")[0]
            self.cfg["agents"][p+"-classifier"] = dict(self.cfg["agents"][p],id=p+"-classifier")
            self.cfg["classifiers"][route] = dict(spec,path=route+"-classifier",mapping={"service_account_id":"isolated"})
        (self.state/"frontier.json").write_text(json.dumps(self.cfg))
        with patch.dict(os.environ,XDG_STATE_HOME=tmp.name):
            from portal import servicios
        self.svc = servicios
        self.bad = None
        self.agent_scope = "workspace:inference"
        self.events = []

    def check_model(self, provider, body):
        self.assertEqual(body["model"], self.cfg["agents"][provider]["model"])
        if provider == "openai" and body["model"] == "gpt-6-luna":
            self.assertEqual(body["reasoning_effort"], "none")
            self.assertNotIn("temperature", body)
        else:
            self.assertNotIn("reasoning_effort", body)

    def respond(self,r):
        self.events.append(r.url.path)
        p,m = self.route.split("-")
        classifier = trazas.stage.get()=="classifier"
        suffix = "-classifier" if classifier else ""
        payload = {}
        if r.url.host=="verify.invalid":
            form = parse_qs(r.content.decode())
            self.rar = json.loads(form["authorization_details"][0])
            self.grant = jwt.encode(dict(iss="https://verify.invalid/oauth2",sub=p+suffix,exp=int(time.time())+300,jti="test-jti",
                                         authorization_details=[] if self.bad=="rar" else self.rar), self.keys,algorithm="RS256")
            payload = dict(access_token=self.grant)
        elif r.url.path.endswith("/jwks"):
            public = jwt.algorithms.RSAAlgorithm.to_jwk(self.keys.public_key(),as_dict=True)
            payload = dict(keys=[dict(public,kid="k",alg="RS256")])
        elif r.url.host=="127.0.0.1":
            self.assertEqual(r.headers["x-vault-token"],self.grant)
            self.assertEqual(r.method,"POST" if m=="spiffe" else "GET")
            if m=="spiffe":
                self.assertEqual(json.loads(r.content),{"audience":p})
            now = int(time.time())
            claims = dict(aud=p,sub=m,iat=now,exp=now+300,iss="issuer",jti="single")
            if self.bad:
                claims[self.bad]="foreign"
            signed = jwt.encode(claims,self.keys,algorithm="RS256",headers={"kid":"k"})
            payload = dict(data=dict(api_key="fixture-bearer"+suffix) if p=="xai" else dict(token=signed),lease_duration=300,
                           lease_id="wrong" if self.bad else self.route+suffix+"/id")
        elif r.url.path.endswith("/oauth/token"):
            self.assertIn("assertion" if p=="claude" else "subject_token",json.loads(r.content))
            payload = dict(access_token="fixture-bearer"+suffix,expires_at=int(time.time())+600,expires_in=600,
                           token_type="Bearer",scope=("workspace:inference" if p=="claude" else "api.model.chat_completions.request") if classifier or p=="openai" else self.agent_scope)
        else:
            self.assertEqual(r.headers["authorization"],"Bearer fixture-bearer"+suffix)
            self.assertNotIn("x-api-key",r.headers)
            body = json.loads(r.content)
            self.check_model(p, body)
            tools = body["tools"]
            self.assertEqual(len(tools),1)
            name = tools[0]["name"] if p=="claude" else tools[0]["function"]["name"]
            self.tools.append(name)
            args = {"peticiones":[dict(fragmento="Tarifas",operacion="catalogo")]} if name=="Ambito" else {}
            if p=="claude":
                payload = dict(id="msg_a",type="message",role="assistant",model=body["model"],stop_reason="tool_use",
                               usage=dict(input_tokens=12,output_tokens=15),
                               content=[dict(type="tool_use",id="call_a",name=name,input=args)])
            else:
                tool = dict(id="call_a",type="function",function=dict(name=name,arguments=json.dumps(args)))
                payload = dict(id="chatcmpl-a",object="chat.completion",created=1,model=body["model"],
                               choices=[dict(index=0,finish_reason="tool_calls",message=dict(role="assistant",content=None,tool_calls=[tool]))])
        return (httpx2 if isinstance(r,httpx2.Request) else httpx).Response(200,json=payload)

    def exercise(self, case, fail=False, xai=False):
        provider = "xai" if xai else "openai"
        self.route = "xai-dynamic" if xai else "openai-oidc"
        self.cfg["agents"][provider]["entity_id"] = "test-entity"
        if xai:
            self.cfg["routes"][self.route]["path"] = "xai/creds/lumen"
        (self.state / "frontier.json").write_text(json.dumps(self.cfg))
        (self.state / "llm-operadores.json").write_text(json.dumps({provider:dict(role_id="test-role",secret_id="operator-secret")}))
        registration = dict(display_name="serie-llm-openai", entity_id="test-entity",
                            ceiling_policies=["serie-llm-openai"], no_default_ceiling_policy=True,
                            optional_authorization_details=False)
        self.registered = True
        self.turn_count = 0
        self.revoked = False
        self.cleaned = False
        self.trace = trazas.Traza(case)

        def respond(request):
            path = request.url.path.removeprefix("/v1/")
            if path == revocaciones.LOGIN:
                return httpx.Response(200, json={"auth":{"client_token":"operator-token"}})
            if path in ("openai-oidc", "xai/creds/lumen"):
                self.assertEqual(request.headers["X-Vault-Token"], self.grant)
                if self.revoked:
                    return httpx.Response(403, json={"errors":["permission denied"]})
                if not self.registered:
                    return httpx.Response(400, json={"errors":["OAuth credentials require the entity to have an agent registration"]})
                if xai:
                    return httpx.Response(200, json=dict(data=dict(api_key="fixture-bearer"),
                                          lease_duration=300, lease_id="xai/creds/lumen/private-lease"))
            if path.startswith("sys/leases/"):
                self.assertEqual(json.loads(request.content)["lease_id"], "xai/creds/lumen/private-lease")
                if path.endswith("lookup"):
                    return httpx.Response(400, json={"errors":["invalid lease"]})
                self.cleaned = True
                return httpx.Response(204)
            if path.startswith(("auth/", "agent-registry/")):
                self.assertEqual(request.headers["X-Vault-Token"], "operator-token")
                if path == "auth/token/revoke-oauth":
                    self.assertEqual(json.loads(request.content)["unique_id"], "test-jti")
                    self.revoked = True
                elif path == revocaciones.REGISTER:
                    self.assertEqual(json.loads(request.content), registration)
                    self.registered = True
                elif request.method == "DELETE":
                    self.registered = False
                elif self.registered:
                    return httpx.Response(200, json={"data":registration})
                else:
                    return httpx.Response(400, json={"errors":["agent with provided display_name does not exist"]})
                return httpx.Response(200, json={})
            if path == "chat/completions":
                body = json.loads(request.content)
                self.check_model("xai" if xai else "openai", body)
                self.assertFalse(self.cleaned)
                self.turn_count += 1
                self.assertEqual(request.headers["authorization"], "Bearer fixture-bearer")
                if xai and self.turn_count == 3:
                    return httpx.Response(400, json={"error":"Incorrect API key provided: sensitive-fragment"})
                if self.turn_count == 2:
                    self.assertEqual(len(json.loads(request.content)["messages"]), 3)
                    self.assertTrue(self.revoked or not self.registered)
                    if fail:
                        raise httpx.ConnectError("network failure")
                return httpx.Response(200, json={"model":body["model"],"choices":[{"index":0,
                    "message":{"role":"assistant","content":"Luz Noche"},"finish_reason":"stop"}]})
            return self.respond(request)

        with patch.object(httpx.HTTPTransport, "handle_request", side_effect=respond), self.trace.registrar():
            return revocaciones.execute(self.state, case, self.route)

    def test_two_turns_no_refresh(self):
        for case, status in (("llm-baja",400),("llm-oauth",403)):
            self.events.clear()
            report = self.exercise(case)
            self.assertEqual([r["http"] for r in report["steps"][:4]], [200,200,status,200])
            self.assertEqual(self.events.count("/oauth2/token"), 1)
            self.assertEqual(self.turn_count, 2)
            self.assertTrue(self.registered)
            self.assertFalse(self.trace.error)
            public = json.dumps([report,self.trace.vista(),self.trace.capturas])
            for value in (self.grant, "fixture-bearer", "operator-token", "operator-secret"):
                self.assertNotIn(value, public)

    def test_registry_recovery_after_inference_failure(self):
        with self.assertRaises(Exception):
            self.exercise("llm-baja", fail=True)
        self.assertEqual(self.turn_count, 2)
        self.assertTrue(self.registered)
        self.assertTrue(self.trace.error)

    def test_xai_propagation_and_cleanup(self):
        with patch("portal.revocaciones.time.sleep") as wait:
            report = self.exercise("llm-oauth", xai=True)
        wait.assert_called_once_with(6)
        self.assertTrue(self.cleaned)
        self.assertEqual(self.turn_count, 3)
        self.assertEqual([r["http"] for r in report["steps"]], [200,200,403,400,200,400])
        self.assertEqual(report["steps"][-1]["reason"], "invalid_api_key")
        public = json.dumps([report,self.trace.vista(),self.trace.capturas])
        for value in ("private-lease", "sensitive-fragment", "fixture-bearer"):
            self.assertNotIn(value, public)

    def test_turns(self):
        for route in frontier.ROUTES:
            with self.subTest(route=route):
                self.route, self.events, self.tools = route, [], []
                trace = trazas.Traza("test")
                with trace.registrar(), patch.object(self.svc,"catalogo",return_value=[dict(tarifa="Sol",eur_kwh="0.12")]), \
                     frontier.model_for(self.state,route,transport=httpx.MockTransport(self.respond), messages_transport=httpx2.MockTransport(self.respond)) as model:
                    answer = self.svc.turno(type("Persona",(),{})(),"Tarifas",model,route.startswith("claude"))
                self.assertIn("Sol",answer)
                self.assertEqual(self.tools,["Ambito","consultar_planes"])
                self.assertEqual(self.rar,[dict(type="vault:path_access",path=route,capabilities=["update" if route.endswith("spiffe") else "read"])])
                self.assertEqual(sum(v.endswith("/oauth/token") for v in self.events),int(not route.startswith("xai")))
                self.assertNotIn("fixture-bearer",json.dumps(trace.vista()))
                self.assertEqual(len(trace.capturas),4 if route.startswith("xai") else 6)
                steps = [trace.detalle_paso(c["id"])[2] for c in trace.llamadas]
                self.assertEqual(steps[0]["tokens"][0]["steps"], [2])
                self.assertEqual(steps[1]["tokens"][0]["steps"], [1])
                self.assertEqual(steps[-1]["tokens"][0]["steps"], [2,3] if route.startswith("xai") else [4,5])
                if not route.startswith("xai"):
                    self.assertEqual(steps[1]["tokens"][1]["steps"], [4])
                    self.assertEqual(steps[2]["http"]["response"]["body"]["keys"][0]["alg"],"RS256")
                    self.assertEqual(steps[3]["tokens"][0]["steps"], [2])
                    self.assertEqual(steps[3]["tokens"][0]["claims"]["iss"], "issuer")
                    self.assertEqual(steps[3]["tokens"][1]["steps"], [5,6])
                self.assertNotIn("Tarifas", json.dumps(trace.vista()))
                self.assertNotIn("Tarifas", json.dumps([c["http"] for c in steps]))
                for cap, result in zip(steps[-2:], ("catalogo", "consultar_planes")):
                    rows = cap["messages"]
                    self.assertIn({"role":"user", "text":"Tarifas"}, rows)
                    self.assertTrue(any(r["role"] == "system" for r in rows))
                    self.assertTrue(any(r["role"] == "tool_call" and result in r["text"] for r in rows))
                for secret in (self.grant,"fixture-bearer","single"):
                    self.assertNotIn(secret,json.dumps(trace.capturas))
                self.assertEqual(trace.llamadas[1]["vault_path"], route)
                self.assertEqual(trace.llamadas[1]["workload"],"serie-llm-"+route.split("-")[0])
                self.assertEqual(trace.llamadas[1]["rar"],self.rar)
                self.assertEqual(trace.llamadas[1]["layers"],dict(human="unused",ceiling="unused",agent="applied",rar="applied"))

    def test_ciba_fresh_consent_after_approval(self):
        from collections import deque
        from types import SimpleNamespace
        from uuid import uuid4
        from portal import ciba
        person = SimpleNamespace(nombre="alice", agente="legacy", sub="fixture", exp=time.time()+600, trazas=deque())
        ref = str(uuid4())
        responses = [(200, {"auth_req_id":"first", "expires_in":120}), (200, {}),
                     (200, {"auth_req_id":"second", "expires_in":120}), (400, {"error":"access_denied"})]
        with patch.dict(ciba._por_identidad, {}, clear=True), patch.object(ciba, "configuracion", return_value={"hint":{}}), \
                patch.object(ciba, "solicitudes", return_value="digest"), patch.object(ciba, "validar"), \
                patch.object(ciba, "enviar", side_effect=responses) as send, \
                patch.object(ciba.svc, "vault", return_value={"lease_id":"test", "lease_duration":90,
                                                             "data":{"password":"dummy"}}) as vault:
            for status, ttl in [("approved",90),("denied",0)]:
                request = ciba.iniciar(person,ref)
                self.assertIn(request["poll_after"], (44,45))
                self.assertEqual(ciba.consultar(person,request["id"])["status"],"pending")
                self.assertEqual(send.call_args.args[2]["prompt"], "consent")
                self.assertEqual(send.call_args.args[2]["binding_message"], request["binding"])
                ciba._por_identidad[(person.sub,person.agente)].siguiente = 0
                result = ciba.consultar(person,request["id"])
                self.assertEqual((result["status"], result["lease_ttl"]), (status,ttl))
                self.assertEqual(ciba.consultar(person,request["id"])["status"], status)
            vault.assert_called_once()
            self.assertNotEqual(send.call_args_list[0].args[2]["binding_message"], send.call_args_list[2].args[2]["binding_message"])

    def permission_flow(self, route, *, status=None, first_post=200, error=None):
        self.route = route
        provider = route.split("-")[0]
        seen = []

        def respond(req):
            if req.url.host != frontier.HOSTS[provider] or req.url.path.endswith("/oauth/token"):
                return self.respond(req)
            self.assertEqual(req.headers["authorization"], "Bearer fixture-bearer" +
                             ("-classifier" if trazas.stage.get() == "classifier" else ""))
            seen.append(req.method)
            if req.method == "POST":
                self.check_model(provider, json.loads(req.content))
                self.assertEqual(json.loads(req.content)["messages"][0]["content"], "Responde OK.")
                if len(seen) == 1 and first_post != 200:
                    return httpx.Response(first_post, json={"error": {"message": "Rate limit exceeded"}})
                return httpx.Response(200, json={"content": [{"text": "OK"}],
                                               "choices": [{"message": {"content": "OK"}}]})
            self.assertEqual(req.url.raw_path, b"/v1/models" if provider == "xai" else b"/v1/files?limit=1")
            if provider == "claude":
                self.assertEqual(req.headers["anthropic-beta"], "files-api-2025-04-14")
            if status == 200:
                def private_list():
                    self.fail("A successful listing must not be read")
                    yield b""
                return httpx.Response(200, content=private_list())
            text = error or ("Missing scopes: api.files.read." if provider == "openai" else "Permission denied.")
            text += " fixture-bearer alice@example.org sk-abcdef789 private-tenant"
            body = {"error": text if provider == "xai" else {"message": text}, "secret": "fixture"}
            return httpx.Response(status or (401 if provider == "openai" else 403), json=body)

        trace = trazas.Traza("Permisos del LLM Provider")
        with trace.registrar():
            report = provider_permissions.execute(self.state, route, transport=httpx.MockTransport(respond))
        self.assertIsNone(trazas.stage.get())
        self.assertEqual(trace.error, not report["ok"])
        public = json.dumps([report, trace.capturas, trace.vista()])
        for secret in ("fixture", "alice@example.org", "sk-abcdef789", "private-tenant", self.grant):
            self.assertNotIn(secret, public)
        return report, trace, seen

    def test_provider_permissions_all_routes(self):
        for route in frontier.ROUTES:
            with self.subTest(route=route):
                report, trace, seen = self.permission_flow(route)
                self.assertTrue(report["ok"])
                self.assertEqual(seen, ["POST", "GET"] * 2)
                hashes = set()
                for phase in provider_permissions.PHASES:
                    rows = [s for s in report["steps"] if s["phase"] == phase]
                    self.assertEqual(len(rows), 4 if route.startswith("xai") else 6)
                    issued, positive, negative = rows[-3:]
                    self.assertEqual(positive["answer"], "OK")
                    self.assertEqual(negative["http"], 401 if route.startswith("openai") else 403)
                    self.assertIn("Missing scopes" if route.startswith("openai") else "Permission denied", negative["message"])
                    self.assertEqual(positive["token_hash"], negative["token_hash"])
                    self.assertEqual(issued["token_hash"], positive["token_hash"])
                    hashes.add(positive["token_hash"])
                    num, _, evidence = trace.detalle_paso(negative["step_id"])
                    self.assertIn(num-1, evidence["tokens"][0]["steps"])
                    self.assertEqual(evidence["http"]["response"]["body"]["message"], negative["message"])
                self.assertEqual(len(hashes), 2)

    def test_openai_model_override(self):
        for name in ("openai", "openai-classifier"):
            self.cfg["agents"][name]["model"] = "gpt-test"
        (self.state / "frontier.json").write_text(json.dumps(self.cfg))
        report, _, seen = self.permission_flow("openai-oidc")
        self.assertTrue(report["ok"])
        self.assertEqual(seen, ["POST", "GET"] * 2)

    def test_provider_permissions_inconclusive(self):
        for code in (200, 401, 429):
            report, _, _ = self.permission_flow("openai-oidc", status=code, error="Invalid token")
            self.assertFalse(report["ok"])
        report, _, seen = self.permission_flow("claude-spiffe", first_post=429)
        self.assertEqual(report["phases"], {"classifier": False, "agent": True})
        self.assertEqual(seen, ["POST", "POST", "GET"])
        self.assertIn("Rate limit", report["steps"][4]["message"])

    def test_denial_scope_names_are_visible(self):
        message = ("OAuth token does not meet scope requirement any_of(org:file_upload, "
                   "user:developer, user:file_upload, user:managed_agents, "
                   "user:managed_agents:connect, workspace:developer)")
        self.assertEqual(evidencia.mensaje_error_llm({"error": {"message": message}}), message)
        self.assertEqual(evidencia.mensaje_error_llm({"error": "Access to the models endpoint is denied."}),
                         "Access to the models endpoint is denied.")

    def test_rejected_exchange_is_redacted(self):
        def reject(request):
            return httpx.Response(401, json={"error":"invalid_grant", "error_description":"secret",
                                            "access_token":"secret"}, headers={"Set-Cookie":"secret"})
        trace = trazas.Traza("failed")
        with trace.registrar(), httpx.Client(transport=httpx.MockTransport(reject)) as client:
            with self.assertRaises(RuntimeError):
                frontier.call(client, "claude", "JWT bearer", "POST", "https://api.anthropic.com/v1/oauth/token",
                              spec={}, json={"assertion":"secret", "extra":"secret"})
        capture, = trace.capturas.values()
        self.assertNotIn("secret",json.dumps(capture))
        self.assertEqual(capture["http"]["response"]["status"],401)
        self.assertEqual(capture["http"]["response"]["body"],{"error":"invalid_grant"})

    def test_exchange_scope_is_visible(self):
        for scope, shown in (("api.model.chat_completions.request", True), ("secret", False)):
            trace = trazas.Traza("scope")
            transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"scope":scope, "token_type":"Bearer"}))
            with trace.registrar(), httpx.Client(transport=transport) as client:
                frontier.call(client, "openai", "Token exchange", "POST", "https://auth.openai.com/oauth/token", spec={}, json={})
            capture, = trace.capturas.values()
            self.assertEqual(capture["http"]["response"]["body"].get("scope"), scope if shown else None)

    def open(self, stage, route="openai-oidc", status=None):
        """One phase of a chat turn. Returns its trace and the credential used."""
        self.route, trace = route, trazas.Traza("reuse")
        marker = trazas.stage.set(stage)
        transport = httpx.MockTransport(self.respond)
        try:
            with trace.registrar(), frontier.model_for(self.state,route,reuse=True,transport=transport,
                    messages_transport=httpx2.MockTransport(self.respond)) as model:
                bearer = model.root_client._client.bearer if not route.startswith("claude") else None
                if status:
                    client = model.root_client._client
                    client._transport = httpx.MockTransport(lambda _: httpx.Response(status,json={}))
                    client.post("https://api.openai.com/v1/chat/completions",json={})
        finally:
            trazas.stage.reset(marker)
        return trace, bearer

    def issued(self):
        count = self.events.count("/oauth2/token")
        self.events.clear()
        return count

    def test_reuse_by_phase(self):
        for route in ("openai-oidc","xai-dynamic"):
            with self.subTest(route=route):
                first, token = self.open("classifier",route)
                self.assertEqual(self.issued(),1)
                again, same = self.open("classifier",route)
                self.assertEqual((self.issued(),same),(0,token))
                self.assertEqual(again.context["issued_trace"],first.id)
                self.assertEqual(again.context["agent_name"],first.context["agent_name"])
                self.assertNotIn("issued_trace",first.context)
                # El agente nunca recibe la credencial del clasificador.
                _, agent = self.open("agent",route)
                self.assertEqual(self.issued(),1)
                self.assertNotEqual(agent,token)

    def test_reuse_ends(self):
        def fresh(message):
            self.open("agent")
            self.assertEqual(self.issued(),1,message)
        fresh("primera")
        with patch.object(frontier,"REUSE_MARGIN",600):
            fresh("cerca de caducar")
        self.cfg["agents"]["openai"]["model"]="gpt-test"
        (self.state/"frontier.json").write_text(json.dumps(self.cfg))
        fresh("otra configuración")
        self.open("agent",status=401)
        self.assertEqual(self.issued(),0)
        fresh("rechazada por el proveedor")
        self.cfg["reuse"]=False
        (self.state/"frontier.json").write_text(json.dumps(self.cfg))
        fresh("desactivada")
        fresh("desactivada")

    def test_isolation_guards(self):
        self.route = "claude-oidc"
        def blocked(stage):
            marker = trazas.stage.set(stage)
            try:
                with self.assertRaises(RuntimeError):
                    with frontier.model_for(self.state,self.route,transport=httpx.MockTransport(self.respond)):
                        self.fail("unexpected grant")
            finally:
                trazas.stage.reset(marker)
        for scope in ("org:admin", "workspace:developer"):
            with self.subTest(scope=scope):
                self.agent_scope = scope
                blocked("agent")
        for change in (lambda c: c["agents"]["claude-classifier"].update(id="claude"),
                       lambda c: c["routes"][self.route].update(mapping={"service_account_id":"isolated"}),
                       lambda c: c["classifiers"].pop(self.route)):
            cfg = json.loads(json.dumps(self.cfg))
            change(cfg)
            (self.state/"frontier.json").write_text(json.dumps(cfg))
            self.events.clear()
            blocked("classifier")
            self.assertFalse(self.events)

    def test_reject(self):
        for self.route in frontier.ROUTES:
            for self.bad in ("iss","aud","sub","rar"):
                with self.assertRaises((jwt.InvalidTokenError,RuntimeError)):
                    with frontier.model_for(self.state,self.route,transport=httpx.MockTransport(self.respond), messages_transport=httpx2.MockTransport(self.respond)):
                        self.fail("unexpected grant")
        self.assertFalse(any(v.endswith("/oauth/token") for v in self.events))
        with self.assertRaises(ValueError):
            with frontier.model_for(self.state,"xai-oidc"):
                self.fail("invalid route")


    def test_api(self):
        from fastapi.testclient import TestClient
        for name in ("alice","bob"):
            (self.state/"verify-registry"/(name+".id")).write_text(name)
        for directory in ("_astro","icons"):
            (self.state/"portal-web/dist"/directory).mkdir(parents=True)
        with patch.object(self.svc,"serie",self.state):
            from portal import app
            model_for = frontier.model_for
            def fixture(state, route, **kwargs):
                self.route, self.tools = route, []
                return model_for(state,route,**kwargs,transport=httpx.MockTransport(self.respond),
                                 messages_transport=httpx2.MockTransport(self.respond))
            with patch.object(observability, "submit") as submit, patch.object(frontier,"model_for",fixture), patch.object(self.svc,"catalogo",
                    return_value=[dict(tarifa="Sol",eur_kwh="0.12")]), patch.dict(app.sesiones,{}), \
                    TestClient(app.app,base_url=app.ORIGIN,headers={"X-Lumen-Request":"1"}) as http:
                url="/api/chat/message"
                data={"text":"Tarifas","route":"claude-spiffe"}
                self.assertEqual(http.post(url,json=data).status_code,401)
                lab = "/api/laboratorio/llm-permisos"
                self.assertEqual(http.post(lab, json={"route":"xai-dynamic"}).status_code, 401)
                app.sesiones["sid"]=app.Sesion("alice","alice","fixture",int(time.time())+180)
                http.cookies.set(app.COOKIE,"sid")
                for invalid in ({}, {"route": []}, {"route":"bad"}, {"route":"xai-dynamic","url":"other"}):
                    self.assertEqual(http.post(lab, json=invalid).status_code, 400)
                with patch.object(provider_permissions, "execute",
                                  return_value={"route":"xai-dynamic","steps":[], "ok":True}):
                    self.assertTrue(http.post(lab, json={"route":"xai-dynamic"}).json()["ok"])
                history = http.get("/api/laboratorio").json()
                self.assertIn("llm-permisos/xai-dynamic", history["results"])
                self.assertIn("xai-dynamic", history["provider_models"])
                self.assertFalse(history["inference"])
                self.assertEqual(http.post(url,json=dict(data,route="claude-direct")).status_code,400)
                self.assertEqual(http.post(url,json=dict(data,text="12345678A")).status_code,200)
                self.assertFalse(self.events)
                submit.assert_not_called()
                for route in frontier.ROUTES:
                    reply = http.post(url,json=dict(data,route=route))
                    self.assertEqual(reply.status_code,200,reply.text[:100])
                    self.assertEqual(reply.json()["messages"][-1]["route"],route)
                    self.assertNotIn("fixture",reply.text)
                    self.assertNotIn(self.grant,reply.text)
                    trace = submit.call_args.args[1]
                    runs = observability.runs(trace, "test")
                    self.assertEqual(runs[0]["inputs"], {"question": data["text"]})
                    self.assertEqual(runs[0]["outputs"], {"answer": reply.json()["messages"][-1]["text"]})
                    self.assertIn("Sol", runs[0]["outputs"]["answer"])
                    self.assertTrue(all(not r["inputs"] and not r["outputs"] for r in runs[1:]))
                    self.assertNotIn(self.grant, json.dumps(runs))
                    self.assertNotIn("fixture", json.dumps(runs))
                self.assertEqual(submit.call_count, len(frontier.ROUTES))


class PrivateTracing(unittest.TestCase):
    def test_redact_turn_before_export(self):
        sensitive = ["Alice", "Bob", "12345678A", "ES1234567890123456789012", "alice@demo.invalid",
                     "opaque-session", "private-sub", "hvs.exampleToken", "xai-123456789",
                     "lsv2_pt_demo", "sk-proj-1234567", "eyJabcdefgh.abcdefg.signature",
                     "10000001-1234-4578-9090-000000000001", "••••••78A", "ES•• •••• •••• •••• 3456"]
        sanitized = evidencia.texto_eval("Luz Noche · " + " ".join(sensitive), "private-sub", "opaque-session")
        for value in sensitive:
            self.assertNotIn(value, sanitized)
        self.assertIn("Luz Noche", sanitized)

    def test_root_pair_only_and_tool_parent(self):
        trace = trazas.Traza("PRIVATE-question")
        trace.route = "openai-spiffe"
        trace.question = "¿Qué tarifas ofrece Lumen?"
        trace.answer = "Luz Noche"
        trace.fin = trace.inicio + 1
        for i, (phase, target) in enumerate([
            ("classifier", "openai"), ("agent", "openai"), ("consultar_planes", "mysql")
        ]):
            trace.llamadas.append(dict(
                id=str(i), phase=phase, target=target, offset_ms=i*100, duration_ms=20,
                state="ok", source="lumen", title=phase, detail=target,
                request_id=f"request-{i}", token_hash="fingerprint",
                headers={"Authorization":"Bearer PRIVATE-token"}, evidence="PRIVATE-jwt",
                inputs={"prompt":"PRIVATE-question"}, outputs={"answer":"PRIVATE-answer"},
                body="PRIVATE-body", api_key="PRIVATE-key", user="PRIVATE-alice",
            ))
        runs = observability.runs(trace, "test")
        self.assertNotIn("PRIVATE", json.dumps(runs))
        self.assertEqual(runs[0]["inputs"], {"question": trace.question})
        self.assertEqual(runs[0]["outputs"], {"answer": trace.answer})
        self.assertTrue(all(not r["inputs"] and not r["outputs"] for r in runs[1:]))
        self.assertNotIn("Luz Noche", json.dumps(trace.vista()))
        self.assertTrue(all(r["trace_id"] == runs[0]["id"] for r in runs))
        phases = {r["name"]:r for r in runs}
        self.assertEqual(phases["consultar_planes"]["parent_run_id"], phases["Deep Agent"]["id"])
        self.assertEqual(phases["Clasificador"]["parent_run_id"], runs[0]["id"])
        self.assertEqual(runs[-1]["extra"]["metadata"]["request_id"], "request-2")
        trace.llamadas = trace.llamadas[:1]
        trace.error = True
        trace.answer = None
        self.assertEqual(observability.runs(trace, "test")[0]["outputs"], {})
        self.assertEqual(len(observability.runs(trace, "test")), 3)
