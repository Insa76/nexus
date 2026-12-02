# NEXUS V1 — Respaldo y recuperación de datos

## Alcance

El administrador de datos respalda y verifica las cinco bases SQLite persistentes de V1 y el espacio de documentos locales:

| Identificador | Archivo predeterminado | Contenido |
|---|---|---|
| assistant | `%USERPROFILE%\.nexus\assistant.db` | Contexto, Tasks, Processes, Rules, Documents, conversaciones y memoria episódica |
| executions | `%USERPROFILE%\.nexus\executions.db` | Ejecuciones y checkpoints |
| security | `%USERPROFILE%\.nexus\security.db` | Roles y asignaciones |
| semantic_memory | `%USERPROFILE%\.nexus\semantic_memory.db` | Conocimiento semántico |
| reminders | `%USERPROFILE%\.nexus\reminders.db` | Recordatorios |
| workspace | `%USERPROFILE%\Documents\NEXUS` | Archivos creados por NEXUS |

Se respetan las variables `NEXUS_ASSISTANT_DB_PATH`, `NEXUS_EXECUTIONS_DB_PATH`, `NEXUS_SECURITY_DB_PATH`, `NEXUS_SEMANTIC_MEMORY_DB_PATH`, `NEXUS_REMINDERS_DB_PATH` y `NEXUS_WORKSPACE_DIR`.

## Operaciones

Desde la raíz del repositorio:

```powershell
# Crear un ZIP consistente. NEXUS debe estar cerrado.
.\tools\NEXUS_DATOS.ps1 backup

# Verificar hashes e integridad de un ZIP existente.
.\tools\NEXUS_DATOS.ps1 verify "C:\ruta\NEXUS_backup_....zip"

# Extraer una vista previa sin tocar los datos activos.
.\tools\NEXUS_DATOS.ps1 restore-preview "C:\ruta\NEXUS_backup_....zip"

# Aplicar restauración, con confirmación explícita.
.\tools\NEXUS_DATOS.ps1 restore-apply "C:\ruta\NEXUS_backup_....zip"
```

## Garantías

- El respaldo usa la API de backup de SQLite; incluye transacciones confirmadas que todavía estén en WAL.
- Cada base se verifica con `PRAGMA integrity_check`; el manifiesto registra tamaño y SHA-256.
- Los archivos del espacio documental se respaldan con SHA-256.
- La restauración siempre valida el ZIP antes de extraer o reemplazar datos.
- La vista previa no modifica las bases ni el espacio documental activos.
- La restauración aplicada exige que el runtime no esté escuchando en `127.0.0.1:8765`.
- Antes de aplicar una restauración se crea un respaldo preventivo del estado actual.
- Los documentos existentes nunca se sobrescriben. Si el mismo nombre relativo tiene contenido distinto, la restauración se cancela antes de tocar las bases. Los documentos que no existen se incorporan; los archivos adicionales del usuario se conservan.
- Si falla el reemplazo de una base, se intenta recuperar el estado anterior desde el respaldo preventivo.
- No se respaldan el token API de Electron ni los modelos de Ollama/Vosk. El token se regenera en la instalación; los modelos pertenecen a sus gestores locales.

## Límites

- La operación de respaldo es offline y requiere cerrar NEXUS para obtener una fotografía coherente de las cinco bases y del espacio documental.
- La restauración de documentos es una combinación sin sobrescritura, no una eliminación de archivos posteriores al respaldo.
- Las bases actuales usan inicialización de esquema mediante `CREATE TABLE IF NOT EXISTS`; no existe un sistema de migraciones versionadas en este código base. Este paquete no inventa migraciones ni modifica `PRAGMA user_version`. Una migración de esquema futura deberá definirse por versión y probarse sobre copias.
- El respaldo no incluye configuraciones de terceros ni los modelos descargados por Ollama.
