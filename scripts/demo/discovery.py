"""Loopback-only discovery origin. Serve four public documents, never proxy arbitrary paths."""
import json
import os
import ssl
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MOUNTS = ("/v1/serie/identity/oidc", "/v1/serie/spiffe")
PATHS = {mount + "/.well-known/" + resource: mount for mount in MOUNTS
         for resource in ("openid-configuration", "keys")}


def public_document(path, data, origin):
    issuer = origin + PATHS[path]
    if path.endswith("/keys"):
        keys = data["keys"]
        if not keys or any(k.get("kty") != "RSA" or not all(k.get(f) for f in ("n","e","kid")) for k in keys):
            raise ValueError("Invalid public keys")
        return {"keys": [{f:k[f] for f in ("kid","kty","alg","use","n","e") if f in k} for k in keys]}
    if data["issuer"] != issuer or data["jwks_uri"] != issuer + "/.well-known/keys":
        raise ValueError("Unexpected issuer")
    return {f:data[f] for f in ("issuer","jwks_uri","id_token_signing_alg_values_supported",
            "response_types_supported","subject_types_supported") if f in data}


class Public(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in PATHS:
            return self.send_error(404)
        try:
            with self.server.vault.open("https://127.0.0.1:28443" + self.path,timeout=6) as result:
                data = public_document(self.path,json.load(result),self.server.origin)
        except Exception:
            return self.send_error(503)
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","public, max-age=30")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie"
    origin = (state/"frontier-origin").read_text().strip()
    tls = ssl.create_default_context(cafile=str(state/"vault.ca"))
    with ThreadingHTTPServer(("127.0.0.1",28089),Public) as server:
        server.origin = origin
        server.vault = urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=tls))
        print("Discovery · 127.0.0.1:28089 ·",origin,flush=True)
        server.serve_forever()
