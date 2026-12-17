"""Print the current Claude public signing key as an inline JWKS array."""
import argparse
import json
import os
from pathlib import Path
import sys
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "frontier"))
from portal import frontier


def public_key(state, mode):
    identity = frontier.inspect_identity(state, "claude-" + mode)
    mount = {"oidc": "identity/oidc", "spiffe": "spiffe"}[mode]
    with httpx.Client(verify=str(state / "vault.ca"), trust_env=False, timeout=15) as client:
        response = client.get(frontier.VAULT + "serie/" + mount + "/.well-known/keys")
        response.raise_for_status()
        key, = [k for k in response.json()["keys"] if k["kid"] == identity["kid"]]
    if key["kty"] != "RSA" or key["alg"] != "RS256":
        raise ValueError("Clave de firma inesperada")
    return {field: key[field] for field in ("kid", "kty", "alg", "use", "n", "e")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["oidc", "spiffe"])
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie"
    print(json.dumps([public_key(state, parser.parse_args().mode)]))
