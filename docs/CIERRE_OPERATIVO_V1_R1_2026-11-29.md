# NEXUS V1 — Consolidación operativa R1

**Fecha:** 29/11/2026\
**Base de trabajo:** export `NEXUS10_01.part` más la corrección `NEXUS10_PROCESSES_LIST_FIX_R1` aplicada como base de integración.\
**Alcance:** cierre de configuración inicial, asociación contextual de recursos y gestión segura de recordatorios.

## Diagnóstico confirmado de la instalación

La consulta autenticada al runtime local informó:

- `context_users`: 0; `context_organizations`: 0; `context_projects`: 0.
- Contexto activo: ninguno.
- Tareas visibles: 3.
- Processes: 0; Rules: 0; Documents: 0.
- Recordatorios: 100.
- Ejecuciones: 100.
- Memoria episódica: 333 totales, 200 devueltos por el endpoint.
- Memoria semántica: 10.

La tabla `assistant_processes` también fue consultada directamente y contenía cero filas. Por tanto, la respuesta vacía de `processes.list` era correcta para los datos almacenados: no había procesos que listar. No se modificaron filtros ni se generaron registros ficticios.

El identificador `nexus6-v1-20261113-secure-r3` está definido como constante en `server.py` y coincide con `electron/main.js` y las pruebas de identidad existentes. No se tomó como evidencia de que el runtime estuviera ejecutando otra carpeta o versión.

## Cambios consolidados

### 1. Configuración inicial de contexto

- Assistant Layer detecta la instalación sin perfiles y presenta un formulario de primer inicio.
- Permite crear un perfil local y activarlo en una única operación guiada.
- Si ya hay perfiles pero ninguno está activo, ofrece acceso directo a la selección de usuario u organización.
- No crea usuarios, organizaciones ni proyectos ficticios.

### 2. Asociación contextual de recursos REST

- Tasks, Processes, Rules y Documents heredan el usuario, organización y proyecto activos cuando se crean desde la API.
- Processes, Rules y Documents requieren un contexto operativo.
- Se rechazan IDs de usuario u organización ajenos al contexto y proyectos fuera del proyecto activo.
- Se preserva el modo local de Tasks sin perfil, que explica las tres tareas visibles en la instalación diagnosticada.
- La creación queda serializada con el mismo lock utilizado para cambiar el contexto.

### 3. Gestión de recordatorios

- La API lista solo recordatorios visibles en el contexto, además de los recordatorios locales sin ámbito propios de la instalación de escritorio.
- La respuesta conserva el campo `reminders` por compatibilidad y agrega `items`, `count` y `total`.
- La creación asocia automáticamente el recordatorio al contexto activo.
- La cancelación verifica visibilidad antes de modificar el scheduler o el store.
- Assistant Layer incorpora el módulo Recordatorios, alta y cancelación de pendientes.
- `ReminderResolver.local_relevant()` permite conservar los recordatorios locales existentes sin cambiar el contrato contextual de `resolve()`.

### 4. Procesos

No se cambió el resolver de Processes ni se crearon datos. La base diagnosticada contenía cero procesos; por eso la lista vacía no era una falla del código.

## Archivos modificados

- `server.py`
- `apps/console/src/AssistantLayer.tsx`
- `apps/console/src/assistant-layer.css`
- `packages/tasks/src/tasks/reminder_resolver.py`
- `packages/tasks/tests/test_reminder_resolver.py`
- `packages/tasks/tests/test_server_project_scope_api.py`
- `tests/test_server_reminder_scope_api.py`
- `tests/test_server_runtime_features.py`
- `contracts/REMINDERS_AND_TEMPORAL.md`
- `contracts/TASKS_PROCESSES_RULES.md`
- `contracts/CONTEXT_AND_SCOPE.md`
- `docs/REGISTRO_BRECHAS_CIERRE_V1.md`
- `tools/VALIDAR_CIERRE_V1_R1.ps1`

## Validación ejecutada en reconstrucción aislada

- Pruebas específicas de scope, creación contextual, API de recordatorios e identidad de runtime: **23 passed**.
- Suite portable en Linux/Python 3.13.5: **1162 passed**. La ejecución completa sin excluir pruebas de plataforma registró 13 fallos ambientales (12 de integración Windows y 1 prueba que requiere metadatos Git reales); no se atribuyen a los cambios de esta entrega.
- Los 13 fallos restantes pertenecen a pruebas que requieren Windows y sus dependencias de sistema (`ctypes.windll`, `pycaw`, `mss`, apertura de aplicaciones) o a una prueba que requiere metadatos Git reales. No se atribuyen a los cambios de esta entrega.
- No se ejecutó `npm run build`: el ZIP fuente no incluye `node_modules` y el entorno no dispone de los paquetes de frontend instalados. El paquete incluye `tools/VALIDAR_CIERRE_V1_R1.ps1` para ejecutar una única validación integral en Windows.
- No se ejecutó una validación con Ollama real ni un build Electron/Portable en Windows.

Estos resultados no equivalen a una validación final en el equipo Windows del usuario. La validación final debe comprobar el build de consola, el runtime, el perfil inicial, la persistencia de recursos, la gestión de recordatorios y la inferencia local en el mismo entorno de distribución.

## Decisiones preservadas

- No se cambió `RUNTIME_BUILD_ID`: coincide con el shell Electron y con los tests de identidad.
- No se convirtió `Task.due_at` automáticamente en Reminder; son conceptos distintos.
- No se alteró `main`, no se hicieron commits ni push y no se modificaron datos persistentes del usuario.
- No se tocaron las reglas de autorización ni se habilitó acceso entre organizaciones.
