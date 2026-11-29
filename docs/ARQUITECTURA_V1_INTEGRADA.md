# NEXUS V1 — Arquitectura integrada

**Estado del documento:** consolidación basada en inspección del código fuente exportado el 28-11-2026.  
**Alcance:** arquitectura modular Python de `packages/`, su composición en Bootstrap y el flujo cognitivo conectado con Assistant Layer.  
**No incluye:** auditoría completa de todas las aplicaciones legacy (`backend/`, `dashboard/`, `desktop/`, `electron/`) ni validación de ejecución local.

## 1. Propósito y criterio

Este documento describe cómo se conectan las capacidades implementadas. Distingue:

- **Implementado en código:** comportamiento visible en los módulos inspeccionados.
- **Integración observada:** conexión realizada por Bootstrap o Engine.
- **Pendiente de validación:** comportamiento que requiere inspección de pruebas, ejecución o revisión de módulos no incluidos en el export.

No se considera implementado un objetivo conceptual por el solo hecho de aparecer en un contrato.

## 2. Vista de alto nivel

```text
                 ┌────────────────────────────┐
                 │     Apps / API local       │
                 │ Assistant Layer / Console  │
                 └──────────────┬─────────────┘
                                │ solicitudes, contexto,
                                │ confirmaciones
                 ┌──────────────▼─────────────┐
                 │           Engine           │
                 │ ciclo cognitivo + estado   │
                 └──────┬───────────────┬─────┘
                        │               │
              ┌─────────▼──────┐  ┌─────▼────────────────┐
              │ Cognitive      │  │ Planner / Runtime    │
              │ Capability     │  │ Objective / Plan /   │
              │ Router         │  │ Execution / Verify   │
              └─────────┬──────┘  └──────────────────────┘
                        │
       ┌────────────────┼─────────────────┐
       │                │                 │
 ┌─────▼─────┐   ┌──────▼─────┐    ┌──────▼────┐
 │ Documents │   │ Processes  │    │ Rules     │
 └───────────┘   └────────────┘    └───────────┘
                        │
                  ┌─────▼─────┐
                  │ Tasks     │
                  └───────────┘

 ┌──────────────────────────────────────────────────────────┐
 │ Bootstrap: composición, stores, Actor, autorización,      │
 │ providers, capabilities, Engine y servicios auxiliares    │
 └──────────────────────────────────────────────────────────┘

 ┌──────────────────────────────────────────────────────────┐
 │ ContextStore / AssistantContext / project scope           │
 │ Reminders SQLite → ReminderScheduler → Temporal Adapter   │
 │ → Runtime Scheduler                                       │
 └──────────────────────────────────────────────────────────┘
```

El diagrama representa límites funcionales, no una secuencia exacta de cada petición. Bootstrap es la raíz de composición; Engine coordina el ciclo cognitivo; el router selecciona y despacha operaciones de dominio; las capabilities encapsulan reglas de acceso a sus stores.

## 3. Bootstrap: raíz de composición

`packages/bootstrap/src/bootstrap/bootstrap.py` construye el sistema:

1. Crea un `Actor.system("local-console")`, independiente del perfil cognitivo.
2. Abre las bases SQLite de assistant, executions y security mediante rutas configurables.
3. Construye Kernel, Runtime, ProviderManager, ActionRegistry, ActionManager y Executor.
4. Registra permisos para las Actions de Runtime y las operaciones cognitivas.
5. Crea `AuthorizationService` a partir de asignaciones persistidas.
6. Restaura el contexto activo persistido y reconcilia referencias obsoletas.
7. Construye stores, resolvers, capabilities y CognitiveCapabilityRouter.
8. Construye Engine y expone repositorios/servicios que consume la capa local.
9. `build_assistant_runtime` compone además los servicios temporales y su lifecycle.

La identidad de seguridad no se deriva del usuario, organización o proyecto seleccionados. El contexto describe el ámbito de trabajo; el Actor representa la identidad autorizada.

### Persistencia observada

| Subsistema | Persistencia / ruta |
|---|---|
| Context, Tasks, Processes, Rules y Episode/Conversation Memory | `NEXUS_ASSISTANT_DB_PATH`, por defecto `~/.nexus/assistant.db` |
| Execution Store | `NEXUS_EXECUTIONS_DB_PATH`, por defecto `~/.nexus/executions.db` |
| Security Store | `NEXUS_SECURITY_DB_PATH`, por defecto `~/.nexus/security.db` |
| Semantic Memory | `NEXUS_SEMANTIC_MEMORY_DB_PATH`, por defecto `~/.nexus/semantic_memory.db` |
| Reminders | `NEXUS_REMINDERS_DB_PATH`, por defecto `~/.nexus/reminders.db` |

Las rutas son defaults observados en el código inspeccionado; no constituyen una política completa de backup, migración o recuperación.

## 4. Contexto y alcance de proyecto

`ContextStore` persiste perfiles de usuario, organización, proyectos y selección activa. `AssistantContext` reúne el usuario, la organización, los proyectos disponibles y metadatos.

La selección de proyecto tiene semántica explícita:

- Si `active_project_id` no existe en metadata, se conserva compatibilidad con contextos anteriores y se consideran todos los proyectos del contexto.
- Si existe y vale `None`, no hay proyecto activo.
- Si contiene un ID válido, solo ese proyecto queda dentro del conjunto visible.
- Un ID inválido produce un conjunto vacío.

`TaskResolver`, `ProcessResolver`, `RuleResolver` y `ReminderResolver` aplican `project_ids_for_context`. Si un recurso tiene `project_id`, solo se ve cuando ese proyecto pertenece al conjunto visible; no hereda visibilidad por coincidir también el usuario o la organización. Los recursos sin proyecto pueden resolverse por usuario u organización.

La corrección de `ReminderResolver` quedó incorporada y fue validada con cuatro pruebas específicas informadas por el usuario (4 passed).

**Límite importante:** el contexto no es un mecanismo de autorización. La autorización se ejecuta por separado a través de `AuthorizationService`, Actor y permisos.

## 5. Capacidades de dominio

### Tasks

- Store SQLite.
- Capability para crear, consultar, listar, actualizar, transicionar y eliminar.
- Estados `pending`, `in_progress`, `completed`, `cancelled`.
- Transiciones terminales para `completed` y `cancelled`.
- Validación de título, descripción y prioridad.
- `due_at` permite filtrar tareas vencidas, en fecha y futuras mediante funciones puras.

### Processes

- Store SQLite.
- Capability para crear, consultar, listar, actualizar y transicionar.
- Estados `pending`, `in_progress`, `completed`, `cancelled`.
- Transiciones implementadas en la capability.
- Validación de nombre, descripción y pertenencia del proyecto al contexto.

### Rules

- Store SQLite.
- Capability para crear, consultar, listar, actualizar y cambiar estado.
- Estados `active` e `inactive`.
- El cambio de estado se realiza mediante `set_status`; no se observa una máquina de transiciones equivalente a Tasks/Processes.

### Documents

- Capability y Cognitive Access separados.
- El router expone `find_relevant` y `write_file`.
- La composición concreta se delega a `build_document_services`.

## 6. Cognitive Capability Router

El router mantiene descripciones de operaciones disponibles y separa selección de ejecución.

Responsabilidades observadas:

1. Publicar descriptores por capability y operación.
2. Seleccionar una operación a partir de su acción identificadora.
3. Autorizar la invocación con permiso `EXECUTE` sobre `capability.operation`.
4. Despachar hacia el Cognitive Access correspondiente.
5. Resumir resultados de dominio para el Engine.

El router no reemplaza las capabilities ni los stores. Es una frontera de acceso del Engine hacia Documents, Processes, Rules y Tasks.

En Bootstrap, las operaciones cognitivas se incluyen en la política del Actor local. El perfil cognitivo activo no concede permisos por sí mismo.

## 7. Mutaciones cognitivas y confirmación

Las mutaciones de Tasks, Processes y Rules siguen un flujo de dos fases:

### Propuesta

- Se validan parámetros y referencias contra el contexto activo.
- Se comprueba autorización.
- Se genera un token aleatorio de confirmación.
- Se guarda la propuesta pendiente en memoria del Engine.
- La propuesta registra acción, parámetros, snapshot de scope y vencimiento de 300 segundos.
- No se escribe el recurso de dominio en esta fase.

### Confirmación

- Se consume el token; no puede reutilizarse.
- Se valida el vencimiento y la aprobación booleana explícita.
- Si el scope cambió, se cancela por seguridad.
- Se vuelve a seleccionar y autorizar la operación.
- Se invoca la capability y se devuelve el recurso persistido.
- El resultado informa `verified_persisted: true` cuando la operación termina correctamente.

Estados de salida observados incluyen `invalid_approval`, `invalid_token`, `not_found`, `expired`, `cancelled`, `scope_changed`, `unavailable`, `unauthorized`, `failed` y `completed`.

**Límite de ciclo de vida:** las propuestas pendientes viven en memoria del Engine. No son una cola persistida; un reinicio del proceso invalida los tokens pendientes. Esto es distinto de la persistencia de los recursos ya confirmados.

## 8. Reminders y ejecución temporal

El subsistema temporal se compone de:

1. `Reminder` y `ReminderStatus` en el dominio Tasks.
2. `ReminderStore` con persistencia SQLite propia.
3. `reminder_to_schedule`, que convierte un reminder pendiente en `TemporalSchedule`.
4. `TemporalSchedulerAdapter`, que traduce el contrato de dominio a `Runtime.Scheduler`.
5. `ReminderScheduler`, que registra, cancela, reprograma, dispara y persiste el estado resultante.
6. `AssistantServicesLifecycle`, que llama a `reconcile()` antes de iniciar el scheduler persistente.

Al iniciar el lifecycle, los reminders pendientes que no estén ya registrados se vuelven a programar. Por tanto, la restauración temporal sí está conectada al ciclo de vida de `AssistantServicesLifecycle`.

### Diferencia entre vencimiento de tareas y reminders

`Task.due_at` y las funciones `overdue_tasks`, `due_tasks` y `upcoming_tasks` proporcionan datos/filtrado temporal. No se observa en el código exportado una conversión automática de cada `Task.due_at` en un `Reminder`. Son capacidades relacionadas, pero no equivalentes.

### Estado del scope y límite de integración cognitiva

La incidencia de aislamiento de `ReminderResolver.resolve()` quedó corregida: ahora utiliza `project_ids_for_context(context)` y aplica la misma regla de proyecto activo que Tasks, Processes y Rules. La corrección fue validada con cuatro pruebas específicas informadas por el usuario.

Esta corrección cierra únicamente la brecha de visibilidad por proyecto. No demuestra que exista gestión cognitiva completa de reminders. En la composición inspeccionada, `build_assistant_services()` conecta ReminderStore y Scheduler, pero no se demostró que ReminderResolver esté conectado a un flujo cognitivo equivalente al router de Tasks/Processes/Rules ni que exista una experiencia API/UI completa para su gestión.

## 9. Engine y ciclo cognitivo

El Engine coordina las capas y declara un ciclo que comprende request, memory, context, capabilities, intent, decision, objective, plan, execution context, runtime, verification, episodic memory, semantic learning y response.

El Engine no ejecuta Actions directamente: coordina Runtime y los servicios conectados. Para las mutaciones cognitivas utiliza el router y el mecanismo de confirmación descrito arriba.

`set_assistant_context()` actualiza el contexto del Engine y su ContextBuilder sin reconstruir el Engine ni modificar la identidad de seguridad. La capa superior debe serializar el cambio con las ejecuciones.

## 10. Límites y decisiones pendientes

| ID | Hallazgo | Estado | Consecuencia |
|---|---|---|---|
| ARC-01 | ReminderResolver no aplicaba `project_ids_for_context` | **Resuelta** — corrección aplicada y 4 pruebas específicas aprobadas según resultado informado por el usuario | Se unificó el aislamiento por proyecto; no implica integración cognitiva/API/UI de reminders |
| ARC-02 | Propuestas de mutación pendientes en memoria | Comportamiento confirmado | Se pierden al reiniciar; requieren nueva propuesta |
| ARC-03 | `Task.due_at` no crea Reminder automáticamente | No se observa esa integración | No prometer notificaciones automáticas por vencimiento de tarea |
| ARC-04 | Resolver de reminders no aparece conectado al router cognitivo inspeccionado | Integración no demostrada | No afirmar CRUD cognitivo completo de reminders |
| ARC-05 | Contexto y autorización son mecanismos separados | Diseño explícito | Mantener la separación; no usar contexto como permiso |
| ARC-06 | Cierre/backup/migración de todas las bases no auditados aquí | Fuera del export | Requiere revisión de operación y distribución |

## 11. Criterio de cierre arquitectónico V1

La arquitectura integrada puede considerarse documentada cuando:

- Los límites entre contexto, identidad de seguridad, capabilities y Runtime están descritos.
- Los flujos de propuesta/confirmación y persistencia están documentados.
- Las brechas ARC-01 a ARC-06 tienen decisión, responsable y evidencia de cierre o aceptación explícita.
- La matriz de trazabilidad vincula cada módulo con archivos y pruebas.
- La documentación no presenta como probado lo que solo está implementado o descrito.

**Este documento no declara por sí solo el cierre funcional o comercial de Nexus V1.**
