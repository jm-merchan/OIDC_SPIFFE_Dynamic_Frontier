# Lumen · Dynamic Frontier

El selector del chat y el diagrama de inferencia comparten la ruta de la pestaña. Cada mensaje lleva solo el texto y un identificador de ruta. El servidor fija destino, modelo y permisos. El chat recupera la última selección válida o el primer LLM Provider configurado. Una ruta pendiente se puede explorar sin cambiar la selección del chat. Las rutas sin identificadores de federación aparecen deshabilitadas en el menú. Un error de emisión o canje interrumpe el turno.

| Ruta | Operación en Vault, namespace `serie` | Credencial para inferencia |
| --- | --- | --- |
| `openai-oidc` | GET `identity/oidc/token/serie-llm-openai` | JWT → OpenAI token exchange → Bearer |
| `openai-spiffe` | POST `spiffe/role/serie-llm-openai/mintjwt` | JWT-SVID → OpenAI token exchange → Bearer |
| `claude-oidc` | GET `identity/oidc/token/serie-llm-claude` | JWT → Claude JWT bearer → Bearer |
| `claude-spiffe` | POST `spiffe/role/serie-llm-claude/mintjwt` | JWT-SVID con jti → Claude JWT bearer → Bearer |
| `xai-dynamic` | GET `xai/creds/lumen` | API key temporal con lease de cinco minutos |

En las dos rutas de OpenAI, el clasificador y el agente usan [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) por defecto. Lumen envía `reasoning_effort=none` porque en Chat Completions este modelo lo necesita para llamar a funciones, incluidas `Ambito` y `consultar_planes`. Si ya tenías `SERIE_OPENAI_MODEL` en tu entorno, su valor prevalece al configurar el laboratorio con `./demo.sh frontier`.

## Preparación

1. Revisa [los requisitos de la serie](README_ES.md). Esta extensión usa el mismo perfil, estado privado, aplicaciones base, puertos y servicio launchd que Agent Registry. Un arranque actualiza esa instalación. Evita ejecutar ambas copias en paralelo. Conserva la configuración existente y añade los campos de [.env.example](.env.example) en el archivo privado con permisos 0600. Usa un dominio HTTPS dedicado para `FRONTIER_DOMAIN` y una clave de gestión de xAI que permita crear y revocar claves del equipo. Los modelos son configurables y requieren acceso y soporte de herramientas. El clasificador usa el mismo modelo que el agente de su LLM Provider.
2. Ejecuta `./demo.sh start --dry-run`, `./demo.sh check` y `./demo.sh start`. El instalador lee el checksum del plugin de la imagen de Vault, lo registra en root y configura el motor en `serie`. Crea seis clientes de Verify con client credentials y RAR, junto con sus entidades, alias, políticas y registros. Guarda sus credenciales en el archivo privado `frontier.json`. La clave de gestión se entrega a Vault por stdin. El portal no necesita claves de inferencia persistentes.
3. En el recorrido manual, completa los notebooks 01–10 y abre [11 · Identidades](11-identidades-llm.ipynb). El 11 ejecuta `./demo.sh extend` si la base está en marcha. Los notebooks 12–16 inspeccionan la configuración, emiten identidades y permiten probar la inferencia.
4. Mantén en marcha `python3 -B scripts/demo/discovery.py`. Publica exclusivamente el puerto de loopback 28089 con tu dominio HTTPS. Por ejemplo, con un dominio reservado, ejecuta `ngrok http --url=https://TU_DOMINIO 28089`. El proceso solo sirve los documentos de descubrimiento y claves públicas de ambos emisores desde Vault. El túnel de Vault al puerto 28443 debe estar activo. No publiques los puertos de Vault ni del portal. Comprueba los documentos desde fuera del equipo.

```bash
origin=https://TU_DOMINIO
for mount in identity/oidc spiffe; do
  base="$origin/v1/serie/$mount/.well-known"
  curl -fsS "$base/openid-configuration" | jq '{issuer,jwks_uri}'
  curl -fsS "$base/keys" | jq -e '.keys | map(.kid)'
done
```

5. Configura dos emisores por LLM Provider. Usa los valores exactos de issuer, sub y aud que imprime el instalador. OIDC usa el UUID de entidad y SPIFFE usa `spiffe://lumen.demo/ns/serie/agent/serie-llm-<proveedor>`. La audiencia de OpenAI es `https://api.openai.com/v1` y la de Claude es `https://api.anthropic.com`. Los sujetos y emisores del ejemplo en el namespace `verify` son distintos. No sustituyas esos mappings.
   - En [OpenAI](https://developers.openai.com/api/docs/guides/workload-identity-federation), asocia el sujeto exacto a la cuenta de servicio de proyecto y selecciona exclusivamente Chat completions → Request en Restricted. Completa los dos pares `OPENAI_*_IDENTITY_PROVIDER_ID` y `OPENAI_*_SERVICE_ACCOUNT_ID`.
   - En [Claude](https://platform.claude.com/docs/en/manage-claude/workload-identity-federation), crea reglas para el sujeto y audiencia de cada emisor y limita la cuenta al workspace con `workspace:inference`. Rellena los cuatro IDs de cada bloque `CLAUDE_*`. Exige jti en la regla SPIFFE. Si usas claves públicas inline, actualízalas al rotar las claves de Vault. Tras recrear Vault revisa también los sujetos OIDC.
   - La tabla inicial describe el Deep Agent. Para el clasificador repite ambos mapeos con el mismo emisor y audiencia, otra cuenta por LLM Provider y los sujetos del rol con sufijo `-classifier`. En OpenAI selecciona exclusivamente Chat completions → Request en Restricted. En Claude selecciona solo `workspace:inference` y 5 minutos. Completa los seis campos `CLASSIFIER_*` del fichero privado. En xAI los roles `lumen` y `lumen-classifier` limitan la clave a chat y al modelo configurado. No se reutiliza el cliente del agente si falta el del clasificador.
6. Ejecuta `./demo.sh frontier` para incorporar los IDs. Recarga el portal en [localhost](http://localhost:28088). El menú refleja los IDs presentes. `./demo.sh verify` comprueba la instalación y realiza dos inferencias facturables por cada ruta, una como clasificador y otra como agente. La presencia de IDs por sí sola no prueba la confianza externa.

## Demostración

Abre **Inferencia dinámica** y cambia entre **Arquitectura** y **Flujo**. En móvil se muestran los pasos en orden. Prueba «¿Qué tarifas ficticias ofrece Lumen?» con cada ruta. En la traza, localiza el JWT de Verify con RAR para una sola operación, la emisión de Vault y, salvo en xAI, la validación JWKS y el canje. El inspector muestra estado, duración, ruta de emisión y, en xAI, duración del lease. Oculta las credenciales y permite correlacionar la emisión con la auditoría de Vault. Cada fase obtiene su propia credencial. La siguiente pregunta por la misma ruta la reutiliza mientras sea válida, como explica [Reutilización de credenciales](#reutilización-de-credenciales). En xAI la clave tiene caducidad nativa y Vault gestiona la revocación al vencer el lease.

Para la primera consulta admitida de una ruta, compara las dos emisiones en **Inspeccionar evidencia**. En OpenAI y Claude la huella del canje del paso 4 coincide con la inferencia 5. La del paso 9 coincide con la inferencia 10. En xAI compara los pasos 2 y 3 con 5 y 6. El clasificador y el Deep Agent tienen cuentas o claves distintas. Si la consulta está fuera de ámbito solo se emite la primera credencial.

En los pasos de clasificación e inferencia, pulsa **Mensajes del LLM**. Compara el mensaje de sistema, la pregunta, las herramientas ofrecidas y la respuesta del modelo. Si devuelve una llamada a herramienta, su ejecución y el resultado SQL se ven en los pasos posteriores. Esta vista se limita a la sesión local y excluye el razonamiento interno. La redacción automática es parcial. Usa únicamente datos ficticios. Si el exportador está activo, LangSmith recibe la pregunta y la respuesta final del chat. Las instrucciones del sistema y los mensajes internos se quedan en Lumen.

En cada emisión, selecciona el paso de Vault y abre **Cómo decide Vault**. La identidad autónoma usa sus políticas propias y el RAR. El AppRole `serie-inspector/lector` conserva sus permisos previos y suma nueve lecturas por fase mediante `serie-inspector-llm` y `serie-inspector-llm-classifier` para consultar la entidad, el registro y la política de cada LLM Provider. El inspector no recibe permiso para emitir credenciales. Si no puede leer la política, el cálculo aparece como indeterminado. Para probarlo con Alice y una inferencia facturable de xAI, ejecuta `"$py" -B scripts/demo/live_decision.py` con el Python del portal.

La lectura SQL vuelve a usar la delegación de la persona y el techo de su agente. Repite el catálogo, la bandeja y la preparación del formulario. Comprueba el guardado con Alice, el revelado con Bob y la aprobación con el Validador. El cambio de modelo no concede permisos sobre MySQL, Transform ni Transit.

Antes de retirar el entorno, revisa `./demo.sh remove --dry-run`. La retirada afecta también a la instalación base compartida. Mantén Vault accesible para revocar los leases de xAI. El proceso de discovery y el túnel público se cierran por separado. Los mappings externos se conservan.

## Permisos de cada fase

El clasificador y el agente solo necesitan llamar al modelo, así que ambos se limitan a inferencia. Siguen siendo identidades distintas para atribuir el consumo y poder retirar una sin la otra.

| LLM Provider | Clasificador y agente | Dónde se fija |
| --- | --- | --- |
| OpenAI | `api.model.chat_completions.request` | Permisos del mapping en OpenAI |
| Claude | `workspace:inference` | Regla de federación en Claude |
| xAI | Modelo configurado y `api-key:endpoint:chat` | Roles `xai/roles/lumen` y `lumen-classifier` en Vault |

El portal exige `workspace:inference` en las dos fases de Claude y rechaza los tokens con otro scope. Si tus reglas antiguas conceden `workspace:developer`, edita las reglas OIDC y SPIFFE del agente en la consola de Claude y cambia el scope a `workspace:inference`. El cliente no puede pedir menos permisos en el canje. Comprueba el cambio con `scripts/demo/live_rbac.py claude-oidc claude-spiffe`, que falla mientras el agente pueda listar Files.

`./demo.sh frontier` ajusta los roles de xAI al modelo configurado y sustituye los comodines de versiones anteriores. Si encuentra otras ACL se detiene sin cambiarlas.

## Reutilización de credenciales

Emitir una credencial supone llamar a Verify, a Vault y, salvo en xAI, al LLM Provider. El chat conserva la de cada fase en la memoria del proceso y la usa en las preguntas siguientes. Nunca la escribe en disco.

- **Separación.** Se guarda una credencial por ruta y fase. El agente no recibe la del clasificador aunque compartan LLM Provider.
- **Margen.** Se emite otra cuando quedan menos de 120 segundos, para que no caduque a mitad de un turno. Con una vigencia de 300 segundos se reutiliza durante unos tres minutos.
- **Renovación anticipada.** `./demo.sh frontier` invalida las anteriores si cambia la configuración. También se descarta la credencial que el LLM Provider rechaza con 400, 401 o 403. Ese turno falla y el siguiente emite otra.
- **Personas.** La credencial identifica a Lumen, no a quien pregunta, y Alice y Bob pueden compartirla. El acceso a MySQL mantiene una delegación por persona y consulta.

A cambio, dar de baja al agente en Vault impide nuevas emisiones pero no invalida la credencial en memoria, que sirve hasta que se renueva o caduca. Para cortar el uso desde el portal, reinícialo con `./demo.sh stop` y `./demo.sh start`. La auditoría de Vault registra una entrada por emisión y no una por pregunta. Para relacionarlas, cada inferencia reutilizada muestra **Credencial emitida en la traza** con el Trace ID original, que también llega a LangSmith como `issued_trace`.

Para ver la emisión en todas las preguntas, por ejemplo en una demostración, añade `SERIE_LLM_REUSE=0` al fichero privado y ejecuta `./demo.sh frontier`. Los notebooks y `./demo.sh verify` emiten siempre.

## Permisos del LLM Provider

En [Laboratorio → Permisos del LLM Provider](http://localhost:28088/laboratorio?caso=llm-permisos) puedes elegir OpenAI o Claude con OIDC o SPIFFE, o xAI con el plugin de Vault. Cada ejecución hace dos inferencias de pago. El clasificador y el agente obtienen credenciales separadas y cada uno usa la suya para una inferencia y una consulta adicional. La prueba prescinde de la caché del chat y del operador de revocación.

En el [diagrama de la prueba](portal/capturas/permisos-proveedor.png), sigue las flechas de ida y vuelta. Compara los prefijos SHA-256 de las dos últimas llamadas de cada fase y abre la respuesta HTTP del LLM Provider. OpenAI denegó `GET /v1/files?limit=1` con 401 y señaló que faltaba `api.files.read`. Claude denegó la misma consulta con 403. xAI devolvió 403 en `GET /v1/models`. Una inferencia fallida o un 401 sin evidencia de permisos insuficientes dejan el resultado sin confirmar.

Lumen conserva la última ejecución de cada ruta durante la sesión. Los mensajes de error se filtran para ocultar datos sensibles. Las pruebas de permisos y revocaciones quedan fuera de LangSmith.

## Revocaciones entre dos turnos

En **Laboratorio → Revocaciones LLM**, elige una de las cinco rutas y ejecuta [Desregistrar el agente](http://localhost:28088/laboratorio?caso=llm-baja) o [Revocar el token OAuth](http://localhost:28088/laboratorio?caso=llm-oauth). También puedes ejecutar el caso desde el notebook 15. Cada prueba consume dos inferencias reales. En xAI puede haber un reintento tras seis segundos si la clave sigue funcionando después de revocar el JWT.

El agente usa una credencial nueva, independiente de la caché del chat y del clasificador. El operador interviene en `serie`. La prueba repite la emisión con el mismo JWT de Verify y luego llama directamente al LLM Provider con la credencial original. El informe enlaza los pasos de la traza de sesión. El ejercicio queda fuera de LangSmith.

El instalador configura un AppRole de operador por LLM Provider en `auth/serie-llm-lab`. Solo puede retirar y restaurar el registro asignado, revocar JWT del emisor de la serie en Vault y, en xAI, consultar y retirar leases de `xai/creds/lumen/`. El portal elige el JWT y el lease de la prueba. Los identificadores privados se guardan en `llm-operadores.json` dentro del estado local.

La baja es temporal y afecta al agente de esa ruta. Evita usarlo en paralelo desde otro proceso. El portal serializa las emisiones de ese LLM Provider y verifica la restauración de la entidad y el techo originales. Vault genera un nuevo ID de registro. Si el proceso termina durante la baja, ejecuta `./demo.sh frontier` para reconciliar los registros y verifica el agente antes de repetir la prueba.

## Pruebas sin llamadas externas

Con las dependencias de 04 y 05 instaladas, ejecuta desde la raíz del proyecto los siguientes comandos. El test de navegador usa Chrome con respuestas locales simuladas sobre los archivos compilados del escenario 2 en el estado privado.

```bash
py="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie/venv-agente/bin/python"
PYTHONPATH=. "$py" -B -m unittest discover -s scripts/demo
npm --prefix "${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie/portal-web" test
"$py" -B scripts/demo/browser_frontier.py
```

## Rotación de las claves integradas de Claude

Si los eventos de autenticación de Claude muestran `jwks_unavailable`, comprueba el acceso del LLM Provider al dominio de descubrimiento. En este laboratorio, Claude usa claves integradas y OpenAI usa descubrimiento. Cuando Vault rote la clave, ejecuta el comando del emisor afectado. El script valida una identidad recién emitida, selecciona su clave pública por `kid` y muestra el array JSON que acepta Claude. No realiza inferencias.

```bash
py="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie/venv-agente/bin/python"
"$py" -B scripts/demo/claude_public.py oidc
"$py" -B scripts/demo/claude_public.py spiffe
```

En [Emisores de Claude](https://platform.claude.com/keys/workload-identity?tab=issuers), actualiza únicamente el emisor correspondiente, `lumen-serie-oidc` o `lumen-serie-spiffe`. Conserva la clave anterior durante la vigencia de los JWT ya emitidos, salvo en caso de compromiso. Comprueba el canje y la inferencia con `./demo.sh verify` (consume saldo de API).

## LangSmith

El [cuaderno 16](16-identidad-y-langsmith.ipynb) contrasta las identidades y permite repetir las pruebas. Configura una clave de trazado del proyecto privado, su región y la URL exacta del proyecto. Usa un fichero privado (0600) con LANGSMITH_API_KEY, LANGSMITH_ENDPOINT y LANGSMITH_PROJECT. El último argumento puede apuntar al fichero de la demo de referencia. Omítelo si las variables ya están en el entorno.

```bash
python3 -B scripts/demo/setup_tracing.py "$LANGSMITH_PROJECT_URL" "$FICHERO_PRIVADO"
```

El comando guarda el secreto en KV v2 `secrets/data/serie/langsmith`. Un AppRole dedicado obtiene tokens de un uso para leer solo esa ruta. El exportador explícito agrupa por sesión aleatoria y usa el Trace ID como UUID de la raíz. La ejecución raíz incluye `inputs.question` y `outputs.answer`. La respuesta es la que ve el usuario, incluida la tabla que puede devolver una herramienta. Si el turno falla antes de responder, la salida queda vacía. Las ejecuciones hijas conservan los metadatos técnicos. Las capturas HTTP, las credenciales y la identidad de sesión se quedan fuera del envío. Lumen filtra el texto, pero no puede detectar todos los datos personales. Usa datos ficticios.

Para evaluar el turno «¿Qué tarifas ofrece Lumen?», compara la tabla de la respuesta en LangSmith con las tres tarifas y los precios del catálogo. El código HTTP solo te dice si funcionó la llamada.

Verifica que la URL y el nombre correspondan al mismo proyecto. Las claves de trazado no necesitan leer proyectos. La exportación es asíncrona y el botón se activa tras la aceptación del lote. Un error de red no bloquea la inferencia. La exportación no borra trazas remotas al desmontar el lab.

Pruebas reales y facturables con el Python privado del portal. `scripts/demo/live_rbac.py` compara una operación permitida y otra denegada con la misma credencial, para el clasificador y para el agente. `scripts/demo/live_evidence.py` ejecuta dos veces la pregunta de tarifas con Alice. En la primera comprueba la cadena de identidad y el enlace, y en la segunda que se reutiliza la credencial. Necesita que el portal no conserve una anterior de esa ruta. Ambos admiten una lista de rutas como argumentos y usan las cinco por defecto.
