# NEXUS V1 — Consolidación operativa R2

**Fecha:** 29/11/2026\
**Base:** NEXUS V1 R1 aplicada y validada por el usuario en Windows.\
**Objetivo:** cerrar recuperación de datos, puente de voz local, distribución portable reproducible y verificación real de proveedores locales.

## 1. Base R1 preservada

El usuario informó en Windows:

- `1171 passed, 1 skipped` en 19,40 segundos.
- Build de Console TypeScript/Vite correcto.
- Identidad del runtime y shell Electron verificadas.
- Runtime reiniciado y API autenticada de solo lectura verificadas.
- 102 recordatorios visibles de 102 almacenados.
- No se modificaron datos durante las consultas de API.

R2 no reabre el alcance de contexto, creación contextual ni scope de recordatorios de R1.

## 2. Respaldo y recuperación

Se incorpora `tools/nexus_data_manager.py` y sus wrappers PowerShell. El respaldo contempla las cinco bases persistentes de V1 y el espacio documental físico:

| Base | Ruta predeterminada |
|---|---|
| Assistant | `%USERPROFILE%\.nexus\assistant.db` |
| Executions | `%USERPROFILE%\.nexus\executions.db` |
| Security | `%USERPROFILE%\.nexus\security.db` |
| Semantic Memory | `%USERPROFILE%\.nexus\semantic_memory.db` |
| Reminders | `%USERPROFILE%\.nexus\reminders.db` |
| Documentos | `%USERPROFILE%\Documents\NEXUS` |

Garantías implementadas:

- SQLite Backup API, que incorpora transacciones confirmadas aunque permanezcan en WAL.
- `PRAGMA integrity_check` en cada base respaldada y restaurada.
- SHA-256 y tamaño para cada base y archivo documental.
- Verificación integral del ZIP antes de restaurar.
- Vista previa sin modificar datos activos.
- Restauración aplicada solo con runtime detenido.
- Respaldo preventivo automático antes de reemplazar bases.
- Rollback de bases ya reemplazadas si falla una operación posterior.
- Los documentos se restauran sin sobrescribir archivos existentes; ante conflictos de contenido, se cancela antes de modificar las bases.

No se respaldan tokens de API ni modelos de Ollama/Vosk. El token se regenera; los modelos se administran por sus respectivos servicios.

## 3. Voz local

Se confirmó que la UI ya invocaba `nexus-assistant:voice-start` y `nexus-assistant:voice-stop`, pero Electron no registraba esos handlers. R2:

- Registra ambos handlers IPC y valida que la llamada provenga de la ventana NEXUS.
- Inicia `electron/voice_listener.py` con `uv` y dependencias fijadas (`vosk==0.3.45`, `sounddevice==0.5.6`).
- Reenvía eventos JSON de estado, transcripción parcial/final, error y detención a la UI.
- Envía `STOP` por stdin y espera el cierre del proceso antes de continuar.
- Detiene la captura de voz antes del apagado del runtime y de las bases SQLite.
- Incorpora un chequeo de dependencias, modelo Vosk y disponibilidad de micrófono sin grabar audio.

El modelo español se descarga en `%LOCALAPPDATA%\NEXUS\models` si no está presente. La comprobación de voz no inicia una captura de micrófono.

## 4. Ollama

Se incorpora `tools/nexus_ollama_check.py`. Verifica:

- Disponibilidad del servidor local `/api/tags`.
- Presencia de los modelos configurados en `NEXUS_OLLAMA_INTENT_MODEL` y `NEXUS_OLLAMA_CONVERSATION_MODEL`.
- Inferencia real del proveedor de intención con una capacidad de prueba, sin ejecutar la acción.
- Generación real de una respuesta conversacional mediante `ConversationProvider`.

Los valores predeterminados se mantienen alineados con Bootstrap: `llama3:latest` para ambos proveedores y `http://127.0.0.1:11434`.

## 5. Distribución portable

`electron/build-portable.ps1` ahora:

- Construye en una carpeta temporal y valida los artefactos antes de tocar la distribución anterior.
- Cierra únicamente procesos de la copia portable anterior, primero de forma gradual.
- Renombra la distribución anterior como respaldo temporal y activa la nueva mediante un cambio de carpeta en el mismo volumen.
- Restaura la distribución anterior si falla la activación de la nueva.
- Genera `NEXUS_BUILD_MANIFEST.json` con build, tamaños y SHA-256 de componentes críticos.
- Incluye el administrador de datos y `NEXUS-DATOS.ps1` dentro del portable.

Se incorpora `--smoke-test` en Electron para iniciar el paquete real, validar el runtime y cerrarlo de forma ordenada sin abrir la ventana interactiva.

La distribución sigue siendo portable de validación, no un instalador NSIS/MSI autocontenido. El primer inicio puede requerir Internet para Python/dependencias; Ollama y sus modelos se instalan por separado.

## 6. Validación realizada en entorno de reconstrucción

Entorno disponible: Linux, Python 3.13.5, sin Windows ni servicio Ollama local.

- Pruebas específicas de respaldo/restauración, shell y chequeo de Ollama: **37 passed**.
- Suite portable del workspace: **1174 passed**. Se excluyeron `tests/test_core_regression.py` (integraciones Windows: aplicaciones, audio, pantalla y APIs nativas) y `tests/test_nexus7_checkpoint.py` (requiere un HEAD Git real, no incluido en el export).
- `node --check electron/main.js`: correcto.
- `node --check electron/preload.js`: correcto.
- `compileall` de los scripts Python y pruebas nuevas: correcto.

No se pudo ejecutar aquí el build portable Windows/PowerShell, la inferencia contra el Ollama del usuario, la carga real de Vosk en Windows ni el smoke test de Electron empaquetado. El smoke test de R2 inicia el runtime y puede ejecutar su inicialización idempotente; por eso la validación crea y verifica un respaldo preventivo antes de arrancar el paquete. Para eso se entrega `tools/VALIDAR_CIERRE_V1_R2.ps1`, que reúne esas comprobaciones en una sola ejecución.

## 7. Límite de migraciones SQLite

El código actual inicializa tablas mediante `CREATE TABLE IF NOT EXISTS`; no contiene `ALTER TABLE`, `PRAGMA user_version` ni un registro de migraciones versionadas. R2 no inventa una migración ni modifica esquemas existentes. El respaldo y la recuperación quedan implementados. Antes de una futura modificación de esquema deberá incorporarse una migración versionada y probarse sobre una copia del respaldo.

## 8. Criterio de aceptación R2

R2 queda aceptada cuando `tools/VALIDAR_CIERRE_V1_R2.ps1` termina con `CIERRE V1 R2 — VALIDACIÓN COMPLETADA` en el equipo Windows, con Ollama disponible y el paquete portable arrancando/cerrando mediante smoke test. Si no hay micrófono, la validación lo informa como limitación de hardware; el modo de texto permanece disponible.
