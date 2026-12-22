"""Opt-in positive + negative authorization checks on each credential, classifier and agent."""
import sys
import os
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/"frontier"))
from portal import frontier, provider_permissions


if __name__ == "__main__":
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"vault-agentic-serie"
    failed = []
    for route in sys.argv[1:] or frontier.ROUTES:
        for phase in provider_permissions.PHASES:
            try:
                print(route, phase, *provider_permissions.probe(state, route, phase), flush=True)
            except RuntimeError as exc:
                failed.append(str(exc))
    if failed:
        raise SystemExit("\n".join(failed))

