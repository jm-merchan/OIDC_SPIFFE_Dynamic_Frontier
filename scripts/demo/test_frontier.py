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
from portal import frontier, trazas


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
            self.cfg["agents"][p] = dict(id=p,secret="fixture",model={"claude":"claude-haiku-5-5","openai":"gpt-4.1-mini","xai":"grok-4.3"}[p])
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

    def respond(self,r):
        self.events.append(r.url.path)
        p,m = self.route.split("-")
        classifier = trazas.stage.get()=="classifier"
        suffix = "-classifier" if classifier else ""
        payload = {}
        if r.url.host=="verify.invalid":
            form = parse_qs(r.content.decode())
            self.rar = json.loads(form["authorization_details"][0])
            self.grant = jwt.encode(dict(iss="https://verify.invalid/oauth2",sub=p+suffix,exp=int(time.time())+300,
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
            with patch.object(frontier,"model_for",fixture), patch.object(self.svc,"catalogo",
                    return_value=[dict(tarifa="Sol",eur_kwh="0.12")]), patch.dict(app.sesiones,{}), \
                    TestClient(app.app,base_url=app.ORIGIN,headers={"X-Lumen-Request":"1"}) as http:
                url="/api/chat/message"
                data={"text":"Tarifas","route":"claude-spiffe"}
                self.assertEqual(http.post(url,json=data).status_code,401)
                app.sesiones["sid"]=app.Sesion("alice","alice","fixture",int(time.time())+180)
                http.cookies.set(app.COOKIE,"sid")
                self.assertEqual(http.post(url,json=dict(data,route="claude-direct")).status_code,400)
                self.assertEqual(http.post(url,json=dict(data,text="12345678A")).status_code,200)
                self.assertFalse(self.events)
                for route in frontier.ROUTES:
                    reply = http.post(url,json=dict(data,route=route))
                    self.assertEqual(reply.status_code,200,reply.text[:100])
                    self.assertEqual(reply.json()["messages"][-1]["route"],route)
                    self.assertNotIn("fixture",reply.text)
                    self.assertNotIn(self.grant,reply.text)


class PrivateTracing(unittest.TestCase):
    def test_metadata_only_and_tool_parent(self):
        from portal import observability
        trace = trazas.Traza("PRIVATE-question")
        trace.route = "openai-spiffe"
        trace.fin = trace.inicio + 1
        for i, (phase, target) in enumerate([
            ("classifier", "openai"), ("agent", "openai"), ("consultar_planes", "mysql")
        ]):
            trace.llamadas.append(dict(
                id=str(i), phase=phase, target=target, offset_ms=i*100, duration_ms=20,
                state="ok", request_id=f"request-{i}", token_hash="fingerprint",
                headers={"Authorization":"Bearer PRIVATE-token"}, evidence="PRIVATE-jwt",
                inputs={"prompt":"PRIVATE-question"}, outputs={"answer":"PRIVATE-answer"},
                body="PRIVATE-body", api_key="PRIVATE-key", user="PRIVATE-alice",
            ))
        runs = observability.runs(trace, "test")
        self.assertNotIn("PRIVATE", json.dumps(runs))
        self.assertTrue(all(not r["inputs"] and not r["outputs"] for r in runs))
        self.assertTrue(all(r["trace_id"] == runs[0]["id"] for r in runs))
        phases = {r["name"]:r for r in runs}
        self.assertEqual(phases["consultar_planes"]["parent_run_id"], phases["Deep Agent"]["id"])
        self.assertEqual(phases["Clasificador"]["parent_run_id"], runs[0]["id"])
        self.assertEqual(runs[-1]["extra"]["metadata"]["request_id"], "request-2")
        trace.llamadas = trace.llamadas[:1]
        self.assertEqual(len(observability.runs(trace, "test")), 3)
