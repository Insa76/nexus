# PLAN CONTRACT

Versión documental: 1.1
Auditoría de implementación: 28/11/2026

## 1. Alcance

Este documento describe el contrato de planificación y ejecución que está implementado
en los modelos `PlanStep` y `ExecutionPlan`.

La implementación no utiliza actualmente un modelo `Plan` con los campos
`id`, `version`, `status`, `checkpoints`, `estimated_cost`, `estimated_duration`,
`created_at` y `updated_at` que figuraban en el borrador anterior.

## 2. Modelo implementado: ExecutionPlan

Archivo: `packages/planner/src/planner/plan.py`

`ExecutionPlan` es un modelo Pydantic que representa el plan generado para cumplir
un Objective. Sus campos son:

| Campo | Tipo / valor inicial | Significado |
|---|---|---|
| `objective_id` | `str` requerido | Identificador del Objective asociado. |
| `steps` | `list[PlanStep]`, `[]` | Pasos que componen el plan. |
| `current_step` | `int`, `0` | Posición/puntero operativo mantenido durante la ejecución. |
| `completed` | `bool`, `False` | Indicador de finalización global del plan. |
| `metadata` | `dict`, `{}` | Metadatos del plan; el Planner registra aquí errores de generación/validación. |

El plan no declara un identificador propio, una versión, un enum de estado, checkpoints,
estimación de costo, estimación de duración ni marcas de tiempo.

`current_step` no debe interpretarse como identificador de paso. En el Executor auditado
se usa como índice/puntero operativo; al avanzar, puede actualizarse con la cantidad
de pasos completados.

## 3. Modelo implementado: PlanStep

Cada paso es un modelo Pydantic con los siguientes campos:

| Campo | Tipo / valor inicial | Significado |
|---|---|---|
| `id` | `str` requerido | Identificador del paso. |
| `name` | `str` requerido | Nombre del paso. |
| `description` | `str` requerido | Descripción del paso. |
| `action` | `str` requerido | Acción que debe resolver el runtime. |
| `status` | `StepStatus`, `PENDING` | Estado del paso. |
| `metadata` | `dict`, `{}` | Parámetros/metadatos asociados al paso. |
| `depends_on` | `list[str]`, `[]` | IDs de pasos que deben completarse antes. |
| `consumes` | `list[str]`, `[]` | Artifacts requeridos como entrada. |
| `produces` | `list[str]`, `[]` | Artifacts generados como salida. |

La fábrica del plan asigna actualmente:
- `id`: UUID.
- `name`: acción de la intención (`sub_intent.action`).
- `description`: texto original de la intención.
- `action`: acción de la intención.
- `metadata`: copia de los parámetros de la intención.
- `consumes` y `produces`: valores declarados por la herramienta resuelta, si están disponibles.

## 4. Estados de PlanStep

El enum `StepStatus` declara:

- `PENDING` (`pending`)
- `READY` (`ready`)
- `RUNNING` (`running`)
- `COMPLETED` (`completed`)
- `FAILED` (`failed`)
- `SKIPPED` (`skipped`)

El flujo observado utiliza `PENDING` como estado inicial, `RUNNING` durante la
ejecución, `COMPLETED` al terminar correctamente y `FAILED` ante errores.
`READY` y `SKIPPED` están declarados, pero no se debe inferir un flujo operativo
completo para ellos sin evidencia adicional.

## 5. Generación y validación del plan

Archivo: `packages/planner/src/planner/planner.py`

`Planner.create_plan(objective, intent)`:

1. Cambia el Objective a `PLANNING`.
2. Crea un `ExecutionPlan` vinculado mediante `objective_id`.
3. Utiliza `intent.sub_intents` si la intención es compuesta; de lo contrario,
   planifica una única intención.
4. Resuelve las herramientas mediante `tool_resolver`, cuando está configurado.
5. Construye un `PlanStep` por intención.
6. Deriva dependencias a partir de los artifacts `produces` y `consumes`.
7. Valida que cada artifact consumido tenga exactamente un productor dentro del plan.
8. Valida que el grafo de dependencias sea acíclico.
9. Rechaza planes sin pasos ejecutables.
10. Deja el Objective en `READY` si todas las validaciones pasan; en caso de error,
    lo deja en `FAILED` y registra el motivo en `plan.metadata["error"]`.

La dependencia no se establece simplemente por el orden de los pasos. Se deriva de
la relación entre artifacts producidos y consumidos.

## 6. Ejecución

El `Executor` coordina la ejecución del grafo y es responsable del estado global del plan.
El `ActionManager` ejecuta la acción del paso seleccionado, aplica autorización cuando
está configurada y registra la evidencia producida por ese paso.

El Executor:
- selecciona pasos pendientes cuyas dependencias estén completadas;
- marca el paso y el Objective como `RUNNING`;
- guarda checkpoints de ejecución si existe un `execution_store`;
- invoca `ActionManager`;
- detiene y marca el Objective como `FAILED` si aparecen errores;
- marca `ExecutionPlan.completed = True` y Objective como `COMPLETED` cuando
  todos los pasos están completados;
- considera bloqueado y fallido el plan cuando quedan pasos pendientes sin
  dependencias ejecutables.

El resultado final se considera exitoso si no hay errores, el plan está marcado
como completado y todos sus pasos figuran como completados.

## 7. Campos del borrador anterior no implementados en ExecutionPlan

No están declarados en `ExecutionPlan`:

- `id`
- `objective_ref` (la implementación utiliza `objective_id`)
- `version`
- `status`
- `checkpoints` como campo del modelo
- `estimated_cost`
- `estimated_duration`
- `created_at`
- `updated_at`

Los checkpoints mencionados en la ejecución son operaciones de persistencia del
`execution_store`, no un atributo `checkpoints` del modelo `ExecutionPlan`.

## 8. Referencias

- `packages/planner/src/planner/plan.py`
- `packages/planner/src/planner/planner.py`
- `packages/planner/src/planner/execution_context.py`
- `packages/runtime/src/runtime/executor.py`
- `packages/actions/src/actions/manager.py`

## 9. Criterio de mantenimiento

Todo campo nuevo debe incorporarse aquí solo después de existir en el modelo,
su comportamiento estar definido y contar con pruebas que lo respalden.
