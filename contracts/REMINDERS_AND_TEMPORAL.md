# Contrato de Reminders y programación temporal

**Estado:** documentación de implementación observada  
**Base:** módulos `tasks` y `bootstrap` incluidos en el export fuente.

## 1. Separación de responsabilidades

La programación temporal está dividida en cuatro piezas:

1. **Reminder:** entidad de dominio que expresa un mensaje y una fecha de disparo.
2. **TemporalSchedule:** solicitud temporal independiente de la infraestructura.
3. **TemporalSchedulerAdapter:** traduce `TemporalSchedule` al Scheduler de Runtime.
4. **ReminderScheduler:** compone la conversión, el registro, el disparo y la persistencia.

El dominio `tasks` no depende directamente de `runtime.scheduler`.

## 2. Modelo Reminder

`Reminder` contiene:
- `id` UUID
- `message`
- `trigger_at`
- `status` default `pending`
- `task_id` opcional
- `user_id`, `organization_id`, `project_id` opcionales
- `created_at` UTC

`ReminderStatus`: `pending`, `triggered`, `cancelled`.

Transiciones permitidas:
- `pending` → `triggered`
- `pending` → `cancelled`
- `triggered` y `cancelled` son terminales.

`transition_reminder` rechaza transiciones no permitidas mediante `InvalidReminderTransition`.

## 3. Persistencia

`ReminderStore` usa SQLite directamente y crea la tabla `reminders` con:
`id`, `message`, `trigger_at`, `status`, `task_id`, `user_id`, `organization_id`, `project_id`, `created_at`.

Usa bloqueo `RLock`, `sqlite3.Row`, `PRAGMA foreign_keys = ON` y, para archivos persistentes, `journal_mode = WAL`.

El store expone `add`, `get`, `list`, `update`, `remove`, `clear`, `count` y `close`.

A diferencia de TaskStore, ProcessStore y RuleStore, el código exportado muestra aquí implementación SQLite específica en lugar de `SQLiteDataclassStore`.

## 4. Resolución contextual

`ReminderResolver` incluye un reminder si coincide con:
- el usuario del contexto, o
- la organización del contexto, o
- un proyecto presente en el conjunto de proyectos del contexto.

No se observa en este resolver el mismo tratamiento explícito de proyecto activo de `project_ids_for_context`; por lo tanto, no debe documentarse como si ya aplicara esa función.

## 5. Conversión temporal

`reminder_to_schedule` solo acepta reminders `pending`. Genera `TemporalSchedule` con:
- `execute_at = reminder.trigger_at`
- `target_id = reminder.id`
- `target_type = "reminder"`
- metadata con `reminder_message`.

`TemporalSchedule` es inmutable y contiene ID UUID, fecha de ejecución, objetivo, tipo, `created_at` y metadata.

## 6. Adaptador de Runtime

`TemporalSchedulerAdapter` traduce:
- `schedule`: llama a `Scheduler.register_at` con nombre `"{target_type}:{target_id}"`, fecha y callback.
- `cancel`: llama a `Scheduler.cancel_one_shot`.
- `scheduled`: consulta `Scheduler.one_shots()`.

## 7. ReminderScheduler

### Programar
- convierte el reminder a `TemporalSchedule`;
- registra un callback;
- cuando se dispara, `ReminderTriggerHandler` produce el estado `triggered`;
- persiste el reminder actualizado;
- opcionalmente llama a un callback asíncrono externo.

### Cancelar
- busca el reminder;
- si no existe devuelve `False`;
- transiciona a `cancelled`;
- intenta cancelar el schedule temporal;
- persiste el estado cancelado;
- devuelve el resultado de cancelación del Scheduler.

### Reprogramar
- solo actúa sobre reminders existentes en estado `pending`;
- cancela el schedule previo;
- reemplaza `trigger_at`;
- persiste el reminder actualizado;
- registra nuevamente el reminder.

### Reconciliar
- recorre reminders persistidos;
- considera solo estado `pending`;
- evita registrar de nuevo los que ya aparecen en `scheduled()`;
- reconstruye las ejecuciones temporales faltantes;
- devuelve la cantidad programada.

## 8. Límites y observaciones

- El código exportado demuestra recordatorios de una sola ejecución, no recurrencia.
- `Task.due_at` y `Reminder` son modelos separados; el código mostrado no establece que crear una tarea con vencimiento cree automáticamente un reminder.
- `ReminderTriggerHandler` construye el resultado de disparo; la persistencia corresponde a `ReminderScheduler`.
- El scheduler temporal en memoria y la persistencia SQLite son responsabilidades distintas; `reconcile` reconstruye las ejecuciones pendientes al reiniciar cuando se invoca.
- No se afirma que todo reminder se reconcilie automáticamente al arranque: eso depende de la llamada de integración en el lifecycle de Bootstrap.
