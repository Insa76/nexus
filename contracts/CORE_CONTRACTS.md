# NEXUS — CORE CONTRACTS

Versión documental: 1.0
Auditoría de implementación: 28/11/2026
Base examinada: extracción `NEXUS_AUDITORIA_CONTRATOS.txt`, generada el 28/11/2026.

## 1. Propósito

Este documento identifica los contratos estructurales del ciclo de planificación,
ejecución y verificación que aparecen en la implementación auditada.

No sustituye los contratos específicos de Objective y Plan. Tampoco declara
implementadas capacidades que solo estén previstas en documentos conceptuales.

## 2. Flujo principal

```text
Solicitud
   |
   v
Intent
   |
   v
ObjectiveFactory
   |
   v
Objective
   |
   v
Planner.create_plan()
   |
   v
ExecutionPlan + PlanStep[]
   |
   v
ExecutionContext
   |
   v
Executor
   |
   +--> ActionManager --> Action autorizada y ejecutada
   |
   v
Evidencia de ejecución
   |
   v
Verifier
   |
   v
VerificationResult
```

El Engine coordina las capas del ciclo cognitivo y no ejecuta Actions directamente.

## 3. Contratos de datos

### 3.1 Intent

Implementación: `packages/planner/src/planner/intent.py`

Campos declarados:
- `action: str`
- `confidence: float` (predeterminado `1.0`)
- `parameters: dict[str, Any]` (predeterminado `{}`)
- `original_text: str`
- `sub_intents: list[Intent]` (predeterminado `[]`)

La propiedad `is_compound` devuelve si hay sub-intenciones. Una intención puede
representar una acción simple o una secuencia de sub-intenciones.

### 3.2 Objective

Implementación: `packages/planner/src/planner/objective.py`

Campos:
- `id: str`
- `title: str`
- `status: ObjectiveStatus` (predeterminado `CREATED`)
- `priority: int` (predeterminado `100`)
- `metadata: dict` (predeterminado `{}`)

Estados declarados:
`CREATED`, `PLANNING`, `READY`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`.

La diferencia entre este modelo y el contrato conceptual aprobado está documentada
en `OBJECTIVE.md`.

### 3.3 PlanStep y ExecutionPlan

Implementación: `packages/planner/src/planner/plan.py`

`PlanStep`:
- `id`, `name`, `description`, `action`
- `status: StepStatus` (predeterminado `PENDING`)
- `metadata`
- `depends_on`
- `consumes`
- `produces`

`ExecutionPlan`:
- `objective_id`
- `steps`
- `current_step`
- `completed`
- `metadata`

Estados declarados de paso:
`PENDING`, `READY`, `RUNNING`, `COMPLETED`, `FAILED`, `SKIPPED`.

No existe un campo `status` ni un enum de estado propio de `ExecutionPlan` en el
modelo auditado. Su finalización global se representa mediante `completed`.

### 3.4 ExecutionContext

Implementación: `packages/planner/src/planner/execution_context.py`

Campos declarados:
- `objective: Objective`
- `plan: ExecutionPlan`
- `request_text: str | None`
- `actor_id: str | None`
- `actor_type: str | None`
- `variables: dict[str, Any]`
- `artifacts: dict[str, Any]`
- `results: dict[str, Any]`
- `errors: list[str]`
- `current_step: int`
- `finished: bool`
- `step_evidence: dict[str, dict[str, Any]]`

Los campos con contenedores mutables usan fábricas de valores predeterminados.

Responsabilidades observadas:
- localizar el paso actual y buscar pasos por ID;
- validar dependencias de pasos;
- validar la disponibilidad de artifacts consumidos;
- registrar evidencia por paso, guardando diferencias de resultados y artifacts;
- marcar pasos en ejecución o fallidos;
- avanzar el flujo y actualizar los estados globales;
- mantener variables, resultados, artifacts y errores de ejecución.

`current_step` y `finished` pertenecen al contexto de ejecución, no al modelo Objective.

### 3.5 VerificationResult

Implementación: `packages/planner/src/planner/verification.py`

Es un dataclass inmutable (`frozen=True`) con:
- `verified: bool`
- `confidence: float`
- `reason: str`
- `evidence: list[dict[str, Any]]` (predeterminado `[]`)
- `metadata: dict[str, Any]` (predeterminado `{}`)

La propiedad `status` devuelve `verified` o `not_verified` según `verified`.

El Verifier comprueba el resultado de ejecución, la finalización global del plan y,
para planes compuestos, la evidencia individual de los pasos. La verificación no
debe confundirse con el mero hecho de que una Action haya sido invocada.

## 4. Responsabilidades de las capas

| Componente | Responsabilidad observada |
|---|---|
| `ObjectiveFactory` | Construir Objective desde Intent. |
| `Planner` | Generar pasos, resolver herramientas y validar estructura/dependencias. |
| `ExecutionContext` | Mantener estado operativo, datos y evidencia de la ejecución. |
| `Executor` | Seleccionar pasos ejecutables y determinar la finalización global del plan. |
| `ActionManager` | Resolver y ejecutar la Action del paso; comprobar autorización si está configurada; registrar evidencia. |
| `Verifier` | Determinar si la ejecución y la evidencia permiten considerar verificado el objetivo. |
| `Engine` | Coordinar las capas del ciclo cognitivo. |

## 5. Reglas estructurales verificadas

1. Un `ExecutionPlan` está asociado a un Objective mediante `objective_id`.
2. Cada paso tiene un identificador propio.
3. Las dependencias de ejecución se expresan mediante IDs de otros pasos.
4. El Planner deriva dependencias de artifacts producidos y consumidos.
5. El Planner valida que los artifacts consumidos tengan un productor único dentro del plan.
6. El Planner valida que el grafo de dependencias no contenga ciclos.
7. El Executor no considera completado un plan hasta que todos los pasos estén completados.
8. Si se configura autorización de acciones, el ActionManager verifica el actor y el permiso antes de ejecutar la Action.
9. La evidencia por paso registra solo los cambios de resultados y artifacts producidos durante ese paso.
10. La verificación considera la ejecución, la finalización del plan y la evidencia de los pasos cuando corresponde.

## 6. Límites y aspectos no declarados

La auditoría no encontró en los modelos examinados:
- un `Objective.source` estructurado;
- un `Objective.expected_result` estructurado;
- campos Objective para contexto, restricciones, historial y timestamps;
- un identificador propio, versión, enum de estado o estimaciones en `ExecutionPlan`;
- un campo `checkpoints` en `ExecutionPlan`;
- un estado `WAITING` o `VALIDATING` en `ObjectiveStatus`.

No se deben introducir esos elementos como hechos implementados sin modificar y probar
el código correspondiente.

## 7. Fuentes examinadas

- `packages/planner/src/planner/intent.py`
- `packages/planner/src/planner/objective.py`
- `packages/planner/src/planner/objective_factory.py`
- `packages/planner/src/planner/plan.py`
- `packages/planner/src/planner/planner.py`
- `packages/planner/src/planner/execution_context.py`
- `packages/planner/src/planner/verification.py`
- `packages/runtime/src/runtime/executor.py`
- `packages/actions/src/actions/manager.py`
- `packages/engine/src/engine/engine.py`

## 8. Estado de validación

Este documento refleja inspección estática de la extracción de archivos generada
por el usuario el 28/11/2026. No se ejecutaron pruebas ni se modificó código durante
esta auditoría documental.

La suite de pruebas reportada previamente por el usuario (`1119 passed, 1 skipped`)
es un resultado histórico informado por el usuario; no se volvió a ejecutar en esta
intervención.
