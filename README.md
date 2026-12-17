# Lumen · Vault Agent Registry · Dynamic Frontier

*[Versión en español](README_ES.md)*

The series brings together sixteen notebooks and a bilingual portal for exploring the decisions Vault makes. Alice prepares requests, Bob reads their own protected data, and an independent Validator approves through CIBA. The installer uses the same cells as the manual walkthrough. The environment for this release is macOS with Podman, a dedicated Minikube profile and dynamic credentials for OpenAI, Claude and xAI.

## Two cumulative scenarios

Choose one command. Both scenarios share the same profile and port. Switching rebuilds the portal and ends existing browser sessions while preserving data.

| Scenario | Start | Inference requirements |
| --- | --- | --- |
| 1 · Agent Registry · 01–10 | `./demo.sh start --scenario 1` | `OPENAI_API_KEY` or the project key from 04 |
| 2 · Dynamic Frontier · 11–16 | `./demo.sh start --scenario 2` | [Vault identities and xAI plugin](FRONTIER.md) |

Scenario 2 is the default. It reuses the running base or provisions it from scratch without a static OpenAI key. Use `./demo.sh extend` to require an existing running base.

### Scenario 2 notebooks

- [11 identidades llm](11-identidades-llm.ipynb)
- [12 oidc openai claude](12-oidc-openai-claude.ipynb)
- [13 spiffe openai claude](13-spiffe-openai-claude.ipynb)
- [14 xai dinamico](14-xai-dinamico.ipynb)
- [15 portal dynamic frontier](15-portal-dynamic-frontier.ipynb)
- [16 · Identity and LangSmith](16-identidad-y-langsmith.ipynb)

Preview and check prerequisites

```bash
./demo.sh start --scenario 2 --dry-run
./demo.sh check --scenario 2
```


`./demo.sh` and `./demo.sh up` also start the environment. Open the [portal](http://localhost:28088/) and sign in as Alice or Bob. The [lab](http://localhost:28088/laboratorio) gathers the tests and lets you open their traces. For [CIBA approval](http://localhost:28088/laboratorio?caso=ciba), Alice needs their own saved request, and the Validator confirms in Verify the reference shown in the portal.

## Requirements

Everything the series needs is in this section. The repository does not depend on any other project or on paths specific to your machine: the notebooks and the launcher only read this folder and the private directory `~/.local/state/vault-agentic-serie` (or `$XDG_STATE_HOME/vault-agentic-serie`). `./demo.sh check` checks the tools, the private inputs and access to Verify before anything is deployed.

**Machine.** macOS, because launchd keeps the portal running. Minikube starts with the Podman driver, 4 GB of memory and 2 CPUs. Local ports 28443 (Vault), 23306 (MySQL), 28088 (portal) and 29876 (`oauth2c` callback) must be free, plus 28888 if you open Jupyter Lab. You need outbound internet access to the Verify tenant, OpenAI, Claude and xAI, `container-registry.oracle.com` and the repositories that charts, images and packages are downloaded from. Vault is installed with the official HashiCorp chart and the `josemerchan/vault-xai:2.2.0-ent` image from Docker Hub, which is Vault Enterprise 2.2.0 with the xAI plugin; MySQL uses the `mysql/enterprise-server` 8.3.0 image from the Oracle registry.

**Tools on the `PATH`.**

| Tool | What it is used for | Version |
| --- | --- | --- |
| Podman, with its service running | Minikube driver and login to the Oracle registry | |
| Minikube and kubectl | Cluster for the `vault-agentic-serie` profile | |
| Helm | Installing Vault | 4.x; the launcher rejects any other |
| Vault CLI | Configuration and queries in all the notebooks | |
| uv | Creates the Python 3.12 environments in the private directory | |
| Node and npm | Building the portal (Astro 7) | Node 22.23.4 or later |
| jq, OpenSSL and curl | API calls, certificates and reading JSON | |
| oauth2c | Alice's and Bob's logins in 02 and 03 | Reference 1.21.1 (`brew install cloudentity/tap/oauth2c`) |
| python3 | `./demo.sh` launcher | 3.9 or later |

The launcher also checks for `bash`, `lsof`, `rsync`, `perl`, `launchctl` and `uuidgen`, which macOS already includes.

**What you don't need to install.** The `mysql` client runs inside the MySQL pod. Jupyter, the Bash kernel and the **Python · Vault Agentic** kernel are created with `uv` in `venv` and `venv-agente`, inside the private directory: either `./demo.sh start` or the cells in 01, 04 and 05 do this. Those same cells install the Python packages at pinned versions (`deepagents`, `langchain-openai`, `langchain-anthropic`, `pymysql`, `playwright` with its Chromium, `fastapi`, `uvicorn` and `PyJWT`), and `npm ci` installs the portal's packages from `package-lock.json`.

**Accounts, licenses and private inputs.** All of them are provided in the private `.env`, whose template is `.env.example`, or as files in the private directory.

| What you need | How to provide it | Notes |
| --- | --- | --- |
| Vault Enterprise license with KMIP and Transform | `vault.hclic` or `VAULT_LICENSE` | |
| Oracle account with access to the `mysql/enterprise-server` image | `oracle.json` (`podman login --authfile`) or `ORACLE_REG_EMAIL` and `ORACLE_REG_PASSWORD` | |
| IBM Verify tenant and an administrative client | `VERIFY_TENANT`, `VERIFY_ADMIN_CLIENT_ID` and `VERIFY_ADMIN_CLIENT_SECRET` | The client manages OIDC applications, STS clients, standard users and groups, passwords and assignments, and queries RAR types. If the tenant does not have `vault:path_access`, the client also needs permission to create it. |
| CIBA Validator: an existing, active Verify account other than Alice and Bob | `CIBA_VALIDADOR_SCIM`, `CIBA_VALIDADOR_CORREO` and `CIBA_VALIDADOR_REALM` | Only takes part in 10, but `check` and `start` require it. It receives a real approval email. |
| LLM | `FRONTIER_DOMAIN`, `XAI_MANAGEMENT_API_KEY`, WIF | [Dynamic Frontier](FRONTIER.md) |

Complete 01–10 before starting 11 manually. Republishing from 05 restores the scenario 1 portal.

## First installation

Start by meeting the [requirements](#requirements). Notebook 01 explains how to get access to the MySQL Enterprise image and the Vault Enterprise license with KMIP and Transform.

The launcher reads `.env` in the project folder when it exists. This lab's local file loads the private values from outside Google Drive. Git ignores `.env` and allows `.env.example` to be versioned. If the project file is missing, the launcher reads the one in the private directory directly. Both files accept `0600` or `0400` permissions. If you already have the lab configured, you can skip to `./demo.sh check`.

```bash
umask 077
serie_dir="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie"
mkdir -p "$serie_dir"
test -e "$serie_dir/.env" || install -m 600 .env.example "$serie_dir/.env"
```

- **IBM Verify.** Fill in the three `VERIFY_*` variables for the tenant and its administrative client. The notebooks create their own clients, two lab accounts and their groups. The CIBA Validator is identified by the SCIM ID, email and realm of an existing federated account. If a resource name already belongs to another installation, provisioning stops.
- **Vault and Oracle.** You can prepare `vault.hclic` and `oracle.json` as in [notebook 01](01-vault-y-mysql.ipynb) or set `VAULT_LICENSE`, `ORACLE_REG_EMAIL` and `ORACLE_REG_PASSWORD` in the private configuration.
- [Five inference routes and issuer setup](FRONTIER.md).

| Action | What it checks or changes |
| --- | --- |
| `start`, `up` | Provision Vault, MySQL with KMIP, Verify, the agents, the ACLs and the labs. They build the portal, start it with launchd and test the deployment. Republishing the process closes its web sessions. |
| `check`, `status` | `check` checks tools, inputs, isolation and access to Verify. `status` identifies the processes serving the ports. |
| `verify` | Checks both portal languages, the MySQL keyring, table encryption, the identities and Vault's 200/403 responses with their audit events. It reads the catalog with a temporary SQL credential, revokes it and runs real inferences of a few tokens: one in scenario 1, and two per route (classifier and agent) in scenario 2. It also runs the portal tests. |
| `blocks`, `block`, `unblock` | Query or modify the Vault controls from notebook 10. The available resources are `database-read`, `database-write` and `decrypt`. For example, `./demo.sh block decrypt` and `./demo.sh unblock decrypt`. |
| `stop` | Stops the portal and its two tunnels. Keeps the cluster, the requests and Verify. |
| `delete --dry-run`, `remove --dry-run` | Show the profile, the Vault and MySQL pods and PVCs, the local processes and the Verify resources that would be removed. |
| `delete`, `remove` | Stop the portal and its tunnels, delete the series' own Verify resources and run `minikube delete -p vault-agentic-serie`. This deletes the series cluster, its pods and its local volumes, including the MySQL requests and the Vault audit log. The real Validator, the shared RAR type, the OpenAI account, the private inputs needed to reinstall and the reports are kept. |

Choose the route in the chat or diagram. Run `./demo.sh frontier` to refresh private configuration.

## Running notebooks 05–10

Complete 04, select **Python · Vault Agentic** in Cursor or Jupyter and click **Run All** in each notebook, in order. The `%%bash_lab` cells keep variables and functions in a private Bash session. You can follow Alice's and Bob's logins, the portal tests and the Vault results from the cells.

Notebook 05 reuses the active portal. Set `republicar = True` to rebuild and restart it. Notebook 10 starts in `preparar` mode. Change `modo_ciba` to `portal` to request approval for one of Alice's requests, or to `protocolo` to follow the OAuth exchange directly. In both cases, the Validator makes the decision from the Verify email.

## State and diagnostics

The profile is `vault-agentic-serie`. Vault listens on `127.0.0.1:28443`, MySQL on `127.0.0.1:23306` and the portal on `127.0.0.1:28088`. Notebooks 02 and 03 use the local callback `29876`. Notebooks 04, 07 and 08 capture that callback inside the notebook's browser. Notebooks 05, 09 and 10 sign in through the portal on `28088`. Jupyter can be opened on `28888`. The installer uses the private kubeconfig and does not change the reference demo's context.

`last-run.json` and `reports/` record the completed phases in the private directory. `logs/` contains the diagnostics for each run. After an interruption, restore the connection and run `./demo.sh start` again. The installer rechecks the resources and their identifiers. The cells for login, interactive inference, sending the CIBA email and temporarily modifying identities remain explicit exercises in the notebooks.

## Validator consent

The portal and notebook 10 protocol mode send `prompt=consent` on each IBM Verify request. Match the entire email reference, then check the application and the read permission for `database/creds/serie-aprobacion`. Choose **Continue** to approve or **Cancel** to deny. If Verify skips the choice, stop the test and check the server response.

In [Traces](http://localhost:28088/trazas), inspect `POST /oauth2/ciba` and compare `binding_message` with the email. While polling `POST /oauth2/token`, `authorization_pending` means waiting and `access_denied` means rejection. Lumen can request the approval credential only after validating the tokens and checking the draft again. SQL access to inspect the draft uses a separate credential.
