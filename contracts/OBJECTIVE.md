# OBJECTIVE CONTRACT

Versión documental: 1.1
Contrato conceptual aprobado: 1.0
Auditoría de implementación: 28/11/2026

## 1. Propósito de diseño aprobado

Un Objective representa un resultado de negocio que NEXUS debe conseguir.
No representa una acción individual: representa el resultado esperado del trabajo.

Sus responsabilidades conceptuales son mantener el propósito, el estado de ejecución,
el contexto necesario, el resultado esperado y el historial del objetivo. No debe asumir
responsabilidades de ejecución ni conocer modelos de IA, herramientas, proveedores o
detalles de implementación.

## 2. Diferencia entre el contrato conceptual y el modelo implementado

El contrato conceptual aprobado define atributos como `source`, `expected_result`,
`context`, `constraints`, `plan_reference` y `execution_history`.

**Esos atributos no están declarados como campos de `Objective` en la implementación
auditada al 28/11/2026.** No deben tratarse como campos persistidos ni como capacidades
disponibles del modelo actual.

El modelo implementado se encuentra en:
`packages/planner/src/planner/objective.py`

### 2.1 Campos implementados

| Campo | Tipo / valor inicial | Descripción comprobada |
|---|---|---|
| `id` | `str` | Identificador requerido. |
| `title` | `str` | Título requerido. La fábrica actual lo completa con `intent.action`. |
| `status` | `ObjectiveStatus` | Estado. Valor inicial `created`. |
| `priority` | `int` | Prioridad numérica. Valor inicial `100`. |
| `metadata` | `dict` | Metadatos libres. Valor inicial `{}`. |

La implementación utiliza Pydantic (`BaseModel` y `Field`).

### 2.2 Campos conceptuales aún no implementados como campos del modelo

Los siguientes elementos pertenecen al contrato conceptual aprobado, pero no son
atributos declarados de `Objective` en el código auditado:

- `source`
- `expected_result`
- `context`
- `constraints`
- `plan_reference`
- `execution_history`
- `created_at`
- `updated_at`

No se debe inferir que están disponibles por el solo hecho de que el modelo admita
un diccionario `metadata`.

## 3. Estados implementados

El enum `ObjectiveStatus` declara:

- `CREATED` (`created`)
- `PLANNING` (`planning`)
- `READY` (`ready`)
- `RUNNING` (`running`)
- `COMPLETED` (`completed`)
- `FAILED` (`failed`)
- `CANCELLED` (`cancelled`)

La ejecución observada implementa estas transiciones principales:

1. La creación deja el objetivo en `CREATED` por defecto.
2. `Planner.create_plan()` cambia el estado a `PLANNING`.
3. Si el plan supera las validaciones y contiene pasos, cambia a `READY`.
4. Si falla la resolución de herramientas, la validación de estructura, el grafo
   o la generación de pasos, cambia a `FAILED`.
5. Durante la ejecución de una acción, el estado cambia a `RUNNING`.
6. Al completar todos los pasos, el estado cambia a `COMPLETED`.
7. Ante errores de ejecución, bloqueo del grafo o denegación de autorización,
   el estado cambia a `FAILED`.

`CANCELLED` está declarado en el enum, pero la extracción auditada no permite
documentar un flujo operativo completo de cancelación.

Los estados `WAITING` y `VALIDATING`, presentes en el ciclo de vida conceptual
original, **no están declarados** en el enum implementado.

## 4. Creación actual del Objective

Archivo: `packages/planner/src/planner/objective_factory.py`

`ObjectiveFactory.create(intent)` construye el modelo con:

- `id`: UUID generado.
- `title`: `intent.action`.
- `metadata`: copia de `intent.parameters` más `original_text`.

Los demás campos utilizan sus valores predeterminados.

Esto describe el comportamiento actual de la fábrica; no implica que el título
sea ya una descripción de resultado de negocio ni que el objetivo tenga
`expected_result` estructurado.

## 5. Límites de responsabilidad

El Objective representa el objetivo y su estado. La generación y ejecución del plan
se delegan a Planner, ExecutionContext, Executor y ActionManager.

El Engine coordina el ciclo cognitivo; no ejecuta Actions directamente.

## 6. Archivos de referencia

- `packages/planner/src/planner/objective.py`
- `packages/planner/src/planner/objective_factory.py`
- `packages/planner/src/planner/planner.py`
- `packages/planner/src/planner/execution_context.py`
- `packages/runtime/src/runtime/executor.py` (ruta lógica del módulo; confirmar ubicación
  física según el paquete runtime del checkout)
- `packages/actions/src/actions/manager.py`

## 7. Criterio de mantenimiento

Cuando se implementen los campos del contrato conceptual que hoy faltan, actualizar
esta auditoría con evidencia del modelo, persistencia y pruebas correspondientes.
No eliminar ni reinterpretar silenciosamente el contrato conceptual aprobado.
