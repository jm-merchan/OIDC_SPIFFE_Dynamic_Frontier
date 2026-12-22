# Regresión de Lumen · 16 de diciembre de 2026

El escenario 2 quedó activo en [Lumen](http://localhost:28088). Se probaron las operaciones de los cuadernos contra el despliegue existente. No se repitió el aprovisionamiento completo ni se sustituyó el portal por el del escenario 1. Para el escenario 1 se ejecutó el agente original de OpenAI en un proceso separado con sesiones PKCE reales de Alice y Bob. Ambos recuperaron el catálogo.

## Resultado por recorrido

| Cuadernos | Comprobación | Resultado |
| --- | --- | --- |
| 01–02 | KMIP, dos tablas cifradas, lectura y revocación SQL, login PKCE, OBO y RAR | Correcto. El JWT de lectura no obtuvo escritura. |
| 03–05 | Formulario, validación de DNI e IBAN, confirmación, guardado idempotente, Transit, Transform y bandeja | Correcto. Se conservó una fila sintética de prueba con referencia `fbdcb23b-a6df-4747-89ac-3d5adbdc92ec`. |
| 03–05 | Revelado, secreto administrativo ficticio y cambio de techo | Alice recibió 403 al revelar. Bob recuperó los 12 campos y recibió 403 al guardar. Ambas decisiones de revelado coincidieron con la auditoría. El marcador administrativo devolvió 403 para ambos. El mismo JWT de Alice obtuvo 200 → 403 → 200 en Transit al reducir y restaurar el techo. |
| 06 | Identidad autónoma, parámetros RAR, revocación selectiva, deshabilitación y eliminación | 5 de 5. Identidad desechable recreada y operativa. |
| 07 | Desactivación, baja de registro, escalada, identidades cruzadas, techo y revocación SQL | 6 de 6. Se repitieron los controles autónomo y cruzado tras la restauración. |
| 08 | RAR permitido, prohibido, obligatorio, combinado, Transform y revelado | 6 de 6. Revelado contrastado con Alice y Bob. |
| 09 | Dos personas × cuatro agentes × tres operaciones | 24 de 24 respuestas esperadas. |
| 10 | Bloqueo temporal de revelado | Bob obtuvo 200 → 403 → 200. Política original restaurada y comprobada. |
| 10 | CIBA | Aprobación real antes de la corrección. Denegación real desde el portal después de la corrección. |
| 11–15 | OpenAI y Claude por OIDC y SPIFFE, xAI con lease | Las cinco inferencias reales funcionaron. 30 de 30 comprobaciones de chat entre filtro local, consulta ajena, consulta mixta, catálogo, bandeja y preparación. |

## CIBA por correo

El Validador indicó que al abrir ambos enlaces Verify completó la autorización sin presentar una elección. La configuración leída de la aplicación fue `consentAction=always_prompt` y `consentType=dpcm`. No se ha establecido la causa. No se modificó el tenant.

| Referencia de Verify | Traza | Respuesta de Vault |
| --- | --- | --- |
| Lumen serie aab299e3 6e7045 | `8d4bb721c62346859a0e38811a7768d8` | HTTP 200, lease de 90 segundos |
| Lumen serie aab299e3 68856f | `da2edbdee2554b4bba93e824ac62c9eb` | HTTP 200, lease de 90 segundos |

Los identificadores corresponden a sesiones aisladas de prueba. En ambas pruebas se esperaba denegación y la aserción falló al recibir aprobación. Se simularon por separado las respuestas OAuth `access_denied` y `expired_token`. En ambos casos Lumen terminó sin pedir credenciales a Vault. La simulación cubre el tratamiento de la respuesta en la aplicación. Estas observaciones corresponden al estado previo a la corrección.

### Corrección y pruebas posteriores

El portal y el protocolo directo del cuaderno 10 solicitan `prompt=consent` en cada reto. Se pide una vigencia máxima de cinco minutos. Para retos de más de un minuto se espera al menos 45 segundos antes de la primera consulta, respetando siempre el intervalo de Verify. No se modificaron las políticas del tenant.

- En la prueba directa `648b70` apareció la pantalla de consentimiento y Cancelar devolvió HTTP 400 `access_denied`.
- En el portal `fdc735`, `3e3295` y `66f62a` terminaron en caducidad sin credencial de aprobación. Las trazas de los dos últimos registraron `expired_token` a los 11 segundos. La causa no está confirmada.
- La traza `f678fd346b7d4ab6a23a65f926f1e085` de `Lumen serie aab299e3 b5e3c5` confirmó el mismo mensaje de vinculación y `prompt=consent`. El primer sondeo a los 45,6 segundos recibió HTTP 400 `access_denied`. Estado final `denied`, TTL 0 y ninguna petición a `database/creds/serie-aprobacion`. La espera se aplicó en el cliente de prueba y después se incorporó al portal.
- Falta repetir con éxito la aprobación real tras el cambio. La prueba automática de aprobación seguida de rechazo usa respuestas simuladas.

## Identidades por fase, permisos y reutilización

Comprobado el mismo día, después de separar el clasificador del agente. `./demo.sh verify` realizó diez inferencias correctas, una por ruta y fase.

`live_rbac.py` pidió una inferencia y una segunda operación con la misma credencial. Todas las inferencias devolvieron 200.

| Rutas | Segunda operación | Clasificador | Agente |
| --- | --- | --- | --- |
| OpenAI, OIDC y SPIFFE | `GET /v1/files?limit=1` | 401 por scope | 401 por scope |
| Claude, OIDC y SPIFFE | `GET /v1/files?limit=1` | 403 | 403 |
| xAI | `GET /v1/models` | 403 | 403 |

`live_evidence.py` hizo dos veces la misma pregunta en cada ruta. La segunda usó las credenciales de la primera, con la misma huella y otro identificador de petición del LLM Provider. Es una sola medición por ruta e incluye la variación de los modelos.

| Ruta | Con emisión | Reutilizando |
| --- | --- | --- |
| `openai-oidc` | 5,0 s | 2,2 s |
| `openai-spiffe` | 5,2 s | 1,8 s |
| `claude-oidc` | 3,0 s | 1,8 s |
| `claude-spiffe` | 3,0 s | 1,8 s |
| `xai-dynamic` | 11,3 s | 9,4 s |

La renovación cerca de la caducidad, el descarte tras un rechazo del LLM Provider y la desactivación con `SERIE_LLM_REUSE=0` se probaron con respuestas simuladas.

## Repetición selectiva

El comando de ayuda enumera las pruebas disponibles. Cada modo abre sesiones propias. El modo `labs` cambia y restaura identidades de prueba, `form` guarda una fila, `chat` consume saldo y `ciba` envía un correo real por ejecución. El argumento de CIBA expresa el resultado esperado, nunca elige la decisión en Verify.

```bash
py="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie/venv-agente/bin/python"
"$py" -B scripts/demo/live_regression.py --help
```
