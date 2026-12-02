# Contratos de dominio: Tasks, Processes y Rules

**Estado:** documentación de implementación observada  
**Base:** inspección del código fuente incluido en `NEXUS_CAPACIDADES_CONTEXTUALES.txt`  
**Alcance:** modelos, estados, transiciones, capacidades, resolución contextual y persistencia.

> Este documento describe lo implementado en el código inspeccionado. No convierte comportamientos actuales en requisitos futuros ni declara funcionalidades que no aparecen en las fuentes.

## 1. Principios compartidos

Los tres dominios siguen una estructura semejante:

1. **Modelo inmutable:** dataclass `frozen=True`, con identificador UUID y fecha `created_at` UTC.
2. **Store:** repositorio SQLite basado en `SQLiteDataclassStore`.
3. **Resolver:** filtra los registros visibles según `AssistantContext`.
4. **Capability:** expone operaciones de dominio y aplica validaciones de entrada.
5. **CognitiveAccess:** adapta la capability a las operaciones consumidas por el Cognitive Core.

Los stores utilizan tablas independientes:

| Dominio | Tabla SQLite |
|---|---|
| Tasks | `assistant_tasks` |
| Processes | `assistant_processes` |
| Rules | `assistant_rules` |

Los stores aceptan `db_path`; el comportamiento de persistencia concreto depende de `SQLiteDataclassStore`. La composición principal les entrega el mismo `assistant_db_path`.

## 2. Tasks

### 2.1 Modelo

`Task` contiene:

| Campo | Tipo / valor por defecto |
|---|---|
| `id` | `str`, generado con UUID |
| `title` | `str` |
| `description` | `str \| None` |
| `status` | `TaskStatus.PENDING` |
| `priority` | `str`, default `normal` |
| `user_id` | `str \| None` |
| `organization_id` | `str \| None` |
| `project_id` | `str \| None` |
| `due_at` | `datetime \| None` |
| `created_at` | fecha UTC |

`TaskStatus` contempla `pending`, `in_progress`, `completed` y `cancelled`.

### 2.2 Ciclo de vida

Transiciones permitidas por `tasks.lifecycle`:

| Estado actual | Destinos permitidos |
|---|---|
| `pending` | `in_progress`, `cancelled` |
| `in_progress` | `completed`, `cancelled` |
| `completed` | ninguno |
| `cancelled` | ninguno |

`transition_task` rechaza cualquier transición no permitida mediante `InvalidTaskTransition`. El cambio conserva identidad, título, descripción, prioridad, ámbito, vencimiento y fecha de creación.

### 2.3 Capability y validaciones

`TaskCapability` expone creación, consulta, listado, actualización, transición y eliminación.

- `title`: texto obligatorio, máximo 200 caracteres.
- `description`: texto opcional, máximo 4000 caracteres.
- `priority`: uno de `low`, `normal`, `high`, `urgent`.
- `create_for_context`: deriva usuario y organización desde el contexto y toma el proyecto activo de `context.metadata["active_project_id"]`.
- Si el proyecto activo no pertenece a los proyectos disponibles en el contexto, rechaza la creación.
- `get_for_context` resuelve por ID o por título exacto normalizado, únicamente si el título coincide con un único registro visible.
- `update_for_context` requiere al menos un campo modificable.
- `transition_for_context` opera sobre una tarea visible en el contexto.

### 2.4 Acceso cognitivo y perfil local

`TaskCognitiveAccess` admite `profile_mode`:
- `local_single_user` (default)
- `multi_user`

Sin contexto o sin ámbito (usuario, organización o proyectos), devuelve únicamente tareas sin `user_id`, `organization_id` ni `project_id`.

Con contexto:
- `multi_user`: devuelve el resultado del resolver contextual.
- `local_single_user`: combina tareas contextuales y locales, deduplicando por ID.

El resultado `TaskCognitiveResult` contiene `tasks` como tupla y `metadata`.

### 2.5 Funciones temporales

El módulo `tasks.temporal` ofrece funciones puras:
- `overdue_tasks`: vencimiento anterior a `now` y tarea no completada/cancelada.
- `due_tasks`: vencimiento menor o igual a `now` y tarea no completada/cancelada.
- `upcoming_tasks`: vencimiento posterior a `now` y tarea no completada/cancelada.

Estas funciones filtran una lista recibida; no consultan el store ni programan ejecuciones.

## 3. Processes

### 3.1 Modelo

`Process` contiene:
- `id` UUID
- `name`
- `description` opcional
- `status` default `pending`
- `user_id`, `organization_id`, `project_id` opcionales
- `created_at` UTC

`ProcessStatus`: `pending`, `in_progress`, `completed`, `cancelled`.

### 3.2 Ciclo de vida

Transiciones implementadas en `ProcessCapability.transition_for_context`:

| Estado actual | Destinos permitidos |
|---|---|
| `pending` | `in_progress`, `cancelled` |
| `in_progress` | `completed`, `cancelled` |
| `completed` | ninguno |
| `cancelled` | ninguno |

No se observa un módulo `processes.lifecycle` separado en el código exportado: la tabla de transiciones está dentro de la capability.

### 3.3 Capability y validaciones

`ProcessCapability` expone creación, consulta contextual, listado contextual, actualización, transición y eliminación.

- `name`: texto obligatorio, máximo 200 caracteres.
- `description`: texto opcional, máximo 4000 caracteres.
- `create_for_context` exige que exista al menos usuario, organización o proyecto activo.
- Si existe proyecto activo, debe pertenecer a los proyectos del contexto.
- La referencia de actualización/consulta puede ser ID o nombre exacto normalizado único.
- La actualización exige al menos un campo.
- La transición rechaza destinos no permitidos.

### 3.4 Acceso cognitivo

`ProcessCognitiveAccess` traduce `find_relevant`, `get`, `list`, `create`, `update` y `transition` a `ProcessCapability`. El resultado de búsqueda es `ProcessCognitiveResult`, con tupla de procesos y metadatos.

## 4. Rules

### 4.1 Modelo

`Rule` contiene:
- `id` UUID
- `name`
- `description` opcional
- `status` default `active`
- `user_id`, `organization_id`, `project_id` opcionales
- `created_at` UTC

`RuleStatus`: `active`, `inactive`.

### 4.2 Estado

El estado se cambia mediante `set_status_for_context`. El código inspeccionado no define una máquina de transiciones adicional: reemplaza el estado por el `RuleStatus` solicitado. Por tanto, no documentamos una secuencia de estados más restrictiva que la existente.

### 4.3 Capability y validaciones

`RuleCapability` expone creación, consulta contextual, listado contextual, actualización, cambio de estado y eliminación.

- `name`: texto obligatorio, máximo 200 caracteres.
- `description`: texto opcional, máximo 4000 caracteres.
- `create_for_context` exige usuario, organización o proyecto activo.
- El proyecto activo debe pertenecer al contexto.
- Las referencias se resuelven por ID o nombre exacto normalizado único.
- La actualización requiere al menos un campo.

### 4.4 Acceso cognitivo

`RuleCognitiveAccess` traduce `find_relevant`, `get`, `list`, `create`, `update` y `set_status` a `RuleCapability`. El resultado de búsqueda es `RuleCognitiveResult`.

## 5. Resolución del ámbito

`TaskResolver`, `ProcessResolver` y `RuleResolver` aplican el mismo criterio:

1. Si el registro tiene `project_id`, solo es visible si ese proyecto está dentro de `project_ids_for_context(context)`. No hereda visibilidad por coincidir también el usuario o la organización.
2. Si no tiene proyecto, puede ser visible por coincidencia de `user_id`.
3. Si no coincide usuario, puede ser visible por coincidencia de `organization_id`.
4. Los registros sin ámbito no aparecen en estos resolvers contextuales; el perfil local de Tasks los recupera mediante `local_relevant`.

En la creación REST desde Assistant Layer, Tasks, Processes, Rules y Documents heredan el usuario, organización y proyecto activos cuando el cliente no envía identificadores. Processes, Rules y Documents requieren contexto activo. Tasks conserva el modo local sin ámbito cuando no existe perfil, de acuerdo con `TaskCognitiveAccess`.

La función `project_ids_for_context` respeta la selección explícita:
- Si no existe la clave `active_project_id`, conserva compatibilidad y considera todos los proyectos ya presentes en el contexto.
- Si la clave existe con `None`, no hay proyecto activo.
- Si contiene un ID válido, solo ese proyecto es visible.
- Si el valor no es un ID válido o no pertenece al contexto, devuelve conjunto vacío.

## 6. Diferencias que no deben homogeneizarse

| Aspecto | Tasks | Processes | Rules |
|---|---|---|---|
| Identificador descriptivo | `title` | `name` | `name` |
| Prioridad | Sí | No | No |
| Vencimiento | `due_at` | No | No |
| Estados | 4 | 4 | 2 |
| Transición validada | módulo `lifecycle` | dentro de capability | asignación de estado |
| Contexto requerido para crear | no siempre; existe `create` sin contexto | sí en `create_for_context` | sí en `create_for_context` |
| Perfil local sin ámbito | acceso explícito para Tasks | no se observa equivalente | no se observa equivalente |

## 7. Límites de lo documentado

El código exportado no permite afirmar:
- que Processes sean planes ejecutables o workflows con pasos;
- que Rules sean un motor de reglas automatizado;
- que Tasks incluyan recurrencia o notificaciones automáticas;
- que `due_at` cree por sí mismo una programación temporal;
- que `remove` esté expuesto como operación cognitiva del router.

Estas capacidades no deben darse por existentes sin otra implementación fuente que las demuestre.
