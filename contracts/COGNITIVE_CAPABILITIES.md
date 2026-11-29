# Contrato de Cognitive Capabilities

**Estado:** documentación de implementación observada  
**Base:** `packages/engine/src/engine/cognitive_capabilities.py`, adaptadores cognitivos y composición Bootstrap.

## 1. Responsabilidad

`CognitiveCapabilityRouter` es el punto de entrada del Cognitive Core hacia capacidades de dominio. Separa:
- la identificación de una operación disponible;
- su autorización;
- su invocación a través de un acceso cognitivo.

No ejecuta `Action` del Runtime ni sustituye al `ActionManager`.

## 2. Tipos del contrato

- `CognitiveCapabilityContext`: contexto y parámetros de una operación.
- `CognitiveCapabilityInvocation`: `capability`, `operation`, `parameters`; representa una operación seleccionada pero todavía no ejecutada.
- `CognitiveCapabilityDescriptor`: capability, operación y nombre de acción.
- `CognitiveCapabilityOperation`: representación pública de operación disponible.

El router recibe accesos opcionales para Documents, Processes, Rules y Tasks, además de `AuthorizationService` y `Actor`.

## 3. Catálogo expuesto

| Capability | Operaciones registradas |
|---|---|
| Documents | `find_relevant`, `write_file` |
| Processes | `find_relevant`, `get`, `list`, `create`, `update`, `transition` |
| Rules | `find_relevant`, `get`, `list`, `create`, `update`, `set_status` |
| Tasks | `create`, `find_relevant`, `get`, `list`, `update`, `transition` |

El catálogo depende de los accesos efectivamente inyectados. `available_capabilities`, `available_operations` y `find_operation` exponen ese catálogo.

## 4. Selección

`select(action, parameters)` busca un descriptor cuya acción coincida exactamente y devuelve una `CognitiveCapabilityInvocation`. La selección no ejecuta la operación.

Si no encuentra coincidencia, devuelve `None`.

## 5. Autorización

`authorize_invocation` construye el permiso:
- recurso: `"{capability}.{operation}"`
- acción: `PermissionAction.EXECUTE`

Si no hay servicio de autorización configurado, retorna sin comprobar permisos. Si hay servicio pero no hay actor, rechaza la operación. Si el actor no tiene permiso, lanza `PermissionError`.

La composición de producción/local observada inyecta `AuthorizationService` y el actor `local-console`. En ese camino, las operaciones cognitivas se incorporan a la lista de acciones autorizables y al rol local persistido.

## 6. Invocación

`invoke` vuelve a aplicar autorización y delega al acceso cognitivo correspondiente. La invocación:
- no ejecuta acciones del Runtime;
- requiere que la capability correspondiente esté disponible;
- valida parámetros requeridos y estados;
- utiliza `assistant_context` cuando está disponible para resolver el ámbito.

Algunos ejemplos observados:
- `tasks.create` requiere `title` no vacío; admite descripción, prioridad y `due_relative="tomorrow"`.
- `tasks.update` acepta `task_id` o `task_reference`.
- `tasks.transition` valida `target_status` contra `TaskStatus`.
- Processes y Rules requieren contexto explícito para consultas contextuales.
- Las operaciones de transición/cambio de estado rechazan referencias que no existan dentro del contexto activo.

## 7. Resumen de resultados

`summarize_operation_result` valida tipos de retorno y produce metadatos como:
- `operation`
- `result_count`
- `has_results`
- `status`
- ID de la entidad para operaciones de escritura.

Los tipos de retorno se validan por dominio; un tipo inesperado produce `TypeError`.

## 8. Flujo de mutación con confirmación en Assistant Layer

El flujo de propuesta/confirmación de mutaciones documentado en el código del Engine/API es una frontera adicional; no debe confundirse con `select` e `invoke` del router.

Flujo observado:
1. preflight valida parámetros y referencias contra el contexto activo;
2. se crea una propuesta con token de un solo uso y expiración de 300 segundos;
3. se captura el ámbito activo (usuario, organización y proyecto activo);
4. la propuesta devuelve `confirmation_required`; no escribe en el store;
5. al confirmar, se valida que `approved` sea booleano, que el token exista, no haya expirado y no se haya consumido;
6. si se rechaza, la operación queda cancelada sin modificar datos;
7. si se aprueba, se comprueba que el ámbito no haya cambiado;
8. se vuelve a seleccionar y autorizar la invocación antes de ejecutar;
9. se informa persistencia verificada únicamente después de completar la operación.

Estados de respuesta observados incluyen `invalid_approval`, `invalid_token`, `not_found`, `expired`, `cancelled`, `scope_changed`, `unavailable`, `unauthorized` y `failed`.

El token es de un solo uso y la lista de propuestas pendientes tiene un máximo de 100. No debe describirse la propuesta como una escritura ni la confirmación como autorización permanente.

## 9. Diferencia entre Cognitive Router y Assistant Layer

| Cognitive Router | Assistant Layer de mutaciones |
|---|---|
| Selecciona operación cognitiva por acción | Prepara propuesta de cambio |
| Autoriza e invoca | Solicita confirmación explícita |
| Delega a CognitiveAccess | Revalida token y ámbito |
| No es el Runtime ActionManager | Persiste tras confirmación aprobada |

La documentación de API debe mantener esta distinción para evitar que una lectura cognitiva o una invocación directa se confundan con una propuesta pendiente de confirmación.
