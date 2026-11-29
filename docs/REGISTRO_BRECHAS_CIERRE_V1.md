# NEXUS V1 — Registro de brechas y decisiones de cierre

**Fecha de consolidación:** 28-11-2026  
**Origen:** inspección del export de código de capacidades/contexto y listado Git informado por el usuario.

## Estados utilizados

- **Confirmada:** la diferencia se observa directamente en el código inspeccionado.
- **No demostrada:** el export o la evidencia disponible no permiten afirmar que exista la integración.
- **Pendiente de decisión:** requiere definir comportamiento esperado antes de modificar código.
- **Fuera de alcance de esta revisión:** no se inspeccionó el subsistema necesario.

## Registro

| ID | Prioridad sugerida | Hallazgo | Evidencia disponible | Decisión / trabajo requerido |
|---|---|---|---|---|
| NEX-V1-001 | Alta | `ReminderResolver` no respetaba la selección explícita de proyecto activo | **Resuelta:** usa `project_ids_for_context(context)`; 4 pruebas específicas aprobadas según resultado informado por el usuario | Sin trabajo pendiente para esta brecha. Mantener regresión de aislamiento por proyecto |
| NEX-V1-002 | Media | Propuestas de mutación pendientes no sobreviven a reinicios | Token y payload se guardan en `_pending_cognitive_operations` del Engine | Mantener comportamiento si la seguridad exige invalidar propuestas ante reinicio; documentarlo como contrato y probarlo |
| NEX-V1-003 | Media | `Task.due_at` no crea un Reminder por sí mismo | Las funciones temporales de Task filtran fechas; la conversión a `TemporalSchedule` recibe Reminder | Decidir si V1 solo consulta vencimientos o si requiere notificaciones automáticas. No unir ambos conceptos sin decisión |
| NEX-V1-004 | Media | No se demostró un flujo cognitivo/API/UI completo para ReminderResolver | La composición temporal conecta store y scheduler; el router cognitivo expone Documents/Processes/Rules/Tasks | Inspeccionar API/UI y definir si gestión de reminders pertenece al alcance V1 |
| NEX-V1-005 | Media | Cobertura específica de ReminderResolver y recuperación temporal | **Parcialmente resuelta:** existe `packages/tasks/tests/test_reminder_resolver.py` con 4 pruebas aprobadas según resultado informado por el usuario; no se aportó evidencia de pruebas específicas de recuperación del scheduler/lifecycle | Mantener las 4 pruebas del resolver y completar/identificar cobertura de reconciliación y recuperación temporal |
| NEX-V1-006 | Media | Cierre operativo de bases SQLite, backup y migración no auditado | La revisión cubrió rutas y composición, no operación completa | Definir backup, recuperación, migración de esquema, cierre de conexiones y actualización |
| NEX-V1-007 | Baja | La arquitectura modular y las rutas legacy conviven en el repositorio | README/roadmap previamente inspeccionados distinguen `server.py + apps/console + electron` de rutas legacy | Mantener la distinción y evitar declarar que las rutas legacy están consolidadas en V1 |

## Decisiones recomendadas

### Decisión A — Uniformidad del scope

**Decisión implementada:** Tasks, Processes, Rules y Reminders aplican la política común de proyecto activo mediante `project_ids_for_context(context)`.

La corrección de `ReminderResolver` quedó incorporada y cuenta con cuatro pruebas específicas aprobadas según el resultado informado por el usuario. La brecha NEX-V1-001 se considera resuelta; esto no cierra la integración cognitiva/API/UI de reminders, registrada por separado en NEX-V1-004.

### Decisión B — Confirmaciones tras reinicio

Recomendación: conservar la invalidación de propuestas pendientes al reiniciar. Es más seguro pedir una nueva propuesta que recuperar una aprobación temporal cuyo contexto y estado de ejecución podrían haber cambiado.

El contrato debe decir expresamente que la persistencia aplica a los recursos confirmados, no a las autorizaciones temporales pendientes.

### Decisión C — Vencimiento de tareas y notificaciones

Recomendación: no convertir automáticamente `due_at` en Reminder hasta definir reglas de negocio: momento de aviso, zona horaria, reprogramación, cancelación al completar tarea y comportamiento ante reinicio.

### Decisión D — Cierre V1

No declarar V1 cerrado hasta resolver o aceptar formalmente los puntos de prioridad alta/media que formen parte del alcance acordado. Lo que quede fuera de V1 debe registrarse como exclusión, no quedar ambiguo.

## Fuera de esta revisión

No se inspeccionaron de forma integral:
- contenido interno de todos los tests listados en Git;
- API completa de `server.py`;
- componentes completos de Console;
- planner/runtime/security en toda su extensión;
- instalador, actualizador, desinstalador y recuperación de una distribución limpia;
- ejecución local actual de pytest/build.

El resultado actualizado informado por el usuario para la suite completa es `1123 passed, 1 skipped in 57.27s`, ejecutada con `uv run pytest -q --ignore=backups --ignore=dist --ignore=build`. La prueba específica de ReminderResolver informó `4 passed in 0.58s`. Estos resultados son evidencia comunicada por el usuario; no fueron ejecutados durante esta actualización documental.
