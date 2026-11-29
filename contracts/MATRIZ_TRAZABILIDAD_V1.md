# NEXUS V1 — Matriz de trazabilidad arquitectura / código / pruebas

**Base:** export de código fuente `NEXUS_CAPACIDADES_CONTEXTUALES.txt` (28-11-2026), archivos de pruebas compartidos por el usuario y estado Git informado el 28-11-2026.
**Advertencia:** los nombres de tests permiten identificar cobertura prevista o relacionada, pero no demuestran por sí solos qué assertions contienen. Los resultados de ejecución consignados fueron informados por el usuario; no se ejecutaron durante esta actualización documental.

| Área / contrato | Implementación principal observada | Integración | Tests identificados en el estado Git | Estado de evidencia |
|---|---|---|---|---|
| Contexto persistente | `packages/context/src/context/store.py`, `models.py`, `resolver.py` | Bootstrap restaura selección y entrega `AssistantContext` al Engine | `tests/test_assistant_context.py`, `tests/test_engine_assistant_context.py`, `tests/test_server_context_activation_api.py` | Código inspeccionado; tests relacionados por nombre |
| Scope de proyecto | `packages/context/src/context/project_scope.py`; resolvers de Tasks/Processes/Rules/Reminders | `project_ids_for_context()` limita recursos asociados al proyecto activo; los recursos con `project_id` no heredan visibilidad por coincidencia de usuario u organización | `tests/test_active_project_scope.py`, `tests/test_server_project_scope_api.py`, `packages/tasks/tests/test_reminder_resolver.py` | Código de resolver inspeccionado; 4 pruebas específicas de ReminderResolver aprobadas según resultado informado por el usuario |
| Tasks | `packages/tasks/src/tasks/{models,lifecycle,store,resolver,capability,cognitive}.py` | Cognitive Router → TaskCognitiveAccess → TaskCapability → TaskStore | `packages/engine/tests/test_task_cognitive_capability.py` | Código inspeccionado; test relacionado por nombre |
| Processes | `packages/processes/src/processes/{models,store,resolver,capability,cognitive}.py` | Cognitive Router → ProcessCognitiveAccess → ProcessCapability → ProcessStore | `packages/engine/tests/test_engine_process_cognitive_capability_cycle.py` | Código inspeccionado; test relacionado por nombre |
| Rules | `packages/rules/src/rules/{models,store,resolver,capability,cognitive}.py` | Cognitive Router → RuleCognitiveAccess → RuleCapability → RuleStore | `packages/engine/tests/test_engine_rule_cognitive_capability_cycle.py` | Código inspeccionado; test relacionado por nombre |
| Router cognitivo | `packages/engine/src/engine/cognitive_capabilities.py` | Bootstrap registra Documents/Processes/Rules/Tasks y AuthorizationService | `packages/bootstrap/tests/test_cognitive_capability_router.py` | Código inspeccionado; test relacionado por nombre |
| Confirmación de mutaciones | `packages/engine/src/engine/engine.py` | Assistant Layer/API presenta propuesta y confirma con token | `packages/engine/tests/test_cognitive_mutation_confirmation.py`, `packages/engine/tests/test_confirmation_restart_boundary.py`, `tests/test_server_confirmation_api.py` | Código inspeccionado; pruebas identificadas en Git |
| Identidad de ejecución | `packages/bootstrap/src/bootstrap/bootstrap.py`; módulo `security` | Actor `local-console`, AuthorizationService, permisos `EXECUTE` | `packages/engine/tests/test_engine_execution_actor.py`, `tests/test_restart_security_boundaries.py` | Código de composición inspeccionado |
| Persistencia Assistant Layer | `apps/console/src/AssistantLayer.tsx`, `server.py` | Contexto, API y Engine | `tests/test_assistant_layer_sqlite_persistence.py` | Solo nombres y estado Git; implementación de estos archivos no incluida en el export de capacidades |
| Reminders | `packages/tasks/src/tasks/{reminders,reminder_store,reminder_resolver,temporal_factory,temporal_schedule}.py` | `ReminderResolver` aplica `project_ids_for_context()`; `ReminderScheduler` + `TemporalSchedulerAdapter` + Runtime Scheduler gestionan la programación temporal | `packages/tasks/tests/test_reminder_resolver.py`; `packages/bootstrap/tests/test_episode_memory_bootstrap.py` no prueba reminders por su nombre | Scope de proyecto del resolver: 4 pruebas aprobadas según resultado informado. Integración cognitiva/API/UI y recuperación del scheduler: no demostradas por esta evidencia |
| Lifecycle temporal | `packages/bootstrap/src/bootstrap/{assistant_services,assistant_services_lifecycle,reminder_scheduler,temporal_scheduler}.py` | `AssistantServicesLifecycle.start()` llama `reconcile()` | No se aportó evidencia de una prueba específica de reconciliación/recuperación del scheduler | Código de lifecycle inspeccionado; cobertura de recuperación temporal pendiente |
| Bootstrap general | `packages/bootstrap/src/bootstrap/bootstrap.py` | Compone Runtime, Security, providers, stores, capabilities y Engine | `packages/bootstrap/tests/test_episode_memory_bootstrap.py`, `packages/bootstrap/tests/test_cognitive_capability_router.py` | Código inspeccionado; cobertura integral no demostrada |
| Planificación / ejecución | `packages/planner`, `packages/runtime`, `packages/engine` | Engine coordina Planner y Runtime | No incluido en el export detallado de esta consolidación | Requiere auditoría específica si se pretende certificar el ciclo completo |

## 1. Lectura correcta de la matriz

- **Código inspeccionado:** se leyó el contenido del export fuente correspondiente y, para `ReminderResolver`, se revisó la corrección compartida.
- **Test relacionado por nombre:** el nombre del archivo sugiere relación con el área, pero no se inspeccionó su contenido en esta etapa.
- **Cobertura específica informada:** el usuario compartió el contenido y resultado de `packages/tasks/tests/test_reminder_resolver.py`; informó `4 passed in 0.58s`. Los casos cubren proyecto activo, ausencia de proyecto activo, contexto legacy e identificador de proyecto activo inválido.
- **Resultado global informado:** el usuario informó `1123 passed, 1 skipped in 57.27s`, ejecutado con `uv run pytest -q --ignore=backups --ignore=dist --ignore=build`. No es una ejecución realizada durante esta actualización documental.
- **Límite:** aprobar las pruebas del resolver no demuestra la integración cognitiva/API/UI completa de Reminders ni la recuperación del scheduler tras reinicio.

## 2. Pruebas y evidencias que faltan para una matriz cerrada

1. Completar la inspección de los tests asociados y vincular casos concretos a requisitos, sin inferir cobertura por el nombre del archivo.
2. Añadir o identificar pruebas específicas de reconciliación y recuperación del scheduler temporal.
3. Mantener la integración cognitiva/API/UI de Reminders como brecha separada; el cierre del scope de `ReminderResolver` no la resuelve.
4. Conservar la salida/fecha/commit exactos de futuras ejecuciones completas de la suite.
5. Ejecutar build de Console y las verificaciones de integración ya documentadas cuando corresponda.
6. Mantener separada la evidencia de tests, build, pruebas manuales y empaquetado.

## 3. Regla de trazabilidad

Cada requisito de V1 debe tener:

`ID → comportamiento esperado → módulo responsable → punto de entrada → persistencia → test → evidencia de ejecución → estado`

Para Reminders, mantener separados al menos estos dos requisitos: (a) aislamiento por proyecto activo en `ReminderResolver` — corregido y con 4 pruebas aprobadas según resultado informado; (b) gestión cognitiva/API/UI y recuperación temporal — pendientes de evidencia suficiente.

Un archivo existente no equivale a una capacidad completa; un test existente no equivale a una prueba aprobada; un resultado global de pytest no demuestra por sí solo todos los criterios de producto.
