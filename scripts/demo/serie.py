"""Ciclo de vida del despliegue educativo de Lumen para macOS."""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

from provision import provision, inputs
from notebooks import ROOT, execute, plan
from verify_inventory import Verify

PROFILE = "vault-agentic-serie"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state") / PROFILE
LABEL = "info.merchan.lumen-serie.portal"
SVC = f"gui/{os.getuid()}/{LABEL}"
URL = "http://127.0.0.1:28088"
PORTS = {28443:("vault","pod/vault-0","28443:8200"),23306:("mysql","svc/mysql-enterprise","23306:3306")}
BLOCKS = {"database-read":["database/creds/chatbot-readonly","database/creds/chatbot-readwrite","database/creds/serie-aprobacion"],
          "database-write":["database/creds/chatbot-readwrite","database/creds/serie-aprobacion"],
          "decrypt":["transit/decrypt/lumen-applications","transform/decode/lumen-dni","transform/decode/lumen-iban"]}
INACTIVE = "# Serie: bloqueo inactivo."
MANAGED = """tracing-reader.json frontier-origin frontier.json llm-operadores.json kubeconfig vault.ca vault.key cluster-keys.json status.json db-inicial kmip-ca.pem kmip-cert.pem kmip-key.pem
kmip-client.json okvclient.ora verify-registry serie-lab tareas laboratorio.json laboratorio-inspector.json portal-clientes.json
portal-inspector.json registro-operador.json agentes-tarea.json ciba.json rar-perfiles.json laboratorio.lock laboratorio-pendiente.json
registro-pendiente.json auditoria portal-runtime portal-web venv venv-agente minikube forward-23306.pid forward-28443.pid
forward-23306.log forward-28443.log portal.log tls.log minikube-start.log""".split()


def need(condition,message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def put(path,data):
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.write("\n")
    os.replace(f.name,path)


def env():
    out = os.environ.copy()
    for k in ("LANGSMITH_API_KEY","XAI_MANAGEMENT_API_KEY","VAULT_TOKEN","VAULT_NAMESPACE","VAULT_SKIP_VERIFY","VAULT_AGENT_ADDR","VAULT_CLIENT_CERT","VAULT_CLIENT_KEY",
              "OPENAI_ADMIN_API_KEY","OPENAI_API_KEY","ORACLE_REG_PASSWORD","VAULT_LICENSE","VAULT_HEADERS","VAULT_TLS_SERVER_NAME","BASH_ENV","ENV","SHELLOPTS","BASHOPTS"):
        out.pop(k,None)
    out.update(KUBECONFIG=str(STATE/"kubeconfig"),MINIKUBE_HOME=str(STATE/"minikube"),VAULT_ADDR="https://127.0.0.1:28443",
               VAULT_CACERT=str(STATE/"vault.ca"),SERIE_DIR=str(STATE),LC_ALL="C",PYTHONDONTWRITEBYTECODE="1")
    return out


def command(args, *, check=True, cfg=None, timeout=40, data=None):
    return subprocess.run(list(map(str,args)),env=cfg or env(),input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          text=True,check=check,timeout=timeout)


def kube(*args):
    return command(["kubectl","--context",PROFILE,*args]).stdout


def vault(*args,namespace="serie",data=None):
    cfg=env()
    cfg.update(VAULT_NAMESPACE=namespace,VAULT_TOKEN=read(STATE/"cluster-keys.json")["root_token"])
    return command(["vault",*args],cfg=cfg,data=data).stdout


def health():
    with urllib.request.urlopen(URL+"/health",timeout=4) as r:
        result=json.load(r)
    need(result.get("service")=="lumen-serie" and result.get("status")=="ok","El puerto 28088 no sirve el portal de la serie")
    return result


def listener(port):
    r=command(["lsof","-nP","-t",f"-iTCP:{port}","-sTCP:LISTEN"],check=False)
    if r.returncode==1 and not r.stdout and not r.stderr:
        return None
    ids=set(r.stdout.split())
    need(r.returncode==0 and len(ids)==1 and next(iter(ids)).isdigit(),f"No se pudo identificar al propietario de {port}")
    return int(ids.pop())


def owned_process(port):
    pid=listener(port)
    if port==28088:
        service=command(["launchctl","print",SVC],check=False)
        if service.returncode:
            need(pid is None,"Puerto 28088 ocupado por otro servicio")
            return False
        need(str(STATE/"portal-runtime") in service.stdout and str(STATE/"venv-agente/bin/python") in service.stdout,
             "El servicio launchd pertenece a otra instalación")
        if pid:
            need(re.search(rf"(?m)^\s*pid = {pid}$",service.stdout),"El puerto 28088 pertenece a otro proceso")
        return True
    if pid is None:
        return False
    ns,target,ports=PORTS[port]
    saved=STATE/f"forward-{port}.pid"
    need(saved.is_file() and saved.read_text().strip()==str(pid),f"Puerto {port} ocupado por otro proceso")
    cmd=command(["ps","-p",str(pid),"-o","command="]).stdout.strip()
    expected=f"kubectl --kubeconfig {STATE}/kubeconfig --context {PROFILE} -n {ns} port-forward --address 127.0.0.1 {target} {ports}"
    need(cmd==expected or cmd.endswith("/"+expected),f"El túnel {port} pertenece a otra instalación")
    return pid


def check_cluster(*,removing=False):
    profile=STATE/"minikube/.minikube/profiles"/PROFILE/"config.json"
    exists=command(["podman","container","exists",PROFILE],check=False)
    need(exists.returncode in (0,1),"Podman no está disponible")
    if exists.returncode==0:
        need(profile.is_file(),"Existe un contenedor homónimo sin perfil privado de la serie")
        labels=json.loads(command(["podman","inspect",PROFILE,"--format","{{json .Config.Labels}}"]).stdout)
        need(labels.get("name.minikube.sigs.k8s.io")==PROFILE and labels.get("created_by.minikube.sigs.k8s.io")=="true",
             "El contenedor homónimo es ajeno al perfil")
    profiles_dir=profile.parent.parent
    if removing and profiles_dir.exists():
        need(not {p.name for p in profiles_dir.iterdir() if p.is_dir()}-{PROFILE},"Hay otros perfiles en el directorio privado")
    if (STATE/"kubeconfig").is_symlink() or (STATE/"minikube").is_symlink():
        raise ValueError("El kubeconfig o MINIKUBE_HOME es un enlace a otro entorno")
    if not profile.exists():
        if (STATE/"kubeconfig").exists() and (STATE/"kubeconfig").stat().st_size:
            config=json.loads(command(["kubectl","config","view","-o","json"]).stdout)
            empty=not any(config.get(k) for k in ("clusters","users","contexts","current-context"))
            need(removing and empty,"Hay un kubeconfig previo sin perfil privado")
        return
    config=read(profile)
    need(config["Name"]==PROFILE and config["Driver"]=="podman" and config["KubernetesConfig"]["ClusterName"]==PROFILE,
         "Perfil Minikube inesperado")
    contexts=command(["kubectl","config","view","-o","json"]).stdout
    context_config=json.loads(contexts)
    if removing:
        for field in ("clusters","users","contexts"):
            need({item["name"] for item in context_config.get(field) or []}=={PROFILE},
                 "El kubeconfig privado contiene otras credenciales o contextos")
    cluster=next((v["cluster"] for v in context_config["clusters"] or [] if v["name"]==PROFILE),{})
    ca=cluster.get("certificate-authority","")
    need(ca and Path(ca).resolve().is_relative_to((STATE/"minikube").resolve()),"La CA del clúster pertenece a otro perfil")
    if removing:
        profiles={p.name for p in profile.parent.parent.iterdir() if p.is_dir()}
        need(profiles=={PROFILE},"Hay otros perfiles en el directorio de Minikube")
        need(kube("get","nodes","-o","jsonpath={.items[*].metadata.name}").strip()==PROFILE,"El nodo no pertenece a la serie")
        namespaces=set(kube("get","namespaces","-o","jsonpath={.items[*].metadata.name}").split())
        need(namespaces and not namespaces-{"default","kube-system","kube-node-lease","kube-public","vault","mysql"},
             "El clúster contiene namespaces ajenos a la serie")


def current_status():
    healthy=True
    for port in (*PORTS,28088):
        try:
            active=owned_process(port)
            if port==28088 and active:
                health()
            print(f"{port} ·", "activo" if active else "detenido")
            healthy=healthy and bool(active)
        except (ValueError,OSError) as exc:
            print(f"{port} · {exc}")
            healthy=False
    return healthy


def stop():
    targets={p:owned_process(p) for p in (28088,*PORTS)}
    if targets[28088]:
        command(["launchctl","bootout",SVC])
    for p in PORTS:
        if targets[p] and owned_process(p)==targets[p]:
            os.kill(targets[p],signal.SIGTERM)
    for _ in range(50):
        if not any(listener(p) for p in targets):
            break
        time.sleep(.1)
    else:
        raise ValueError("Hay listeners pendientes de detener")
    for p in PORTS:
        (STATE/f"forward-{p}.pid").unlink(missing_ok=True)
    print("Portal y túneles detenidos. El clúster y sus datos siguen disponibles.")


def project_key():
    file = STATE/"openai-serie.json"
    if file.exists():
        need(read(file).get("api_key"), "Revisa openai-serie.json")
    else:
        need(os.getenv("OPENAI_API_KEY"), "El escenario 1 necesita OPENAI_API_KEY")
        put(file, {"api_key": os.environ["OPENAI_API_KEY"]})


def preflight(scenario=2):
    need(sys.platform=="darwin","El portal de esta entrega usa launchd en macOS")
    need(not STATE.is_symlink(),"El estado privado no debe ser un enlace simbólico")
    for tool in "bash podman minikube kubectl helm vault uv npm node jq openssl oauth2c lsof rsync perl curl launchctl uuidgen".split():
        need(shutil.which(tool),f"Falta {tool} en PATH")
    need(STATE.is_absolute(), "XDG_STATE_HOME debe ser absoluto")
    need(command(["helm","version","--short"]).stdout.startswith("v4."),"Se necesita Helm 4")
    check_cluster()
    for p in (*PORTS,28088):
        owned_process(p)
    need(not listener(29876),"El callback educativo 29876 está ocupado")
    for name in ("VERIFY_TENANT","VERIFY_ADMIN_CLIENT_ID","VERIFY_ADMIN_CLIENT_SECRET"):
        need(os.environ.get(name),"Falta "+name+" en el entorno privado")
    need((STATE/"vault.hclic").is_file() or os.environ.get("VAULT_LICENSE"),"Falta la licencia Vault Enterprise")
    need((STATE/"oracle.json").is_file() or (os.environ.get("ORACLE_REG_EMAIL") and os.environ.get("ORACLE_REG_PASSWORD")),
         "Falta el login de Oracle Container Registry")
    if scenario == 2:
        inputs()
    else:
        need((STATE/"openai-serie.json").exists() or os.getenv("OPENAI_API_KEY"),
             "El escenario 1 necesita OPENAI_API_KEY o la clave de proyecto del cuaderno 04")
    need((STATE/"ciba.json").is_file() or (STATE/"validador.json").is_file() or all(os.environ.get(k) for k in
         ("CIBA_VALIDADOR_SCIM","CIBA_VALIDADOR_CORREO","CIBA_VALIDADOR_REALM")), "Configura el usuario federado del Validador CIBA")
    client = Verify(STATE)
    if (STATE/"ciba.json").is_file() or (STATE/"validador.json").is_file():
        f = "ciba.json" if (STATE/"ciba.json").is_file() else "validador.json"
        selected = read(STATE/f)
        uid,mail,realm = selected["validator"],selected["hint"]["username"],selected["hint"]["realm"]
    else:
        uid,mail,realm = (os.environ["CIBA_VALIDADOR_"+key] for key in ("SCIM","CORREO","REALM"))
    need(re.fullmatch(r"[a-zA-Z0-9_-]+",uid),"ID SCIM inválido")
    user=client.call("/v2.0/Users/"+uid)
    need(user["active"] and user["userName"]==mail+"@"+realm and
         any(e.get("value")==mail for e in user.get("emails",[])), "Revisa la identidad federada del Validador")
    return client


def prepare_inputs():
    lic=STATE/"vault.hclic"
    if not lic.exists():
        val=os.environ["VAULT_LICENSE"]
        if val.startswith(("/", "./", "../", "~/")) and "\n" not in val:
            shutil.copyfile(Path(val).expanduser(),lic)
        else:
            lic.write_text(val.strip()+"\n")
        lic.chmod(0o600)
    if not (STATE/"oracle.json").exists():
        command(["podman","login","--authfile",STATE/"oracle.json","--username",os.environ["ORACLE_REG_EMAIL"],
                 "--password-stdin","container-registry.oracle.com"], data=os.environ["ORACLE_REG_PASSWORD"])



def kernel(log):
    py=STATE/"venv/bin/python"
    for args in (["uv","venv","--allow-existing","--python","3.12",STATE/"venv"],
                 ["uv","pip","install","--python",py,"bash_kernel","jupyterlab"],[py,"-m","bash_kernel.install","--sys-prefix"]):
        subprocess.run(args,cwd=ROOT,env=env(),stdout=log,stderr=subprocess.STDOUT,check=True)


def verify(inference, *, published=False, scenario=None):
    info=health()
    active=2 if "routes" in info else 1
    need(scenario in (None,active), "El escenario publicado no coincide con el solicitado")
    if active==2:
        need(set(info["routes"])=={"openai-oidc","openai-spiffe","claude-oidc","claude-spiffe","xai-dynamic"},
             "Faltan rutas de Dynamic Frontier")
    print("Escenario activo",active)
    check_cluster()
    for port in (*PORTS,28088):
        need(owned_process(port),f"Servicio detenido en {port}")
    for lang in ("es","en"):
        require_page=STATE/"portal-web/dist"/lang/"laboratorio.html"
        req=urllib.request.Request(URL+"/laboratorio",headers={"Cookie":"lumen_serie_lang="+lang})
        with urllib.request.urlopen(req,timeout=5) as res:
            need(require_page.is_file() and require_page.stat().st_size>100 and res.getheader("Content-Language")==lang
                 and res.read()==require_page.read_bytes(),"El portal no sirve el laboratorio "+lang)
    print("Portal · Laboratorio servido en español e inglés")
    sql = """SELECT PLUGIN_STATUS FROM INFORMATION_SCHEMA.PLUGINS WHERE PLUGIN_NAME='keyring_okv';
SELECT NAME,ENCRYPTION FROM INFORMATION_SCHEMA.INNODB_TABLESPACES
 WHERE NAME IN ('scripting/energy_plans','scripting/energy_applications') ORDER BY NAME;"""
    rows=command(["kubectl","--context",PROFILE,"-n","mysql","exec","-i","mysql-enterprise-0","-c","mysql","--",
        "sh","-c",'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot --batch --skip-column-names'],data=sql).stdout.splitlines()
    need(rows==["ACTIVE","scripting/energy_applications\tY","scripting/energy_plans\tY"],"Revisa KMIP y el cifrado en reposo de las tablas")
    print("MySQL · keyring_okv activo y dos tablas con ENCRYPTION=Y")
    sources = {p.name:p for p in (ROOT/"portal").glob("*.py")}
    if active==2:
        sources.update({p.name:p for p in (ROOT/"frontier/portal").glob("*.py")})
    for path in sources.values():
        deployed=STATE/"portal-runtime/portal"/path.name
        if not deployed.is_file() or deployed.read_bytes()!=path.read_bytes():
            need(not published,f"El despliegue no coincide con {path.name}")
            print(f"  Actualización de código pendiente de publicar: {path.name}")
    if published:
        block_action("blocks",None,required=True)
    result=command([STATE/"venv-agente/bin/python",Path(__file__).with_name("probe.py"),*(["--inference"] if inference else [])],
                   check=False,timeout=700)
    print(result.stdout,end="")
    need(result.returncode==0,result.stderr.strip() or "Error en las pruebas funcionales")
    test=command(["npm","test","--prefix",STATE/"portal-web"],timeout=90)
    print(next((s for s in test.stdout.splitlines() if " pass " in s), "Pruebas del portal superadas"))


def block_action(action, target, *, required=False):
    path="identity/group/name/serie-controles"
    try:
        details=vault("read","-format=json",path)
    except subprocess.CalledProcessError as exc:
        if (exc.stderr or "").strip()!=f"No value found at {path}":
            raise
        message="Los controles todavía requieren la celda controles-vault del cuaderno 10 o un despliegue con ./demo.sh start."
        if action=="blocks" and not required:
            print(message)
            return
        raise ValueError(message) from None
    g=json.loads(details)["data"]
    marker=(STATE/"tareas/identificador").read_text().strip()
    need(g["metadata"]["serie"]==marker and set(g["policies"])=={"serie-block-"+k for k in BLOCKS},
         "El grupo de controles no corresponde a esta instalación")
    names=["serie-alice","serie-bob","serie-validador"]
    expected={vault("read","-field=id","identity/entity/name/"+n).strip() for n in names}
    need(set(g["member_entity_ids"])==expected,"Miembros inesperados en el grupo de controles")
    for key in ([target] if target else BLOCKS):
        policy="serie-block-"+key
        blocked="\n".join('path "'+p+'" { capabilities = ["deny"] }' for p in BLOCKS[key])
        before=vault("policy","read",policy).strip()
        need(before in (INACTIVE,blocked),"La ACL fue modificada fuera del control de la serie: "+policy)
        if action!="blocks":
            after=blocked if action=="block" else INACTIVE
            vault("policy","write",policy,"-",data=after+"\n")
            before=vault("policy","read",policy).strip()
            need(before==after,"La ACL leída difiere de la solicitada")
        print(key,"·","bloqueado" if before==blocked else "sin bloqueo adicional")


def minikube_volume():
    exists=command(["podman","volume","exists",PROFILE],check=False)
    if exists.returncode==1:
        return None
    need(exists.returncode==0,"No se pudo consultar el volumen de Minikube")
    volume=json.loads(command(["podman","volume","inspect",PROFILE]).stdout)[0]
    labels=volume.get("Labels") or {}
    need(volume["Name"]==PROFILE and labels.get("name.minikube.sigs.k8s.io")==PROFILE
         and labels.get("created_by.minikube.sigs.k8s.io")=="true",
         "El volumen Podman homónimo no pertenece al perfil de la serie")
    users=command(["podman","ps","-a","--filter","volume="+PROFILE,"--format","{{.Names}}"]).stdout.splitlines()
    need(not set(users)-{PROFILE},"Otro contenedor utiliza el volumen del perfil")
    return volume["CreatedAt"]


def remove(dry):
    for p in (*PORTS,28088):
        owned_process(p)
    check_cluster(removing=True)
    volume=minikube_volume()
    profile=STATE/"minikube/.minikube/profiles"/PROFILE/"config.json"
    receipt=STATE/"retirada-volumen.json"
    need(not receipt.is_symlink(),"El registro del volumen apunta a otro entorno")
    if volume and not profile.is_file():
        need(receipt.is_file() and read(receipt)=={"profile":PROFILE,"created":volume},
             "El volumen no tiene perfil privado ni una retirada previa acreditada en esta instalación")
    for name in MANAGED:
        need(not (STATE/name).is_symlink(),"Ruta gestionada es un enlace: "+name)
    has_verify=any((STATE/name).exists() for name in ("verify-registry","serie-lab","tareas","ciba.json","laboratorio.json"))
    client=Verify(STATE) if has_verify else None
    targets=client.inventory() if client else []
    print("Perfil Minikube:",PROFILE,"· portal 28088 · túneles 23306 y 28443")
    if volume:
        print("Volumen Podman del nodo:",PROFILE)
    if dry and profile.is_file():
        for namespace in ("vault","mysql"):
            resources=kube("get","pod,pvc","-n",namespace,"-o","name").splitlines()
            print(f"  {namespace}:",", ".join(resources) or "sin pods ni PVC")
    print("Verify:", ", ".join(t[1] for t in targets) or "sin recursos registrados")
    items=[name for name in MANAGED if (STATE/name).exists()]
    print("Estado local:",", ".join(items) or "vacío")
    if (STATE/"frontier.json").is_file() and profile.is_file():
        print("Vault serie · revocar leases de xai/creds/lumen/ y lumen-classifier/ antes de retirar el perfil")
    print("Se conservan .env, licencia, login Oracle, confianza externa, Validador, informes y el tipo RAR compartido.")
    if dry:
        return
    if (STATE/"ciba.json").is_file():
        ciba=read(STATE/"ciba.json")
        put(STATE/"validador.json",{k:ciba[k] for k in ("validator","hint")})
    if (STATE/"frontier.json").is_file() and profile.is_file():
        vault("lease","revoke","-prefix","-sync","xai/creds/lumen/")
        if "classifiers" in read(STATE/"frontier.json"):
            vault("lease","revoke","-prefix","-sync","xai/creds/lumen-classifier/")
    stop()
    if client:
        client.remove(targets)
        need(not client.inventory(),"Verify aún contiene recursos de la serie")
    if profile.is_file():
        if volume:
            put(receipt,{"profile":PROFILE,"created":volume})
        command(["minikube","delete","-p",PROFILE],timeout=300)
        need(command(["podman","container","exists",PROFILE],check=False).returncode==1,
             "El contenedor del perfil sigue presente")
        need(not profile.exists(),
             "Minikube aún conserva el perfil")
    remaining=minikube_volume() if volume else None
    if remaining is not None:
        need(remaining==volume,"El volumen del perfil ha cambiado durante la retirada")
        command(["podman","volume","rm",PROFILE])
        need(minikube_volume() is None,"El volumen Podman del perfil sigue presente")
    receipt.unlink(missing_ok=True)
    # Private inputs and unrecognized files in the state root are intentionally retained.
    for name in items:
        p=STATE/name
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)


def options():
    p=argparse.ArgumentParser(prog="./demo.sh",description="Lumen · Vault Agent Registry · http://localhost:28088",
        epilog="Configuración Bash privada en ~/.local/state/vault-agentic-serie/.env. start es la acción predeterminada.")
    s=p.add_subparsers(dest="action",required=True)
    start=s.add_parser("start",aliases=["up"],help="instalar, reconciliar y arrancar la serie")
    s.add_parser("verify",help="probar servicios, permisos, auditoría e inferencia real")
    start.add_argument("--scenario",type=int,choices=(1,2),default=2,help="1 Agent Registry · 2 Dynamic Frontier (predeterminado)")
    start.add_argument("--mcp-mode",choices=["off"],default="off")
    start.add_argument("--dry-run",action="store_true",help="mostrar fases y puertos sin modificar el entorno")
    for name,text in [("check","comprobar requisitos, puertos y acceso a Verify"),("status","consultar portal y túneles"),
                      ("stop","detener portal y túneles conservando el clúster"),("kernels","preparar Jupyter y los kernels"),("extend","añadir el escenario 2 a la serie en marcha"),("frontier","configurar las cinco rutas de inferencia"),
                      ("blocks","consultar los controles administrativos de Vault")]:
        sub=s.add_parser(name,help=text)
        if name=="check":
            sub.add_argument("--scenario",type=int,choices=(1,2),default=2)
    for name in ("block","unblock"):
        s.add_parser(name,help="modificar una ACL administrativa").add_argument("target",choices=BLOCKS)
    remove_cmd=s.add_parser("remove",aliases=["delete"],help="eliminar el perfil Minikube, sus datos y los recursos propios de la serie")
    remove_cmd.set_defaults(action="remove")
    remove_cmd.add_argument("--dry-run",action="store_true",help="mostrar el inventario que se eliminaría")
    args=p.parse_args(sys.argv[1:] or ["start"])
    if args.action=="up":
        args.action="start"
    return args


@contextlib.contextmanager
def locked():
    with (STATE/"deploy.lock").open("a+") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Hay otra operación demo.sh en curso") from None
        yield


class RunOutput:
    def __init__(self, terminal, log):
        self.terminal = terminal
        self.log = log

    def write(self, text):
        self.log.write(text)
        return self.terminal.write(text)

    def flush(self):
        self.terminal.flush()
        self.log.flush()


def main():
    args=options()
    stages=plan()
    action=args.action
    scenario=getattr(args,"scenario",2)
    if action=="start" and args.dry_run:
        print("Escenario",scenario,"· Agent Registry" if scenario==1 else "· Dynamic Frontier")
        print("Minikube vault-agentic-serie · Vault 28443 · MySQL 23306 · portal 28088")
        print("Verify PKCE 29876 ·", "OpenAI directo" if scenario==1 else "OpenAI + Claude (OIDC y SPIFFE) · xAI (lease)")
        for path,cells in stages:
            print(f"  {path.name} · "+", ".join(c[0] for c in cells if c[0]!="start"))
        if scenario==2:
            print("  Si 01–10 están activos, se reutilizan sin reinstalar.")
            for book in sorted(ROOT.glob("1[1-6]-*.ipynb")):
                print(" ",book.name)
        print("  Publicación del portal (celda start del capítulo 05) y verificación del despliegue.")
        print("Los ejercicios de login y el envío opcional de correo CIBA se inician desde los cuadernos o el portal.")
        return
    if action=="status":
        if not current_status():
            sys.exit(1)
        return
    if action=="check":
        preflight(scenario)
        print("Requisitos, propietario de los puertos, perfil y autenticación en Verify comprobados.")
        return
    if action=="remove" and args.dry_run:
        remove(True)
        return
    os.umask(0o077)
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    need(not STATE.is_symlink() and STATE.stat().st_uid==os.getuid(),"Directorio privado no válido")
    with locked():
        run_id=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        reports=STATE/"reports"
        reports.mkdir(exist_ok=True)
        logs=STATE/"logs"
        logs.mkdir(exist_ok=True)
        log_path=logs/f"{run_id}-{action}.log"
        report={"run":run_id,"action":action,"completed":False,"steps":[]}
        if action in ("start","extend"):
            report["scenario"]=scenario
        with log_path.open("w") as log:
            def save():
                put(STATE/"last-run.json",report)
                put(reports/f"{run_id}-{action}.json",report)
            def step(name, work):
                print("→",name,flush=True)
                entry={"name":name,"passed":False}
                report["steps"].append(entry)
                save()
                log.write("→ "+name+"\n")
                log.flush()
                try:
                    with contextlib.redirect_stdout(RunOutput(sys.stdout,log)):
                        work()
                except BaseException as exc:
                    if isinstance(exc,subprocess.CalledProcessError):
                        diagnostic = exc.stderr or f"Salida {exc.returncode}; consulta la última celda anterior."
                    else:
                        diagnostic = str(exc)
                    log.write(str(diagnostic).rstrip()+"\n")
                    raise
                entry["passed"]=True
                save()
            try:
                if action in ("start","extend"):
                    step("Requisitos y Verify",lambda:preflight(scenario))
                    ready=all((STATE/name).is_file() for name in ("ciba.json","portal-clientes.json",
                        "agentes-tarea.json","laboratorio.json","auditoria/lector.json","venv-agente/bin/python"))
                    ready=ready and all(owned_process(port) for port in PORTS)
                    need(ready or action!="extend","Reanuda la base con ./demo.sh start --scenario 2")
                    if scenario==1:
                        step("OpenAI directo",project_key)
                    if not ready:
                        step("Entradas privadas",prepare_inputs)
                        step("Jupyter y kernel Bash",lambda:kernel(log))
                    else:
                        print("Se reutilizan los servicios y las identidades de la serie en marcha.")
                    for path,cells in stages:
                        if path.name.startswith("05-"):
                            start_cell=[c for c in cells if c[0] in ("entorno","start")]
                            cells=[c for c in cells if c[0]!="start" and (not ready or c[0] in ("entorno","build"))]
                        elif ready:
                            continue
                        step(path.name,lambda:execute(cells,env(),log,dynamic=scenario==2))
                    if scenario==2:
                        step("Dependencias de inferencia",lambda:command(["uv","pip","install","--python",STATE/"venv-agente/bin/python",
                            "langchain-anthropic==1.8.0","anthropic==2.16.0","PyJWT[crypto]==2.15.1"],timeout=180))
                        step("11–14 · Identidades y motores",lambda:provision(STATE,vault,kube,put))
                    step("Publicar el portal",lambda:execute(start_cell,env(),log))
                    step("Verificación del despliegue",lambda:verify(False,published=True,scenario=scenario))
                elif action=="verify":
                    step("Verificación del despliegue e inferencia",lambda:verify(True))
                elif action=="kernels":
                    step("Jupyter y Bash",lambda:kernel(log))
                    cells=next(c for path,c in stages if path.name.startswith("04-"))
                    step("Python · Vault Agentic",lambda:execute(cells,env(),log))
                elif action=="frontier":
                    check_cluster()
                    step("Identidades LLM",lambda:provision(STATE,vault,kube,put))
                elif action=="remove":
                    step("Retirada de la serie",lambda:remove(False))
                elif action=="stop":
                    step("Detener procesos locales",stop)
                else:
                    step("Controles de Vault",lambda:block_action(action,getattr(args,"target",None)))
                report["completed"]=True
            finally:
                save()
                print("Informe:",STATE/"last-run.json")
                if not report["completed"]:
                    print("Registro privado:",log_path,file=sys.stderr)


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,KeyError,subprocess.SubprocessError) as e:
        # Never echo command lines: an external tool can include a private input.
        message=str(e) if not isinstance(e,subprocess.SubprocessError) else "Falló una herramienta externa. Consulta la fase y su registro privado."
        print(message,file=sys.stderr)
        sys.exit(1)
