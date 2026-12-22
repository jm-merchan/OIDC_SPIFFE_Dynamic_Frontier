"""Metadatos de la serie para explicar autorizaciones OBO ya ejecutadas."""
from dataclasses import dataclass, field
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import re

import jwt
import requests
from .idioma import t
from . import evidencia

POLITICAS = {"serie-block-database-read", "serie-block-database-write", "serie-block-decrypt", "serie-aprobacion", "serie-writer", "serie-supervisor", "serie-guardar", "serie-revelar", "serie-techo-sql",
             "serie-tarea-read","serie-tarea-write","serie-tarea-reveal"}
GRUPOS = ("vault-agentic-serie-writers", "vault-agentic-serie-supervisors")
CAPACIDADES = {"read", "update", "deny", "create", "delete", "list", "patch", "sudo"}
REGLA = re.compile(r'\s*path\s+"([a-z0-9_/-]+)"\s*\{\s*capabilities\s*=\s*(\[[^\]]*\])\s*\}')


@dataclass
class Delegacion:
    token: str = field(repr=False)
    estado_rar: str
    rar: list
    origen: str = "lumen"

    @classmethod
    def recibida(cls, token, sub, actor, issuer, rutas):
        # El token acaba de llegar del STS por TLS. Esta proyección describe el token
        # presentado. Vault valida la firma y decide el acceso en cada llamada.
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
            if (claims.get("sub") != sub or claims.get("iss") != issuer
                    or claims.get("actor-token", {}).get("sub") != actor):
                return cls(token, "unavailable", [])
            entries = claims.get("authorization_details")
            if entries is None:
                return cls(token, "missing", [])
            if not isinstance(entries, list):
                return cls(token, "unsupported", [])
            projection = []
            for item in entries:
                if (not isinstance(item, dict) or not {"type", "path", "capabilities"} <= set(item)
                        or set(item) - {"type","path","capabilities","allowed_parameters","denied_parameters","required_parameters"}
                        or item["type"] != "vault:path_access" or item["path"] not in rutas
                        or not isinstance(item["capabilities"], list)
                        or not all(isinstance(cap, str) and cap in CAPACIDADES for cap in item["capabilities"])):
                    return cls(token, "unsupported", [])
                projection.extend(evidencia.rar([item]))
            return cls(token, "recorded", projection)
        except (jwt.PyJWTError, TypeError, AttributeError):
            return cls(token, "unavailable", [])


def reglas(hcl):
    # Toda la ACL debe pertenecer al subconjunto de HCL que escribe el laboratorio.
    # Si aparece una regla adicional, la intersección se marca como indeterminada.
    limpio = re.sub(r"(?m)^\s*(?:#|//)[^\n]*", "", hcl).strip()
    filas = []
    pos = 0
    while pos < len(limpio):
        m = REGLA.match(limpio, pos)
        if not m:
            return None
        try:
            caps = json.loads(m[2])
            if not isinstance(caps, list) or not all(c in CAPACIDADES for c in caps):
                return None
        except (ValueError, TypeError):
            return None
        filas.append({"path": m[1], "capabilities": caps})
        pos = m.end()
    return filas


@contextmanager
def lector(namespace, serie, url, ca):
    if namespace == "serie":
        montaje = "serie-inspector"
        credencial = json.loads((serie / "portal-inspector.json").read_text())
    elif namespace == "serie-lab":
        montaje = "serie-lab-inspector"
        credencial = json.loads((serie / "laboratorio-inspector.json").read_text())
    else:
        raise ValueError("Namespace ajeno al laboratorio.")
    with requests.Session() as cliente:
        cliente.trust_env = False
        cliente.verify = ca
        cliente.headers["X-Vault-Namespace"] = namespace
        login = cliente.post(url + "auth/" + montaje + "/login", json=credencial, timeout=4)
        login.raise_for_status()
        cliente.headers["X-Vault-Token"] = login.json()["auth"]["client_token"]

        def leer(ruta):
            r = cliente.get(url + ruta, timeout=4)
            r.raise_for_status()
            return r.json()["data"]
        yield leer


def perfil(namespace, nombre, serie, url, ca, *, lector_lab=False, delegado=False, modo="legacy", workload=None):
    """Configuración que Vault devuelve al inspeccionar un JWT de esta sesión."""
    if not (nombre in ("alice", "bob") and modo != "ciba" or nombre == "validador" and modo == "ciba"):
        raise ValueError("Identidad ajena al laboratorio.")
    agente = "serie-lab-agente" if namespace == "serie-lab" else nombre_agente(modo)
    if lector_lab and namespace == "serie-lab":
        agente = "serie-lab-lector"
    if workload:
        if namespace != "serie" or workload not in MODELOS:
            raise ValueError("Identidad ajena al laboratorio.")
        agente = workload
    nombres = [agente]
    if not workload and (namespace == "serie" or delegado):
        nombres.insert(0, namespace + "-" + nombre)
    ruta = "sys/config/oauth-resource-server/" + ("serie-lab" if namespace == "serie-lab" else "serie-verify")
    campos = ("profile_name", "enabled", "issuer_id", "use_jwks", "jwks_uri", "supported_algorithms", "jwt_type",
              "user_claim", "actor_claim", "unique_id_claim", "authorization_details_claim", "clock_skew_leeway",
              "optional_authorization_details", "no_default_policy")
    with lector(namespace, serie, url, ca) as leer:
        config = leer(ruta)
        registro = leer("agent-registry/registration/display-name/" + agente)
        entidades = []
        for n in nombres:
            ent = leer("identity/entity/name/" + n)
            aliases = []
            for a in ent.get("aliases") or []:
                # El GET por UUID del alias devuelve issuer/external_id. El resumen de entidad los omite.
                if not re.fullmatch(r"[a-fA-F0-9-]{36}", a["id"]):
                    continue
                alias = leer("identity/entity-alias/id/" + a["id"])
                if alias["canonical_id"] == ent["id"]:
                    aliases.append({k: alias[k] for k in ("name", "canonical_id", "issuer", "external_id") if k in alias})
            entidades.append({**{k: ent[k] for k in ("name", "id", "disabled", "policies", "group_ids") if k in ent},
                              "aliases": aliases})
        return dict(path=ruta, namespace=namespace, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    settings={k: config[k] for k in campos if k in config}, entities=entidades,
                    registration={k: registro[k] for k in ("display_name", "entity_id", "ceiling_policies",
                                  "no_default_ceiling_policy", "optional_authorization_details") if k in registro})


def nombre_agente(modo):
    if modo == "ciba":
        return "serie-ciba"
    if modo not in ("legacy","read","write","reveal"):
        raise ValueError("Modo de agente desconocido.")
    return "serie-agente" if modo == "legacy" else "serie-tarea-" + modo

def identidades(nombre, serie, url, ca, modo="legacy"):
    if not (nombre in ("alice", "bob") and modo != "ciba" or nombre == "validador" and modo == "ciba"):
        raise ValueError("Identidad ajena al laboratorio.")
    with lector("serie", serie, url, ca) as leer:
        persona = leer("identity/entity/name/serie-" + nombre)
        nombre_actor = nombre_agente(modo)
        agente = leer("identity/entity/name/"+nombre_actor)
        registro = leer("agent-registry/registration/display-name/"+nombre_actor)
        grupos = [leer("identity/group/name/" + grupo) for grupo in (("serie-validadores",) if modo=="ciba" else GRUPOS)]
        if set(persona.get("group_ids") or []) - {g["id"] for g in grupos}:
            try:
                grupos.append(leer("identity/group/name/serie-controles"))
            except requests.HTTPError as error:
                if error.response.status_code not in (403, 404):
                    raise
        cache = {}

        def politica(n, fuente):
            if n not in POLITICAS:
                return dict(name=n, source=fuente, hcl="", rules=[], available=False)
            if n not in cache:
                cache[n] = leer("sys/policies/acl/" + n)["policy"]
            contenido = cache[n]
            filas = reglas(contenido)
            return dict(name=n, source=fuente, hcl=contenido, rules=filas or [], available=filas is not None)

        def entidad(datos):
            fuentes = {n: [datos["name"]] for n in datos.get("policies") or []}
            ids = set(datos.get("group_ids") or [])
            grupos_conocidos = {g["id"] for g in grupos}
            mensaje = ""
            if ids - grupos_conocidos:
                mensaje = "La entidad pertenece a un grupo adicional fuera del alcance del inspector."
            if datos.get("disabled"):
                mensaje = "Vault indica que la entidad está desactivada."
            for g in grupos:
                if g["id"] in ids:
                    for n in g.get("policies") or []:
                        fuentes.setdefault(n, []).append(g["name"])
            return dict(name=datos["name"], message=mensaje,
                        policies=[politica(n, ", ".join(origen)) for n, origen in fuentes.items()])

        humano, propia = entidad(persona), entidad(agente)
        techo = dict(name=registro["display_name"], message=propia["message"],
                     policies=[politica(n, "Agent Registry") for n in registro.get("ceiling_policies") or []])
        if (registro.get("entity_id") != agente["id"] or not registro.get("no_default_ceiling_policy")
                or registro.get("optional_authorization_details") is not False):
            techo["message"] = "El registro actual difiere del perfil OBO de la serie."
        return dict(human=humano, agent=propia, ceiling=techo,
                    checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def interseccion(identidad, llamada, numero):
    """Reconstruye únicamente las rutas exactas y capacidades usadas en la serie."""
    modo = llamada.get("layer_mode", "obo")
    ruta = llamada.get("vault_path", llamada["title"])
    metodo = llamada["detail"].split(" ", 1)[0]
    necesaria = {"GET": "read", "POST": "update"}[metodo]
    rar = llamada["rar"]
    fuente_rar = "JWT de aprobación CIBA" if llamada.get("source") == "serie-ciba" else (
        "JWT delegado de Verify" if modo == "obo" else "JWT de agente de Verify")
    modelo = {**identidad, "rar": {
        "name": "authorization_details", "message": "" if llamada["rar_status"] == "recorded" else "RAR sin evidencia completa.",
        "policies": [dict(name="authorization_details", source=t(fuente_rar), hcl="",
                          available=llamada["rar_status"] == "recorded", rules=rar)]}}
    capas = []
    for clave in (("human", "ceiling", "rar", "agent") if modo == "obo" else ("agent", "rar")):
        origen = modelo[clave]
        politicas = origen["policies"]
        capas.append(dict(key=clave, identity=origen["name"], policies=politicas,
                          kind="rar" if clave == "rar" else "policy", message=t(origen["message"]),
                          readable=not origen["message"] and all(p["available"] for p in politicas)))

    def concesion(capa, destino):
        fuentes = [dict(policy=p["name"], **r) for p in capa["policies"] for r in p["rules"] if r["path"] == destino]
        caps = {cap for f in fuentes for cap in f["capabilities"]}
        return dict(capabilities=[] if "deny" in caps else sorted(caps), denied="deny" in caps, sources=fuentes)

    for capa in capas:
        permiso = concesion(capa, ruta)
        capa["request"] = dict(**permiso, allows=necesaria in permiso["capabilities"])
    aplicadas = capas[:3] if modo == "obo" else capas
    rutas = {r["path"] for capa in aplicadas for p in capa["policies"] for r in p["rules"]}
    filas = []
    for r in [ruta, *sorted(rutas - {ruta})]:
        celdas = {}
        for capa in aplicadas:
            g = concesion(capa, r)
            celdas[capa["key"]] = dict(capabilities=g["capabilities"], denied=g["denied"],
                                       policies=[s["policy"] for s in g["sources"]])
        base = (set(celdas["human"]["capabilities"]) & set(celdas["ceiling"]["capabilities"])
                if modo == "obo" else set(celdas["agent"]["capabilities"]))
        resultado = base & set(celdas["rar"]["capabilities"])
        filas.append(dict(path=r, requested=r == ruta, cells=celdas, standing=sorted(base), result=sorted(resultado),
                          missing=[k for k, c in celdas.items() if not c["capabilities"]]))
    legibles = all(c["readable"] for c in aplicadas)
    calculado = necesaria in filas[0]["result"] if legibles else None
    status = llamada["http_status"]
    observado = None
    if status == 403 or (status == 400 and llamada.get("registry_state") == "registro-baja"):
        observado = False
    elif status and 200 <= status < 300:
        observado = True
    condicion = llamada.get("condition")
    return dict(mode=modo, number=numero, title=ruta, http_status=status, observed=observado,
                condition=t(condicion) if condicion else None, parameters=llamada.get("parameters", {}),
                parameter_names=llamada.get("parameter_names", []),
                computed=calculado, agrees=observado == calculado if observado is not None and legibles and not condicion else None,
                blocking=[c["key"] for c in aplicadas if not c["request"]["allows"]] if legibles else [],
                layers=aplicadas, others=capas[3:], rows=filas,
                request=dict(path=ruta, method=metodo, required=[necesaria]),
                checked_at=identidad["checked_at"], rar_status=llamada["rar_status"], request_id=llamada.get("request_id"))

MODELOS = {"serie-llm-openai":"https://api.openai.com/v1",
           "serie-llm-claude":"https://api.anthropic.com", "serie-llm-xai":None}
MODELOS.update({key+"-classifier": value for key,value in MODELOS.items()})


def inventario_llm(llamada, serie, url, ca):
    nombre = llamada["workload"]
    if nombre not in MODELOS or llamada["namespace"] != "serie":
        raise ValueError("Agente desconocido")
    try:
        with lector("serie", serie, url, ca) as leer:
            ent = leer("identity/entity/name/" + nombre)
            reg = leer("agent-registry/registration/display-name/" + nombre)
            hcl = leer("sys/policies/acl/" + nombre)["policy"]
    except requests.HTTPError as error:
        if error.response.status_code != 403:
            raise
        return dict(agent=dict(name=nombre, policies=[], message="El inspector no tiene acceso a esta política."),
                    checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if (ent["name"] != nombre or ent["policies"] != [nombre] or ent.get("group_ids")
            or reg["entity_id"] != ent["id"] or reg["optional_authorization_details"] is not False):
        raise ValueError("El registro del agente ha cambiado.")
    # Solo se reconoce la condición exacta de audiencia del rol de la demo.
    aud = MODELOS[nombre]
    normalized = hcl
    if aud:
        ruta = "spiffe/role/" + nombre + "/mintjwt"
        bloque = ('path "' + ruta + '" {\n  capabilities = ["update"]\n'
                  '  required_parameters = ["audience"]\n'
                  '  allowed_parameters = { "audience" = ["' + aud + '"] }\n}')
        normalized = hcl.replace(bloque, 'path "' + ruta + '" { capabilities = ["update"] }')
        if llamada["vault_path"] == ruta and bloque in hcl:
            if llamada.get("audience") != aud:
                raise ValueError("Audiencia inesperada")
            llamada.setdefault("condition", t("Audiencia exigida por la ACL") + " · " + aud)
    filas = reglas(normalized)
    policy = dict(name=nombre, source="serie", available=filas is not None, rules=filas or [], hcl=hcl)
    return dict(agent=dict(name=nombre, policies=[policy], message="La identidad no está activa en este momento."
                           if ent.get("disabled") else ""),
                checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
