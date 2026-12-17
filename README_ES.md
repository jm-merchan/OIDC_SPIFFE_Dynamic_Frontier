# Lumen · Vault Agent Registry · Dynamic Frontier

*[English version](README.md)*

La serie reúne dieciséis notebooks y un portal bilingüe para explorar las decisiones de Vault. Alice prepara solicitudes, Bob consulta sus datos protegidos y un Validador independiente aprueba por CIBA. El instalador usa las mismas celdas que el recorrido manual. El entorno de esta entrega es macOS con Podman, un perfil Minikube exclusivo y credenciales dinámicas para OpenAI, Claude y xAI.

## Dos escenarios acumulativos

Elige una de las dos órdenes. Ambas usan el mismo perfil y puerto. Al cambiar de escenario se vuelve a publicar el portal y se cierran las sesiones web. Los datos se conservan.

| Escenario | Arranque | Requisitos de inferencia |
| --- | --- | --- |
| 1 · Agent Registry · 01–10 | `./demo.sh start --scenario 1` | `OPENAI_API_KEY` o la clave del 04 |
| 2 · Dynamic Frontier · 11–16 | `./demo.sh start --scenario 2` | [Identidades de Vault y plugin xAI](FRONTIER.md) |

El escenario 2 es el predeterminado. Si la base está en marcha, reutiliza sus túneles, MySQL, Vault, Verify y las identidades de la serie. En una instalación nueva prepara la base sin pedir una clave estática de OpenAI. Para añadir la extensión exclusivamente a una base activa usa `./demo.sh extend`.

### Recorrido del escenario 2

- [11 identidades llm](11-identidades-llm.ipynb)
- [12 oidc openai claude](12-oidc-openai-claude.ipynb)
- [13 spiffe openai claude](13-spiffe-openai-claude.ipynb)
- [14 xai dinamico](14-xai-dinamico.ipynb)
- [15 portal dynamic frontier](15-portal-dynamic-frontier.ipynb)
- [16 · Identidad y LangSmith](16-identidad-y-langsmith.ipynb)

Vista previa y comprobación de requisitos

```bash
./demo.sh start --scenario 2 --dry-run
./demo.sh check --scenario 2
```


`./demo.sh` y `./demo.sh up` también arrancan el entorno. Abre el [portal](http://localhost:28088/) y entra con Alice o Bob. El [laboratorio](http://localhost:28088/laboratorio) reúne las pruebas y permite abrir sus trazas. Para la [aprobación CIBA](http://localhost:28088/laboratorio?caso=ciba), Alice necesita una solicitud propia guardada y el Validador confirma en Verify la referencia que ve en el portal.

## Requisitos

Todo lo que la serie necesita está en esta sección. El repositorio no depende de ningún otro proyecto ni de rutas de tu equipo: los notebooks y el lanzador solo leen esta carpeta y el directorio privado `~/.local/state/vault-agentic-serie` (o `$XDG_STATE_HOME/vault-agentic-serie`). `./demo.sh check` comprueba las herramientas, las entradas privadas y el acceso a Verify antes de desplegar nada.

**Equipo.** macOS, porque el portal se mantiene con launchd. Minikube arranca con el driver Podman, 4 GB de memoria y 2 CPU. Deben estar libres los puertos locales 28443 (Vault), 23306 (MySQL), 28088 (portal) y 29876 (callback de `oauth2c`), además del 28888 si abres Jupyter Lab. Hace falta salida a internet hacia el tenant de Verify, OpenAI, Claude y xAI, `container-registry.oracle.com` y los repositorios de los que se descargan charts, imágenes y paquetes. Vault se instala con el chart oficial de HashiCorp y la imagen `josemerchan/vault-xai:2.2.0-ent` de Docker Hub, que es Vault Enterprise 2.2.0 con el plugin xAI; MySQL usa la imagen `mysql/enterprise-server` 8.3.0 del registro de Oracle.

**Herramientas en el `PATH`.**

| Herramienta | Para qué se usa | Versión |
| --- | --- | --- |
| Podman, con su servicio en ejecución | Driver de Minikube y login en el registro de Oracle | |
| Minikube y kubectl | Clúster del perfil `vault-agentic-serie` | |
| Helm | Instalación de Vault | 4.x; el lanzador rechaza otra |
| Vault CLI | Configuración y consultas en todos los notebooks | |
| uv | Crea los entornos de Python 3.12 del directorio privado | |
| Node y npm | Compilación del portal (Astro 7) | Node 22.23.4 o posterior |
| jq, OpenSSL y curl | Llamadas a las API, certificados y lectura de JSON | |
| oauth2c | Logins de Alice y Bob en el 02 y el 03 | Referencia 1.21.1 (`brew install cloudentity/tap/oauth2c`) |
| python3 | Lanzador `./demo.sh` | 3.9 o posterior |

El lanzador comprueba también `bash`, `lsof`, `rsync`, `perl`, `launchctl` y `uuidgen`, que macOS ya incluye.

**Lo que no hay que instalar.** El cliente `mysql` se ejecuta dentro del pod de MySQL. Jupyter, el kernel Bash y el kernel **Python · Vault Agentic** se crean con `uv` en `venv` y `venv-agente`, dentro del directorio privado: lo hacen `./demo.sh start` o las celdas del 01, el 04 y el 05. Esas mismas celdas instalan los paquetes de Python con versión fijada (`deepagents`, `langchain-openai`, `langchain-anthropic`, `pymysql`, `playwright` con su Chromium, `fastapi`, `uvicorn` y `PyJWT`) y `npm ci` instala los del portal a partir de `package-lock.json`.

**Cuentas, licencias y entradas privadas.** Todas se indican en el `.env` privado, cuya plantilla es `.env.example`, o como archivos en el directorio privado.

| Qué necesitas | Cómo se indica | Notas |
| --- | --- | --- |
| Licencia de Vault Enterprise con KMIP y Transform | `vault.hclic` o `VAULT_LICENSE` | |
| Cuenta de Oracle con acceso a la imagen `mysql/enterprise-server` | `oracle.json` (`podman login --authfile`) o `ORACLE_REG_EMAIL` y `ORACLE_REG_PASSWORD` | |
| Tenant de IBM Verify y un cliente administrativo | `VERIFY_TENANT`, `VERIFY_ADMIN_CLIENT_ID` y `VERIFY_ADMIN_CLIENT_SECRET` | El cliente gestiona aplicaciones OIDC, clientes STS, usuarios y grupos estándar, contraseñas y asignaciones, y consulta tipos RAR. Si el tenant no tiene `vault:path_access`, necesita además permiso para crearlo. |
| Validador CIBA: una cuenta de Verify existente y activa, distinta de Alice y Bob | `CIBA_VALIDADOR_SCIM`, `CIBA_VALIDADOR_CORREO` y `CIBA_VALIDADOR_REALM` | Solo interviene en el 10, pero `check` y `start` la exigen. Recibe un correo real de aprobación. |
| LLM | `FRONTIER_DOMAIN`, `XAI_MANAGEMENT_API_KEY`, WIF | [Dynamic Frontier](FRONTIER.md) |

En el recorrido manual completa 01–10 y continúa con el 11. Republicar desde el 05 restaura el portal del escenario 1.

## Primera instalación

Empieza por cubrir los [requisitos](#requisitos). El notebook 01 detalla el acceso a la imagen MySQL Enterprise y la licencia Vault Enterprise con KMIP y Transform.

El lanzador lee `.env` en la carpeta del proyecto cuando existe. El archivo local de este laboratorio carga los valores privados desde fuera de Google Drive. Git ignora `.env` y permite versionar `.env.example`. Si falta el archivo del proyecto, el lanzador lee directamente el del directorio privado. Ambos archivos admiten permisos `0600` o `0400`. Si ya tienes configurado el laboratorio, puedes pasar a `./demo.sh check`.

```bash
umask 077
serie_dir="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie"
mkdir -p "$serie_dir"
test -e "$serie_dir/.env" || install -m 600 .env.example "$serie_dir/.env"
```

- **IBM Verify.** Completa las tres variables `VERIFY_*` para el tenant y su cliente administrativo. Los notebooks crean clientes propios, dos cuentas de laboratorio y sus grupos. El Validador CIBA se identifica por el ID SCIM, el correo y el realm de una cuenta federada existente. Un nombre de recurso que ya pertenezca a otra instalación detiene el aprovisionamiento.
- **Vault y Oracle.** Puedes preparar `vault.hclic` y `oracle.json` como en el [notebook 01](01-vault-y-mysql.ipynb) o indicar `VAULT_LICENSE`, `ORACLE_REG_EMAIL` y `ORACLE_REG_PASSWORD` en la configuración privada.
- [Configuración de las cinco rutas y de los emisores públicos](FRONTIER.md).

| Acción | Qué comprueba o cambia |
| --- | --- |
| `start`, `up` | Aprovisionan Vault, MySQL con KMIP, Verify, los agentes, las ACL y los laboratorios. Compilan el portal, lo arrancan con launchd y prueban el despliegue. Al republicar el proceso se cierran sus sesiones web. |
| `check`, `status` | `check` comprueba herramientas, entradas, aislamiento y acceso a Verify. `status` identifica los procesos que sirven los puertos. |
| `verify` | Comprueba los dos idiomas del portal, el keyring de MySQL, el cifrado de las tablas, las identidades y el 200/403 de Vault con sus eventos de auditoría. Lee el catálogo con una credencial SQL temporal, la revoca y hace inferencias reales de pocos tokens: una en el escenario 1 y dos por ruta (clasificador y agente) en el escenario 2. También ejecuta las pruebas del portal. |
| `blocks`, `block`, `unblock` | Consultan o modifican los controles de Vault del notebook 10. Los recursos disponibles son `database-read`, `database-write` y `decrypt`. Por ejemplo, `./demo.sh block decrypt` y `./demo.sh unblock decrypt`. |
| `stop` | Detiene el portal y sus dos túneles. Conserva el clúster, las solicitudes y Verify. |
| `delete --dry-run`, `remove --dry-run` | Muestran el perfil, los pods y los PVC de Vault y MySQL, los procesos locales y los recursos de Verify que se retirarían. |
| `delete`, `remove` | Detienen el portal y sus túneles, eliminan los recursos propios de Verify y ejecutan `minikube delete -p vault-agentic-serie`. Se eliminan el clúster de la serie, sus pods y sus volúmenes locales, incluidas las solicitudes de MySQL y la auditoría de Vault. Se conservan el Validador real, el tipo RAR compartido, la cuenta OpenAI, las entradas privadas para reinstalar y los informes. |

En el escenario 2 elige una ruta habilitada en el chat. Las demás se pueden explorar en el diagrama. `./demo.sh frontier` actualiza la configuración privada.

## Ejecutar los notebooks 05–10

Completa el 04, selecciona **Python · Vault Agentic** en Cursor o Jupyter y pulsa **Ejecutar todo** en cada notebook, en orden. Las celdas `%%bash_lab` conservan las variables y funciones en una sesión Bash privada. Los logins de Alice y Bob, las pruebas del portal y los resultados de Vault se siguen desde las celdas.

El 05 reutiliza el portal activo. Elige `republicar = True` para recompilarlo y reiniciarlo. El 10 arranca en modo `preparar`. Cambia `modo_ciba` a `portal` para pedir aprobación sobre una solicitud de Alice, o a `protocolo` para seguir el intercambio OAuth directamente. En ambos casos, el Validador toma la decisión desde el correo de Verify.

## Estado y diagnóstico

El perfil es `vault-agentic-serie`. Vault escucha en `127.0.0.1:28443`, MySQL en `127.0.0.1:23306` y el portal en `127.0.0.1:28088`. El 02 y el 03 usan el callback local `29876`. El 04, el 07 y el 08 recogen ese callback dentro del navegador del notebook. El 05, el 09 y el 10 inician sesión a través del portal en `28088`. Jupyter puede abrirse en `28888`. El instalador usa el kubeconfig privado y no cambia el contexto de la demo de referencia.

`last-run.json` y `reports/` registran las fases terminadas en el directorio privado. `logs/` contiene el diagnóstico por ejecución. Tras una interrupción recupera la conexión y repite `./demo.sh start`. El instalador vuelve a comprobar los recursos y sus identificadores. Las celdas de login, inferencia interactiva, envío de correo CIBA y modificación temporal de identidades siguen siendo ejercicios explícitos en los notebooks.

## Consentimiento del Validador

El portal y el modo protocolo del notebook 10 envían `prompt=consent` en cada solicitud a IBM Verify. En el correo comprueba la referencia completa. En Verify revisa la aplicación y la lectura de `database/creds/serie-aprobacion`. **Continuar** aprueba y **Cancelar** deniega. Si no aparece la elección, detén la prueba y revisa la respuesta del servidor.

En [Trazas](http://localhost:28088/trazas), abre la evidencia de `POST /oauth2/ciba` y compara `binding_message` con el correo. En el sondeo de `POST /oauth2/token`, `authorization_pending` indica espera y `access_denied` indica rechazo. Solo tras validar los tokens y volver a comprobar el borrador puede Lumen pedir la credencial de aprobación. Una lectura SQL para revisar el borrador es independiente de esa credencial.
