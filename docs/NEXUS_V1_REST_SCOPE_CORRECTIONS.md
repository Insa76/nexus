# NEXUS V1 — Correcciones de scope REST

## Alcance del paquete

- H-01: serializar lecturas y operaciones REST sensibles al scope con las transiciones de contexto.
- H-02: fijar mediante regresión la política de recuperación fail-closed para selecciones persistidas antiguas sin `project_id`.
- H-03: hacer que REST consulte la misma política de visibilidad de tareas que `TaskCognitiveAccess`, incluyendo tareas locales en modo `local_single_user`.
- H-04: no se modifica. La relación entre usuario y organización continúa siendo una decisión de producto pendiente.

## Política H-02

Una selección persistida antigua que no contiene `project_id` se hidrata con el default `None`. Al construir el contexto, `active_project_id=None` significa que no hay proyecto activo y, por tanto, no se habilita el acceso a todos los proyectos de la organización. Esta política falla cerrada y evita ampliar visibilidad automáticamente tras una actualización.

La prueba `test_context_legacy_selection_without_project_id_fails_closed` simula literalmente una fila SQLite escrita sin la clave `project_id`.

## Política H-03

`TaskCognitiveAccess.visible_tasks_for_context()` publica la política ya aplicada por el acceso cognitivo. REST reutiliza esa misma política para listar, actualizar y eliminar tareas. No se duplica la lógica ni se introduce una segunda interpretación de `NEXUS_PROFILE_MODE`.

## H-01: sección crítica

Se usa `threading.RLock` porque los handlers serializados llaman helpers que también pueden necesitar el mismo lock (por ejemplo, la eliminación de recursos de contexto y la sincronización del Engine). La sección crítica abarca la lectura/validación de visibilidad y la mutación, evitando que una activación concurrente cambie el contexto entre ambos pasos.

Las respuestas de colección se construyen bajo lock a partir de una única lectura y se envían una vez finalizada la sección crítica. Los streams SSE no se ejecutan bajo `engine_lock`.

## Límites de verificación

El paquete se construyó con el `server.py` adjuntado por el usuario y los tests recuperados del ZIP de auditoría. No se afirma ejecución de la suite completa ni build de Console sobre el repositorio local del usuario. La validación runtime debe hacerse sobre la rama `integration/nexus-v1-consolidation` después de aplicar el overlay.
