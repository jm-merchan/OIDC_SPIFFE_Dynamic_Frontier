"""Configure an isolated Vault reader. Never pass the tracing key as an argument."""
import json
import os
import re
import shlex
import sys
from pathlib import Path
from urllib.parse import urlsplit

from serie import STATE, put, vault, locked


def setup(project_url, reference=None):
    raw = os.environ
    if reference:
        path = Path(reference).expanduser()
        if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
            raise ValueError("Protege el archivo de origen con chmod 600")
        raw = {k: shlex.split(v)[0] for line in path.read_text().splitlines()
               if line.startswith("LANGSMITH_") for k,v in [line.split("=", 1)] if v.strip()}
    if not re.fullmatch(r"https://(?:eu[.])?smith[.]langchain[.]com/o/[0-9a-f-]{36}/(?:a/[a-zA-Z0-9_-]+/)?projects/p/[0-9a-f-]{36}", project_url):
        raise ValueError("Indica la URL privada del proyecto")
    project = raw.get("LANGSMITH_PROJECT", "")
    endpoint = raw.get("LANGSMITH_ENDPOINT", "").rstrip("/")
    expected = "https://" + ("eu." if urlsplit(project_url).hostname.startswith("eu.") else "") + "api.smith.langchain.com"
    if not raw.get("LANGSMITH_API_KEY") or endpoint != expected or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", project):
        raise ValueError("Revisa el proyecto y la región de LangSmith")
    name = "serie-tracing"
    filename = STATE/"tracing-reader.json"
    acl = 'path "secrets/data/serie/langsmith" { capabilities = ["read"] }'
    if json.loads(vault("secrets","list","-format=json"))["secrets/"]["options"]["version"] != "2":
        raise ValueError("Se requiere secrets KV v2")
    if name in json.loads(vault("policy","list","-format=json")):
        if vault("policy","read",name).strip() != acl:
            raise ValueError("Política de otro propietario")
    else:
        vault("policy","write",name,"-",data=acl)
    role = "auth/serie-inspector/role/" + name
    vault("write",role,"token_policies="+name,"token_no_default_policy=true",
          "token_ttl=60s","token_max_ttl=60s","token_num_uses=1")
    role_id = vault("read","-field=role_id",role+"/role-id").strip()
    if not filename.exists() or json.loads(filename.read_text())["role_id"] != role_id:
        secret_id = vault("write","-field=secret_id","-f",role+"/secret-id").strip()
        put(filename, dict(role_id=role_id,secret_id=secret_id))
    vault("write","secrets/data/serie/langsmith","-",data=json.dumps({"data":{
        "key":raw["LANGSMITH_API_KEY"], "project":project,"url":project_url}}))
    print("Vault · serie-tracing · solo lectura de secrets/data/serie/langsmith")


if __name__ == "__main__":
    os.umask(0o077)
    with locked():
        setup(*sys.argv[1:])
