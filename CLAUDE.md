# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

The imported guidelines cover layout, basic commands, style and testing. This file adds the architecture and the behaviour that is easy to get wrong.

## More commands

Run from the repository root. `state` and `py` are used throughout.

```bash
state="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie"
py="$state/venv-agente/bin/python"

# One Python test (-k matches a substring)
PYTHONPATH=. "$py" -B -m unittest discover -s scripts/demo -k test_reconcile

# One web test
(cd portal/web && node --test --test-name-pattern='missing audit pair' tests/token-audit.test.mjs)

# Browser smoke test: simulated API, but needs the scenario 2 build already in $state/portal-web/dist
"$py" -B scripts/demo/browser_frontier.py

./demo.sh status              # read-only: portal and tunnels
./demo.sh extend              # republish code onto a running base (scenario 2)
./demo.sh frontier            # re-provision LLM identities/IDs only; does NOT publish portal code
./demo.sh remove --dry-run    # inventory of what remove would destroy
```

The Python unit tests, web tests and browser smoke test are offline. These have real effects:

- `./demo.sh verify`, `live_decision.py`, `live_evidence.py` and `live_rbac.py` run billable inference.
- `live_regression.py` modes: `labs` mutates and restores test identities, `form` writes a row, `chat` is billable, `ciba` emails a real person.
- `start`, `extend` and any republish end the portal's browser sessions.
- `remove`/`delete` destroys the cluster, its data and the Verify resources the series created, for both scenarios.

## Notebooks are the installer's source code

`scripts/demo/notebooks.py` builds the install plan from cells in notebooks 01–10 whose metadata has `serie_install` (`bash` or `bash-fence`). `serie.py` runs each notebook's tagged cells as one concatenated `bash -c` script under `set -euo pipefail`. Consequences:

- Editing a tagged cell changes the deployment. Preserve cell `id`s and metadata when editing notebooks; `serie.py` refers to the 05 cells `entorno`, `build` and `start` by ID.
- Tagged cells share shell variables and functions within a notebook, and run without stdin. Interactive exercises (logins, inference, CIBA) are left untagged.
- Once the base is running, `start` skips 01–04 and 06–10 and runs only `entorno`, `build` and `start` from 05. Changes to other tagged cells are therefore not applied by rerunning `start`.
- Notebooks 11–16 have no tagged cells. Their provisioning is `scripts/demo/provision.py`, plus `setup_tracing.py` for LangSmith.

Python packages are pinned in the 04 and 05 cells, plus the scenario 2 packages in `serie.py`.

## Portal build and the scenario 2 overlay

The running portal does not execute from this folder. The 05 `build` cell syncs to `$state/portal-web` (Astro build) and `$state/portal-runtime/portal` (Python), and launchd runs uvicorn from there on port 28088. Source edits have no effect until republished, and `verify` reports deployed files that differ from the repo.

For scenario 2, `frontier/portal/` is copied over `portal/` in a temporary directory before building. It replaces whole files; nothing is merged:

- A fix in `portal/X` never reaches scenario 2 if `frontier/portal/X` exists. Apply shared fixes to both copies. `diff -rq portal frontier/portal | grep differ` lists the overridden files.
- A file with no overlay copy (`ciba.py`, `registro.py`, `rar.py`, `laboratorio.py`…) serves both scenarios and must work with either version of the modules it imports.
- `npm run dev` or `npm run build` in `portal/web` shows only the scenario 1 frontend.
- Republishing from notebook 05 (`republicar = True`) reverts the portal to scenario 1.

## Authorization model

Vault makes every access decision; the portal only requests and explains it. There are two separate identity paths:

- **Data access, on behalf of a person (OBO).** `servicios.delegar()` obtains an actor token for the agent, then exchanges it with the person's token at IBM Verify, with a RAR entry (`vault:path_access`) per Vault path. Vault applies the intersection of the person's policies, the agent's registered ceiling and the RAR. The resulting JWT is sent directly as `X-Vault-Token`. MySQL users are short-lived Vault leases.
- **Inference, autonomous workload (scenario 2).** `frontier.issue()` uses a Verify client with a single-operation RAR. Each provider has two, one for the classifier and one for the agent, with separate Vault entities and provider accounts or keys; `trazas.stage` selects which one is used. Vault then issues an OIDC JWT, a SPIFFE JWT-SVID or a leased xAI key, and the two JWT types are exchanged with the provider for a Bearer. Each phase gets its own credential, so the first accepted question on a route issues two and a rejected one issues only the classifier's. The chat (`model_for(..., reuse=True)`) then reuses each phase's credential from process memory until 120 s before expiry; the cache key includes route, phase and a hash of `frontier.json`. Reused steps carry `issued_trace`. `SERIE_LLM_REUSE=0` disables this; probes and notebooks always issue. Credentials are never persisted. Every phase is limited to inference scopes. There is no fallback: a failed issue or exchange aborts the turn.

Changing the inference route must never change data permissions. The browser sends only the message text and a route ID; the server fixes destination, model and permissions.

Alice (writer) can save but not reveal, Bob (supervisor) can reveal but not save, and the independent Validator approves through CIBA. Expected 403s are part of the demo, not bugs.

## Traces and redaction

The demo's calls to Verify, Vault, MySQL and the LLM providers are wrapped in `trazas.paso()`, which feeds the trace inspector. For Vault it also supplies the `traceparent` header that `auditoria.py` matches against audit events. `evidencia.py` projects the HTTP exchange, replacing credentials with fingerprints. `observability.py` exports scenario 2 turns to LangSmith as metadata only, from an explicit field allowlist; message content stays in the local session. New calls that belong in a trace should use the same path, and new response fields must be explicitly projected there. The portal's own metadata reads (`permisos.lector()`, `auditoria.py`) are deliberately outside the trace.

`permisos.reglas()` parses only the HCL subset the lab writes. A policy using other syntax makes the displayed decision "indeterminate", so keep lab policies in that form.

## Vault namespaces and private state

- `serie` holds the main demo. `serie-lab` holds the destructive exercises from 06 and 07 and their portal versions. Keep experiments that revoke or delete identities in `serie-lab`.
- All runtime state, secrets, logs and reports live in `$state`, outside Google Drive. After a failure, read `$state/last-run.json` and `$state/logs/`; portal output is in `$state/portal.log`.
- `serie.py` lists the state files it owns in `MANAGED`. Add new generated files there so `remove` cleans them up.
- The lab uses its own kubeconfig (`$state/kubeconfig`) and the `vault-agentic-serie` Minikube profile. Never run `kubectl` or `minikube` against the default context.

## Language

Code identifiers, comments and notebooks are mostly in Spanish. Spanish source strings are the translation keys, so changing one means updating its English entry: `idioma.py` (`EN`) for the backend, `translations.en.json` and `trace.en.json` for the frontend. `idioma.py` and `translations.en.json` also have overlay copies. A missing entry silently falls back to Spanish.

`README.md` and `README_ES.md` are translations of each other; update both. `FRONTIER.md` and `VERIFICACION.md` exist only in Spanish.
