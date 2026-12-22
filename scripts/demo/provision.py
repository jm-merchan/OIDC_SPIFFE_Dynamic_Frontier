"""Reconcile the six model workloads, classifier and agent per provider, after the Agent Registry notebooks."""
import json
import os
import re
import subprocess
from uuid import uuid4
from pathlib import Path

from verify_inventory import Verify

AUD = {"openai": "https://api.openai.com/v1", "claude": "https://api.anthropic.com"}
MODELS = {"openai": "gpt-6-luna", "claude": "claude-haiku-5-5", "xai": "grok-4.3"}
PLUGIN = "vault-plugin-secrets-xai"


def inputs():
    domain = os.getenv("FRONTIER_DOMAIN", "")
    if not re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", domain):
        raise ValueError("Configura FRONTIER_DOMAIN sin https://")
    if not os.getenv("XAI_MANAGEMENT_API_KEY"):
        raise ValueError("Falta XAI_MANAGEMENT_API_KEY")
    return "https://" + domain


def workload(client, provider, marker):
    name = "vault-agentic-serie-llm-" + provider
    receipt = client.state / "tareas" / ("llm-" + provider + ".id")

    def find():
        data = client.call("/v1.0/applications")
        apps = data["_embedded"]["applications"]
        matches = [a["_links"]["self"]["href"].rstrip("/").split("/")[-1] for a in apps if a["name"] == name]
        if len(apps) != data["totalCount"] or len(matches) > 1:
            raise ValueError("Inventario de Verify ambiguo")
        return matches[0] if matches else None

    aid = find()
    if not aid and not receipt.exists():
        spec = json.loads(Path(__file__).with_name("workload.json").read_text())
        spec.update(name=name, description=marker)
        client.call("/v1.0/applications", "POST", data=json.dumps(spec).encode())
        aid = find()
    if not aid or not re.fullmatch(r"[a-zA-Z0-9_-]+", aid) or (receipt.exists() and receipt.read_text().strip() != aid):
        raise ValueError("Revisa el ID de " + name)
    app = client.call("/v1.0/applications/" + aid)
    oidc = app["providers"]["oidc"]
    props = oidc["properties"]
    if (app["name"] != name or app["description"] != marker or oidc["token"]["accessTokenType"] != "jwt"
            or {k for k,v in props["grantTypes"].items() if str(v).lower()=="true"} != {"clientCredentials"}
            or props["additionalConfig"]["restrictAuthDetailTypes"] is not True
            or [a["type"] for a in props["additionalConfig"]["authDetailTypes"]] != ["vault:path_access"] or not props.get("clientSecret")):
        raise ValueError("Revisa el propietario y los permisos de " + name)
    receipt.write_text(aid)
    # El clasificador usa el modelo de su proveedor.
    base = provider.split("-")[0]
    return dict(id=props["clientId"], secret=props["clientSecret"],
                model=os.getenv("SERIE_" + base.upper() + "_MODEL") or MODELS[base])


def inspector(vault, classifier=False):
    """Add exactly nine read-only metadata paths to the existing inspector."""
    role = "auth/serie-inspector/role/lector"
    previous = json.loads(vault("read","-format=json",role))["data"]["token_policies"]
    policy = "serie-inspector-llm" + ("-classifier" if classifier else "")
    acl = "".join(f'path "{prefix}/serie-llm-{p}" {{ capabilities = ["read"] }}\n'
                  for p in (k + ("-classifier" if classifier else "") for k in MODELS) for prefix in ("identity/entity/name",
                  "agent-registry/registration/display-name","sys/policies/acl"))
    if policy in json.loads(vault("policy","list","-format=json")):
        if vault("policy","read",policy).strip()!=acl.strip():
            raise ValueError("La ACL del inspector de inferencia difiere de las nueve lecturas previstas.")
    else:
        vault("policy","write",policy,"-",data=acl)
    if policy not in previous:
        vault("write",role,"token_policies="+",".join([*previous,policy]))
    current=json.loads(vault("read","-format=json",role))["data"]["token_policies"]
    if set(current)!=set(previous)|{policy}:
        raise ValueError("Revisa las políticas del inspector.")


def lab_operators(state, vault, put, cfg):
    """One AppRole per provider. No access to inference, classifiers or other registrations."""
    mount = "serie-llm-lab"
    auth = json.loads(vault("auth", "list", "-format=json"))
    if mount + "/" not in auth:
        vault("auth", "enable", "-path=" + mount, "approle")
    elif auth[mount + "/"]["type"] != "approle":
        raise ValueError("El montaje del operador no es AppRole")
    file = state / "llm-operadores.json"
    previous = json.loads(file.read_text()) if file.exists() else {}
    credentials = {}
    for provider in MODELS:
        name = "serie-llm-" + provider
        eid = cfg["agents"][provider]["entity_id"]
        policy = mount + "-" + provider
        acl = f'''path "agent-registry/registration/display-name/{name}" {{
  capabilities = ["read","delete"]
}}
path "agent-registry/register" {{
  capabilities = ["create","update"]
  required_parameters = ["display_name","entity_id","ceiling_policies","no_default_ceiling_policy","optional_authorization_details"]
  allowed_parameters = {{
    "display_name" = ["{name}"]
    "entity_id" = ["{eid}"]
    "ceiling_policies" = ["{name}"]
    "no_default_ceiling_policy" = [true]
    "optional_authorization_details" = [false]
  }}
}}
path "auth/token/revoke-oauth" {{
  capabilities = ["update"]
  required_parameters = ["issuer","unique_id","exp"]
  allowed_parameters = {{ "issuer" = ["{cfg["tenant"]}/oauth2"], "unique_id" = [], "exp" = [] }}
}}
'''
        if provider == "xai":
            acl += '''path "sys/leases/lookup" {
  capabilities = ["update"]
  required_parameters = ["lease_id"]
  allowed_parameters = { "lease_id" = ["xai/creds/lumen/*"] }
}
path "sys/leases/revoke" {
  capabilities = ["update"]
  required_parameters = ["lease_id","sync"]
  allowed_parameters = { "lease_id" = ["xai/creds/lumen/*"], "sync" = [true] }
}
'''
        vault("policy", "write", policy, "-", data=acl)
        role = "auth/" + mount + "/role/" + provider
        vault("write", role, "-", data=json.dumps(dict(token_policies=[policy], token_no_default_policy=True,
                                                      token_ttl="3m", token_max_ttl="3m", token_num_uses=32)))
        rid = vault("read", "-field=role_id", role + "/role-id").strip()
        if previous.get(provider, {}).get("role_id") == rid:
            credentials[provider] = previous[provider]
        else:
            secret = vault("write", "-force", "-field=secret_id", role + "/secret-id").strip()
            credentials[provider] = dict(role_id=rid, secret_id=secret)
    put(file, credentials)


def provision(state, vault, kube, put):
    origin = inputs()
    client = Verify(state)
    owner = client.read("tareas/identificador")
    if not owner:
        (state/"tareas").mkdir(exist_ok=True, mode=0o700)
        owner = str(uuid4())
        with (state/"tareas/identificador").open("x") as f:
            f.write(owner + "\n")
    cfg = dict(tenant=client.tenant, agents={}, routes={}, classifiers={}, reuse=os.getenv("SERIE_LLM_REUSE") != "0")

    def write(path, **body):
        vault("write", path, "-", data=json.dumps(body))

    def get(path):
        try:
            return json.loads(vault("read", "-format=json", path))["data"]
        except subprocess.CalledProcessError as e:
            if ("No value found at " + path in e.stderr or
                    "agent with provided display_name does not exist" in e.stderr):
                return {}
            raise

    mounts = json.loads(vault("secrets", "list", "-format=json"))
    sha = kube("-n", "vault", "exec", "vault-0", "--", "cat", "/vault/plugins/" + PLUGIN + ".sha256").strip()
    if not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("Checksum de xAI inválido")
    vault("plugin", "register", "-sha256=" + sha, "secret", PLUGIN, namespace="")
    for mount, engine in [("xai", PLUGIN), ("spiffe", "spiffe")]:
        if mount + "/" not in mounts:
            vault("secrets", "enable", "-path=" + mount, engine)
        elif mounts[mount + "/"]["type"] != engine:
            raise ValueError("Motor inesperado en " + mount)
    team = os.getenv("XAI_TEAM_ID")
    write("xai/config", management_api_key=os.environ["XAI_MANAGEMENT_API_KEY"],
          **({"team_id": team} if team else {}))
    spiffe = origin + "/v1/serie/spiffe"
    oidc = origin + "/v1/serie/identity/oidc"
    if (get("identity/oidc/config").get("issuer") or "").rstrip("/") not in ("", origin):
        raise ValueError("El namespace usa otro issuer OIDC")
    current = get("spiffe/config") if "spiffe/" in mounts else {}
    if current.get("jwt_issuer_url") not in (None, "", spiffe) or current.get("trust_domain") not in (None, "", "lumen.demo"):
        raise ValueError("El motor SPIFFE pertenece a otro emisor")
    write("identity/oidc/config", issuer=origin)
    write("spiffe/config", trust_domain="lumen.demo", jwt_issuer_url=spiffe, jwt_oidc_compatibility_mode=True,
          jwt_signing_algorithm="RS256", key_lifetime="168h", bundle_refresh_hint="1h")
    for key in [*MODELS, *(p+"-classifier" for p in MODELS)]:
        p = key.split("-")[0]
        classifier = key != p
        routes = cfg["classifiers" if classifier else "routes"]
        name = "serie-llm-" + key
        agent = workload(client, key, "Serie de Vault · " + owner)
        cfg["agents"][key] = agent
        entity_path = "identity/entity/name/" + name
        entity = get(entity_path)
        if entity and entity.get("metadata", {}).get("frontier") != owner:
            raise ValueError("Entidad ajena " + name)
        if p == "xai":
            role_name = "lumen-classifier" if classifier else "lumen"
            model = agent["model"]
            if not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
                raise ValueError("Modelo de xAI inválido")
            permissions = ["api-key:model:" + model, "api-key:endpoint:chat"]
            role_path = "xai/roles/" + role_name
            # Solo se actualiza un rol con una forma escrita por el laboratorio: otro modelo con chat,
            # o los comodines que tuvo el rol del agente. Cualquier otra se deja para revisión manual.
            acls = sorted(get(role_path).get("acls") or [])
            previous_model = (len(acls) == 2 and acls[0] == "api-key:endpoint:chat"
                              and re.fullmatch(r"api-key:model:[a-zA-Z0-9._-]+", acls[1]))
            wildcards = not classifier and acls == ["api-key:endpoint:*", "api-key:model:*"]
            if not acls or (acls != sorted(permissions) and (previous_model or wildcards)):
                write(role_path, acls=permissions, ttl="5m", max_ttl="5m" if classifier else "10m", set_native_expiry=True)
            actual_role = get(role_path)
            if (set(actual_role["acls"]) != set(permissions) or actual_role["ttl"] != 300
                    or not actual_role["set_native_expiry"]):
                raise ValueError("Revisa las ACL, la caducidad nativa y el TTL de " + role_path)
            path = "xai/creds/" + role_name
            acl = f'path "{path}" {{ capabilities = ["read"] }}'
            routes["xai-dynamic"] = dict(path=path)
        else:
            aud = AUD[p]
            subject = "spiffe://lumen.demo/ns/serie/agent/" + name
            signing_key = "serie-llm-" + p
            if not classifier:
                write("identity/oidc/key/" + name, algorithm="RS256", allowed_client_ids=[aud])
            write("identity/oidc/role/" + name, client_id=aud, key=signing_key, ttl="5m")
            write("spiffe/role/" + name, template=json.dumps({"sub": subject}), ttl="5m", use_jti_claim=True)
            acl = f'''path "identity/oidc/token/{name}" {{ capabilities = ["read"] }}
path "spiffe/role/{name}/mintjwt" {{
  capabilities = ["update"]
  required_parameters = ["audience"]
  allowed_parameters = {{ "audience" = ["{aud}"] }}
}}'''
        vault("policy", "write", name, "-", data=acl + "\n")
        if not entity:
            write(entity_path, external_id=agent["id"], policies=[name], metadata={"frontier": owner})
            entity = get(entity_path)
        eid = entity["id"]
        if entity["policies"] != [name] or entity.get("group_ids") or entity.get("disabled"):
            raise ValueError("Permisos inesperados en " + name)
        if not entity.get("aliases"):
            write("identity/entity-alias", name=name, canonical_id=eid, issuer=client.tenant+"/oauth2", external_id=agent["id"])
        alias, = get(entity_path)["aliases"]
        detail = get("identity/entity-alias/id/" + alias["id"])
        if detail["external_id"] != agent["id"] or detail["issuer"] != client.tenant + "/oauth2" or detail["canonical_id"] != eid:
            raise ValueError("Alias inesperado " + name)
        registration = "agent-registry/registration/display-name/" + name
        expected = dict(display_name=name, entity_id=eid, ceiling_policies=[name],
                        no_default_ceiling_policy=True, optional_authorization_details=False)
        if not get(registration):
            write("agent-registry/register", **expected)
        actual = get(registration)
        if any(actual.get(k) != v for k,v in expected.items()):
            raise ValueError("Registro inesperado " + name)
        agent["entity_id"] = eid
        if p == "xai":
            continue
        for mode, issuer, sub, path, mount in [
                ("oidc", oidc, eid, "identity/oidc/token/" + name, "identity/oidc"),
                ("spiffe", spiffe, subject, "spiffe/role/" + name + "/mintjwt", "spiffe")]:
            fields = (["identity_provider_id", "service_account_id"] if p=="openai" else
                      ["federation_rule_id", "organization_id", "service_account_id", "workspace_id"])
            prefix = (p + "_" + mode + "_").upper()
            mapping = {key: os.getenv(prefix + key.upper(), "") for key in fields}
            if classifier:
                for field in ("service_account_id","federation_rule_id"):
                    if field in mapping:
                        mapping[field] = os.getenv("CLASSIFIER_" + prefix + field.upper(), "")
            route = p + "-" + mode
            routes[route] = dict(path=path, keys=mount+"/.well-known/keys",
                                        iss=issuer, sub=sub, aud=aud, mapping=mapping)
            print(key, route, issuer, sub, aud, "·", "IDs configurados" if all(mapping.values()) else "pendiente de IDs externos")
    inspector(vault)
    inspector(vault, classifier=True)
    lab_operators(state, vault, put, cfg)
    (state/"frontier-origin").write_text(origin)
    put(state/"frontier.json", cfg)
