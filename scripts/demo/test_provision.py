"""Issuer and policy contracts with in-memory CLI responses."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from discovery import PATHS, public_document
from provision import provision
from serie import put


class Installation(unittest.TestCase):
    def test_public_only(self):
        self.assertEqual(len(PATHS),4)
        for path,mount in PATHS.items():
            origin = "https://issuer.invalid"
            data = dict(issuer=origin+mount, jwks_uri=origin+mount+"/.well-known/keys",
                        keys=[dict(kty="RSA",kid="a",n="n",e="AQAB",d="private")],extra="private")
            self.assertNotIn("private",json.dumps(public_document(path,data,origin)))
        with self.assertRaises(KeyError):
            public_document("/v1/sys/health",{},origin)

    def test_reconcile(self):
        mounts, records, policies, apps = {}, {}, {}, {}

        records["auth/serie-inspector/role/lector"]={"token_policies":["serie-inspector","serie-inspector-ciba"]}
        def vault(*args,namespace="serie",data=None):
            if args[:2]==("auth","list"):
                return '{"serie-llm-lab/":{"type":"approle"}}'
            if args[:2]==("read","-field=role_id"):
                return args[-1]
            if args[:3]==("write","-force","-field=secret_id"):
                return "operator-secret"
            if args[:2]==("policy","list"):
                return json.dumps(list(policies))
            if args[:2]==("policy","read"):
                return policies[args[2]]
            if args[:2]==("write","auth/serie-inspector/role/lector"):
                records[args[1]]["token_policies"]=args[2].split("=")[1].split(",")
                return
            if args[:2]==("secrets","list"):
                return json.dumps(mounts)
            if args[:2]==("secrets","enable"):
                mounts[args[2][6:]+"/"] = {"type":args[3]}
            elif args[0]=="read":
                return json.dumps({"data":records.get(args[-1],{})})
            elif args[0]=="policy":
                policies[args[2]] = data
            elif args[0]=="plugin":
                self.assertEqual(namespace,"")
            elif args[0]=="write":
                path, body = args[1], json.loads(data)
                if path.startswith("identity/entity/name/"):
                    body["id"]=path.split("/")[-1]
                if path=="identity/entity-alias":
                    records["identity/entity/name/"+body["canonical_id"]]["aliases"]=[{"id":body["name"]}]
                    path += "/id/"+body["name"]
                if path=="agent-registry/register":
                    path="agent-registry/registration/display-name/"+body["display_name"]
                if path.startswith("xai/roles/"):
                    self.assertEqual(body["ttl"],"5m")
                    body["ttl"]=300
                records[path]=body
            else:
                self.fail(args[0])

        def verify(path,method="GET",data=None):
            if method=="POST":
                spec=json.loads(data)
                name=spec["name"]
                spec["_links"]={"self":{"href":path+"/"+name}}
                spec["providers"]["oidc"]["properties"].update(clientId=name,clientSecret="test")
                apps[name]=spec
            elif path.endswith("/applications"):
                return {"totalCount":len(apps),"_embedded":{"applications":list(apps.values())}}
            else:
                return apps[path.split("/")[-1]]

        with tempfile.TemporaryDirectory() as tmp, patch("provision.Verify") as factory, \
             patch.dict(os.environ,FRONTIER_DOMAIN="issuer.invalid",XAI_MANAGEMENT_API_KEY="admin-only",SERIE_OPENAI_MODEL=""), \
             contextlib.redirect_stdout(io.StringIO()):
            state=Path(tmp)
            client=factory.return_value
            client.tenant="https://verify.invalid"
            client.state=state
            client.read.side_effect=lambda n:(state/n).read_text().strip() if (state/n).exists() else ""
            client.call.side_effect=verify
            for _ in range(2):
                provision(state,vault,lambda *_:"a"*64,put)
            raw=(state/"frontier.json").read_text()
            self.assertNotIn("admin-only",raw)
            self.assertNotIn("operator-secret",raw)
            for provider in ("xai","claude","openai"):
                acl = policies["serie-llm-lab-" + provider]
                self.assertIn('display-name/serie-llm-' + provider + '"', acl)
                self.assertNotIn("classifier", acl)
                self.assertEqual("sys/leases/revoke" in acl, provider == "xai")
            self.assertEqual(len(apps),6)
            routes=json.loads(raw)["routes"]
            self.assertEqual(len(routes),5)
            for name, spec in routes.items():
                policy=policies["serie-llm-"+name.split("-")[0]]
                self.assertIn(spec["path"],policy)
                for forbidden in ("xai/config","database/","transit/","transform/"):
                    self.assertNotIn(forbidden,policy)
                if name.endswith("spiffe"):
                    self.assertIn(spec["aud"],policy)
                    self.assertTrue(spec["sub"].startswith("spiffe://"))
            models={k:a["model"] for k,a in json.loads(raw)["agents"].items()}
            self.assertEqual(models["openai"], "gpt-6-luna")
            self.assertEqual(models["openai-classifier"],models["openai"])
            with patch.dict(os.environ,SERIE_OPENAI_MODEL="gpt-test",SERIE_XAI_MODEL="grok-test"):
                provision(state,vault,lambda *_:"a"*64,put)
                models={k:a["model"] for k,a in json.loads((state/"frontier.json").read_text())["agents"].items()}
                for key,model in (("openai","gpt-test"),("xai","grok-test")):
                    self.assertEqual((models[key],models[key+"-classifier"]),(model,model))
                role=records["xai/roles/lumen-classifier"]
                self.assertEqual(set(role["acls"]),{"api-key:model:grok-test","api-key:endpoint:chat"})
                # El rol del agente pierde los comodines que tuvo en versiones anteriores.
                records["xai/roles/lumen"]["acls"]=["api-key:model:*","api-key:endpoint:*"]
                provision(state,vault,lambda *_:"a"*64,put)
                self.assertEqual(set(records["xai/roles/lumen"]["acls"]),{"api-key:model:grok-test","api-key:endpoint:chat"})
                # Un rol con permisos más amplios no se corrige en silencio.
                role["acls"]=["api-key:model:*","api-key:endpoint:chat"]
                with self.assertRaises(ValueError):
                    provision(state,vault,lambda *_:"a"*64,put)
            self.assertEqual(len(mounts),2)
            self.assertEqual(records["auth/serie-inspector/role/lector"]["token_policies"],
                             ["serie-inspector","serie-inspector-ciba","serie-inspector-llm","serie-inspector-llm-classifier"])
            acl=policies["serie-inspector-llm"]
            self.assertEqual(acl.count('["read"]'),9)
            self.assertNotIn("creds/",acl)
