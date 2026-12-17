"""Contrasta en Vault la misma operación OBO con el RAR de control y el restringido."""
import json
from pathlib import Path

import requests

from . import evidencia, laboratorio, permisos, registro, servicios as svc, trazas
from .idioma import t

IDS = dict(zip(("rar-permitidos","rar-prohibidos","rar-obligatorios","rar-combinados","rar-transform","rar-revelado"),
               ("allowed","denied","required","combined","transform","decrypt")))
EJEMPLOS = {e["id"]:e for e in json.loads(Path(__file__).with_name("rar_ejemplos.json").read_text())}
ESCENARIOS = {k:EJEMPLOS[v]["title"] if v != "decrypt" else "Delegar el revelado de un solo perfil" for k,v in IDS.items()}


def catalogo(escenario):
    if IDS[escenario] != "decrypt":
        return EJEMPLOS[IDS[escenario]]
    fixture = json.loads((svc.serie / "rar-perfiles.json").read_text())
    a,b = fixture["approved"],fixture["other"]
    if a == b or not all(isinstance(s,str) and s.startswith("vault:v") for s in (a,b)):
        raise ValueError("Los perfiles de prueba no corresponden al cuaderno 08.")
    return dict(path=svc.DECRYPT,parameters={"allowed_parameters":{"ciphertext":[a]},"required_parameters":["ciphertext"]},
                cases=[dict(id="approved-profile",label="Perfil aprobado",payload={"ciphertext":a},expected=True),
                       dict(id="other-profile",label="Otro perfil válido",payload={"ciphertext":b},expected=False)])


def preparar(escenario, persona):
    caso = catalogo(escenario)
    ident = permisos.identidades(persona.nombre, svc.serie, svc.vault_url, svc.ca, modo=persona.agente)
    ruta = caso["path"]
    base = svc.permiso(ruta,"update")
    variables = [dict(id="baseline",label=t("Control"),rar=[base]),
                 dict(id="restricted",label=t("RAR restringido"),rar=[{**base,**caso["parameters"]}])]
    def principal(capa):
        x = ident[capa]
        return dict(name=x["name"],policy=", ".join(p["name"] for p in x["policies"]),
                    policies=[dict(name=p["name"],hcl=p["hcl"]) for p in x["policies"]], hcl="")
    prueba = dict(layer_mode="obo",vault_path=ruta,title=ruta, detail="POST /v1/"+ruta,rar=[base],rar_status="recorded",http_status=None)
    decision = permisos.interseccion(ident,prueba,0)["computed"]
    if decision is None:
        raise ValueError("No se pudieron leer las ACL del usuario y del agente.")
    ctx = dict(id="obo",label=t("Delegación con persona"),mode="obo",human=principal("human"),agent=principal("agent"),
               ceiling=principal("ceiling"),variants=variables)
    comparacion = dict(path=ruta,parameters=caso["parameters"],baseline_http=200 if decision else 403,
                       cases=[dict(id=c["id"],label=t(c["label"]),payload=c["payload"],allowed=c["expected"]) for c in caso["cases"]])
    return dict(scenario=escenario,namespace="serie",agent=ctx["agent"],contexts=[ctx],variants=variables,
                operator=None,checked_at=ident["checked_at"],comparison=comparacion)


def ejecutar(escenario, persona):
    config = preparar(escenario, persona)
    caso = catalogo(escenario)
    ruta = caso["path"]
    pasos = []
    with requests.Session() as cliente:
        cliente.trust_env=False
        for c in caso["cases"]:
            for variante in config["variants"]:
                restringida = variante["id"] == "restricted"
                esperado = 403 if restringida and not c["expected"] else config["comparison"]["baseline_http"]
                titulo = ("RAR restringido" if restringida else "Control") + " · " + c["label"]
                datos = variante["rar"]
                delegado = svc.delegar(persona, datos)
                if delegado.estado_rar != "recorded" or delegado.rar != evidencia.rar(datos):
                    raise laboratorio.ErrorLaboratorio("Verify no emitió el RAR solicitado.")
                proyectado = delegado.rar[0]
                parametros = {k:v for k,v in proyectado.items() if k.endswith("_parameters")}
                condicion = "El RAR limita los parámetros de esta petición." if restringida and not c["expected"] else None
                with trazas.paso("vault",titulo,"POST /v1/"+ruta,origen=delegado.origen,namespace="serie",vault_path=ruta,layer_mode="obo",
                                 layers=registro.OBO,rar=delegado.rar,rar_status="recorded",parameters=parametros,
                                 parameter_names=sorted(c["payload"]),expected_http=esperado,condition=condicion) as paso:
                    r=cliente.post(svc.vault_url+ruta,headers={"X-Vault-Namespace":"serie","X-Vault-Token":delegado.token,**paso["headers"]},
                                   json=c["payload"],verify=svc.ca,timeout=12)
                    trazas.recibir(paso,r)
                pasos.append(dict(operation=titulo,http=r.status_code,expected=esperado,ok=r.status_code==esperado,step_id=paso.get("step_id")))
    return dict(steps=pasos,ok=all(p["ok"] for p in pasos))


def comprobar_tarea(persona):
    """Pruebas de las tres capacidades con recursos de la serie y un perfil sintético."""
    from . import tareas
    fixture = catalogo("rar-revelado")["cases"][0]["payload"]
    pasos = []
    for op,ruta,datos in (("read",svc.RO,None),("write",svc.RW,None),("reveal",svc.DECRYPT,fixture)):
        cap = "read" if datos is None else "update"
        delegado = svc.delegar(persona,[svc.permiso(ruta,cap)])
        if delegado.estado_rar != "recorded":
            raise laboratorio.ErrorLaboratorio("Verify no confirmó los permisos solicitados.")
        esperado = 200 if tareas.permite(persona.nombre,persona.agente,op) else 403
        metodo = "GET" if datos is None else "POST"
        with trazas.paso("vault",ruta,metodo+" /v1/"+ruta,origen=delegado.origen,namespace="serie",vault_path=ruta,layer_mode="obo",
                         layers=registro.OBO,rar=delegado.rar,rar_status="recorded",expected_http=esperado) as paso:
            r = requests.request(metodo,svc.vault_url+ruta,headers={"X-Vault-Namespace":"serie","X-Vault-Token":delegado.token,
                                 **paso["headers"]},json=datos,verify=svc.ca,timeout=10)
            trazas.recibir(paso,r)
        pasos.append(dict(operation=ruta,http=r.status_code,expected=esperado,ok=r.status_code==esperado,step_id=paso.get("step_id")))
    return dict(ok=all(s["ok"] for s in pasos),steps=pasos)
