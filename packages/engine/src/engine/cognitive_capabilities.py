from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from documents.cognitive import (
    DocumentCognitiveAccess,
    DocumentCognitiveResult,
)
from processes.cognitive import (
    ProcessCognitiveAccess,
    ProcessCognitiveResult,
)
from processes.models import Process, ProcessStatus
from rules.cognitive import (
    RuleCognitiveAccess,
    RuleCognitiveResult,
)
from rules.models import Rule, RuleStatus
from tasks.cognitive import TaskCognitiveAccess, TaskCognitiveResult
from tasks.models import Task, TaskStatus
from context.models import AssistantContext
from security.authorization import AuthorizationService
from security.models import Actor
from security.permissions import Permission, PermissionAction


@dataclass(frozen=True, slots=True)
class CognitiveCapabilityContext:
    """
    Contexto disponible para una operación cognitiva.

    Mantiene la información de entrada separada de las
    implementaciones concretas de las capabilities.
    """

    context: object
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CognitiveCapabilityInvocation:
    """
    Representa una capability cognitiva seleccionada,
    pero todavía no ejecutada.
    """

    capability: str
    operation: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CognitiveCapabilityDescriptor:
    """
    Describe una capability cognitiva disponible.

    El descriptor permite separar:

    - qué capability existe
    - qué operación expone
    - qué acción puede seleccionarla

    No contiene implementación ni ejecuta nada.
    """

    capability: str
    operation: str
    action: str


@dataclass(frozen=True, slots=True)
class CognitiveCapabilityOperation:
    """
    Describe una operación cognitiva disponible.

    Representa la capacidad concreta que el Cognitive Core
    puede utilizar.
    """

    capability: str
    operation: str
    action: str


class CognitiveCapabilityRouter:
    """
    Punto de entrada para que el Cognitive Core utilice capabilities.

    No conoce stores ni detalles internos de Documents, Processes o Rules.
    """

    def __init__(
        self,
        *,
        document_access: DocumentCognitiveAccess | None = None,
        process_access: ProcessCognitiveAccess | None = None,
        rule_access: RuleCognitiveAccess | None = None,
        task_access: TaskCognitiveAccess | None = None,
        authorization: AuthorizationService | None = None,
        actor: Actor | None = None,
    ) -> None:
        self._document_access = document_access
        self._process_access = process_access
        self._rule_access = rule_access
        self._task_access = task_access
        self._authorization = authorization
        self._actor = actor

    @property
    def document_access(self) -> DocumentCognitiveAccess | None:
        return self._document_access

    @property
    def process_access(self) -> ProcessCognitiveAccess | None:
        return self._process_access

    @property
    def rule_access(self) -> RuleCognitiveAccess | None:
        return self._rule_access

    @property
    def task_access(self) -> TaskCognitiveAccess | None:
        return self._task_access

    @property
    def descriptors(self) -> tuple[CognitiveCapabilityDescriptor, ...]:
        """
        Devuelve las capabilities cognitivas actualmente disponibles.
        """

        descriptors: list[CognitiveCapabilityDescriptor] = []

        if self._document_access is not None:
            descriptors.append(
                CognitiveCapabilityDescriptor(
                    capability="documents",
                    operation="find_relevant",
                    action="documents.find_relevant",
                )
            )
            descriptors.append(CognitiveCapabilityDescriptor("documents", "write_file", "documents.write_file"))

        if self._process_access is not None:
            descriptors.extend(
                (
                    CognitiveCapabilityDescriptor(
                        capability="processes",
                        operation="find_relevant",
                        action="processes.find_relevant",
                    ),
                    CognitiveCapabilityDescriptor(
                        capability="processes",
                        operation="get",
                        action="processes.get",
                    ),
                    CognitiveCapabilityDescriptor(
                        capability="processes",
                        operation="list",
                        action="processes.list",
                    ),
                    CognitiveCapabilityDescriptor("processes", "create", "processes.create"),
                    CognitiveCapabilityDescriptor("processes", "update", "processes.update"),
                    CognitiveCapabilityDescriptor("processes", "transition", "processes.transition"),
                )
            )

        if self._rule_access is not None:
            descriptors.extend(
                (
                    CognitiveCapabilityDescriptor(
                        capability="rules",
                        operation="find_relevant",
                        action="rules.find_relevant",
                    ),
                    CognitiveCapabilityDescriptor(
                        capability="rules",
                        operation="get",
                        action="rules.get",
                    ),
                    CognitiveCapabilityDescriptor(
                        capability="rules",
                        operation="list",
                        action="rules.list",
                    ),
                    CognitiveCapabilityDescriptor("rules", "create", "rules.create"),
                    CognitiveCapabilityDescriptor("rules", "update", "rules.update"),
                    CognitiveCapabilityDescriptor("rules", "set_status", "rules.set_status"),
                )
            )

        if self._task_access is not None:
            descriptors.extend((
                CognitiveCapabilityDescriptor("tasks", "create", "tasks.create"),
                CognitiveCapabilityDescriptor("tasks", "find_relevant", "tasks.find_relevant"),
                CognitiveCapabilityDescriptor("tasks", "get", "tasks.get"),
                CognitiveCapabilityDescriptor("tasks", "list", "tasks.list"),
                CognitiveCapabilityDescriptor("tasks", "update", "tasks.update"),
                CognitiveCapabilityDescriptor("tasks", "transition", "tasks.transition"),
            ))

        return tuple(descriptors)

    def available_capabilities(self) -> tuple[str, ...]:
        """
        Devuelve los identificadores de las capabilities cognitivas
        actualmente disponibles para el Cognitive Core.
        """

        return tuple(dict.fromkeys(
            descriptor.capability
            for descriptor in self.descriptors
        ))

    def available_operations(
        self,
    ) -> tuple[CognitiveCapabilityOperation, ...]:
        """
        Devuelve las operaciones cognitivas actualmente disponibles.
        """

        return tuple(
            CognitiveCapabilityOperation(
                capability=descriptor.capability,
                operation=descriptor.operation,
                action=descriptor.action,
            )
            for descriptor in self.descriptors
        )

    def find_operation(
        self,
        *,
        action: str,
    ) -> CognitiveCapabilityOperation | None:
        """
        Busca la operación cognitiva asociada a una acción.
        """

        for operation in self.available_operations():
            if operation.action == action:
                return operation

        return None

    @staticmethod
    def summarize_operation_result(
        result: (
            DocumentCognitiveResult
            | ProcessCognitiveResult
            | RuleCognitiveResult
            | TaskCognitiveResult
            | Task
            | tuple[Task, ...]
            | Process
            | tuple[Process, ...]
            | Rule
            | tuple[Rule, ...]
            | None
        ),
        *,
        operation: str,
    ) -> dict[str, Any]:
        if isinstance(result, DocumentCognitiveResult):
            count = len(result.documents)

            return {
                "operation": "documents.find_relevant",
                "result_count": count,
                "document_count": count,
                "query_count": len(result.query.documents),
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if isinstance(result, ProcessCognitiveResult):
            count = len(result.processes)

            return {
                "operation": "processes.find_relevant",
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if isinstance(result, RuleCognitiveResult):
            count = len(result.rules)

            return {
                "operation": "rules.find_relevant",
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if isinstance(result, TaskCognitiveResult):
            count = len(result.tasks)
            return {
                "operation": "tasks.find_relevant",
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if operation == "tasks.get":
            count = 1 if isinstance(result, Task) else 0
            return {"operation": operation, "result_count": count, "has_results": count > 0, "status": "found" if count else "empty"}

        if operation == "tasks.list":
            if not isinstance(result, tuple) or (result and not all(isinstance(item, Task) for item in result)):
                raise TypeError(f"Expected tuple[Task, ...] result for {operation}")
            count = len(result)
            return {"operation": operation, "result_count": count, "has_results": count > 0, "status": "found" if count else "empty"}

        if operation in {"tasks.create", "tasks.update", "tasks.transition"}:
            if not isinstance(result, Task):
                raise TypeError(f"Expected Task result for {operation}")
            return {"operation": operation, "result_count": 1, "has_results": True, "status": "completed", "task_id": result.id}

        if operation == "processes.get":
            count = 1 if isinstance(result, Process) else 0

            return {
                "operation": operation,
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if operation == "processes.list":
            if not isinstance(result, tuple):
                raise TypeError(
                    f"Expected tuple result for {operation}, "
                    f"got {type(result)!r}"
                )

            if result and not all(
                isinstance(item, Process)
                for item in result
            ):
                raise TypeError(
                    f"Expected tuple[Process, ...] result for {operation}, "
                    f"got {type(result)!r}"
                )

            count = len(result)

            return {
                "operation": operation,
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if operation in {"processes.create", "processes.update", "processes.transition"}:
            if not isinstance(result, Process):
                raise TypeError(f"Expected Process result for {operation}")
            return {"operation": operation, "result_count": 1, "has_results": True, "status": "completed", "process_id": result.id}

        if operation == "rules.get":
            count = 1 if isinstance(result, Rule) else 0

            return {
                "operation": operation,
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if operation == "rules.list":
            if not isinstance(result, tuple):
                raise TypeError(
                    f"Expected tuple result for {operation}, "
                    f"got {type(result)!r}"
                )

            if result and not all(
                isinstance(item, Rule)
                for item in result
            ):
                raise TypeError(
                    f"Expected tuple[Rule, ...] result for {operation}, "
                    f"got {type(result)!r}"
                )

            count = len(result)

            return {
                "operation": operation,
                "result_count": count,
                "has_results": count > 0,
                "status": "found" if count > 0 else "empty",
            }

        if operation in {"rules.create", "rules.update", "rules.set_status"}:
            if not isinstance(result, Rule):
                raise TypeError(f"Expected Rule result for {operation}")
            return {"operation": operation, "result_count": 1, "has_results": True, "status": "completed", "rule_id": result.id}

        raise TypeError(
            f"Unsupported cognitive capability result type: {type(result)!r}"
        )

    def find_relevant_documents(
        self,
        *,
        context: object,
        name: str | None = None,
        mime_type: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> DocumentCognitiveResult:
        if self._document_access is None:
            raise RuntimeError(
                "Document cognitive capability is not available."
            )

        return self._document_access.find_relevant(
            context=context,
            name=name,
            mime_type=mime_type,
            offset=offset,
            limit=limit,
        )

    def find_relevant_processes(
        self,
        *,
        context: object,
    ) -> ProcessCognitiveResult:
        if self._process_access is None:
            raise RuntimeError(
                "Process cognitive capability is not available."
            )

        return self._process_access.find_relevant(
            context=context,
        )

    def get_process(
        self,
        *,
        process_id: str,
        context: object,
    ) -> Process | None:
        if self._process_access is None:
            raise RuntimeError(
                "Process cognitive capability is not available."
            )

        return self._process_access.get(process_id, context=context)

    def list_processes(self, *, context: object) -> tuple[Process, ...]:
        if self._process_access is None:
            raise RuntimeError(
                "Process cognitive capability is not available."
            )

        return self._process_access.list(context=context)

    def find_relevant_tasks(self, *, context: object) -> TaskCognitiveResult:
        if self._task_access is None:
            raise RuntimeError("Task cognitive capability is not available.")
        return self._task_access.find_relevant(context=context)

    def get_task(self, *, task_id: str, context: object) -> Task | None:
        if self._task_access is None:
            raise RuntimeError("Task cognitive capability is not available.")
        return self._task_access.get(task_id, context=context)

    def list_tasks(self, *, context: object) -> tuple[Task, ...]:
        if self._task_access is None:
            raise RuntimeError("Task cognitive capability is not available.")
        return self._task_access.list(context=context)

    def find_relevant_rules(
        self,
        *,
        context: object,
    ) -> RuleCognitiveResult:
        if self._rule_access is None:
            raise RuntimeError(
                "Rule cognitive capability is not available."
            )

        return self._rule_access.find_relevant(
            context=context,
        )

    def get_rule(
        self,
        *,
        rule_id: str,
        context: object,
    ) -> Rule | None:
        if self._rule_access is None:
            raise RuntimeError(
                "Rule cognitive capability is not available."
            )

        return self._rule_access.get(rule_id, context=context)

    def list_rules(self, *, context: object) -> tuple[Rule, ...]:
        if self._rule_access is None:
            raise RuntimeError(
                "Rule cognitive capability is not available."
            )

        return self._rule_access.list(context=context)

    def select(
        self,
        *,
        action: str,
        parameters: dict[str, Any] | None = None,
    ) -> CognitiveCapabilityInvocation | None:
        """
        Determina si una intención corresponde a una
        capability cognitiva disponible.

        La selección no ejecuta ninguna operación.
        """

        parameters = parameters or {}

        for descriptor in self.descriptors:
            if descriptor.action != action:
                continue

            return CognitiveCapabilityInvocation(
                capability=descriptor.capability,
                operation=descriptor.operation,
                parameters=dict(parameters),
            )

        return None

    def authorize_invocation(self, invocation: CognitiveCapabilityInvocation) -> None:
        """Apply the existing deny-by-default authorization policy."""
        if self._authorization is None:
            return
        if self._actor is None:
            raise PermissionError("Cognitive capability invocation has no authenticated actor.")
        permission = Permission(
            resource=f"{invocation.capability}.{invocation.operation}",
            action=PermissionAction.EXECUTE,
        )
        if not self._authorization.is_allowed(self._actor, permission):
            raise PermissionError(
                f"Actor is not authorized for {invocation.capability}.{invocation.operation}."
            )

    def invoke(
        self,
        invocation: CognitiveCapabilityInvocation,
        *,
        context: object,
        assistant_context: object | None = None,
    ) -> (
        DocumentCognitiveResult
        | ProcessCognitiveResult
        | RuleCognitiveResult
        | TaskCognitiveResult
        | Task
        | tuple[Task, ...]
        | Process
        | tuple[Process, ...]
        | Rule
        | tuple[Rule, ...]
        | None
    ):
        """
        Ejecuta la operación cognitiva previamente seleccionada.

        La invocación ocurre sobre el acceso cognitivo de la capability.
        No ejecuta acciones del Runtime.
        """

        self.authorize_invocation(invocation)

        if invocation.capability == "documents":
            if self._document_access is None:
                raise RuntimeError(
                    "Document cognitive capability is not available."
                )

            if invocation.operation == "write_file":
                name = invocation.parameters.get("name")
                content = invocation.parameters.get("content")
                if not isinstance(name, str) or not isinstance(content, str):
                    raise ValueError("documents.write_file requires name and content.")
                return self._document_access.write_file(
                    name=name, content=content,
                    overwrite=bool(invocation.parameters.get("overwrite", False)),
                )
            if invocation.operation != "find_relevant":
                raise ValueError(f"Unsupported documents operation: {invocation.operation}")

            return self._document_access.find_relevant(
    context=(
        assistant_context
        if assistant_context is not None
        else context
    ),
    name=invocation.parameters.get("name"),
    mime_type=invocation.parameters.get("mime_type"),
    offset=invocation.parameters.get("offset", 0),
    limit=invocation.parameters.get("limit"),
)

        if invocation.capability == "tasks":
            if self._task_access is None:
                raise RuntimeError("Task cognitive capability is not available.")
            if invocation.operation == "create":
                title = invocation.parameters.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("tasks.create requires a non-empty 'title'.")
                from datetime import datetime, timedelta
                due_at = (datetime.now().astimezone() + timedelta(days=1)).replace(hour=23, minute=59, second=0, microsecond=0) if invocation.parameters.get("due_relative") == "tomorrow" else None
                return self._task_access.create_for_context(
                    context=assistant_context if assistant_context is not None else AssistantContext(),
                    title=title.strip(),
                    description=invocation.parameters.get("description"),
                    priority=invocation.parameters.get("priority", "normal"),
                    due_at=due_at,
                )
            # Sin contexto explícito se usa el perfil local y sólo se exponen
            # tareas sin usuario/organización/proyecto asociados.
            if invocation.operation == "find_relevant":
                return self._task_access.find_relevant(context=assistant_context)
            if invocation.operation == "get":
                task_id = invocation.parameters.get("task_id")
                if not task_id:
                    raise ValueError("tasks.get requires 'task_id'.")
                return self._task_access.get(task_id, context=assistant_context)
            if invocation.operation == "list":
                return self._task_access.list(context=assistant_context)
            if invocation.operation == "update":
                reference = invocation.parameters.get("task_id") or invocation.parameters.get("task_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("tasks.update requires 'task_id' or 'task_reference'.")
                return self._task_access.update(
                    reference, context=assistant_context,
                    title=invocation.parameters.get("title"),
                    description=invocation.parameters.get("description"),
                    priority=invocation.parameters.get("priority"),
                )
            if invocation.operation == "transition":
                reference = invocation.parameters.get("task_id") or invocation.parameters.get("task_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("tasks.transition requires 'task_id' or 'task_reference'.")
                try:
                    target = TaskStatus(invocation.parameters.get("target_status"))
                except (TypeError, ValueError) as exc:
                    raise ValueError("target_status debe ser pending, in_progress, completed o cancelled.") from exc
                updated = self._task_access.transition(reference, target, context=assistant_context)
                if updated is None:
                    raise ValueError("La tarea no existe dentro del contexto activo.")
                return updated
            raise ValueError(f"Unsupported tasks operation: {invocation.operation}")

        if invocation.capability == "processes":
            if self._process_access is None:
                raise RuntimeError(
                    "Process cognitive capability is not available."
                )

            if invocation.operation == "find_relevant":
                if assistant_context is None:
                    raise ValueError(
                        "processes.find_relevant requires 'assistant_context'."
                    )

                return self._process_access.find_relevant(
                    context=assistant_context,
                )

            if invocation.operation == "get":
                process_id = invocation.parameters.get("process_id")

                if not process_id:
                    raise ValueError(
                        "processes.get requires 'process_id'."
                    )

                if assistant_context is None:
                    raise ValueError(
                        "processes.get requires 'assistant_context'."
                    )

                return self._process_access.get(
                    process_id,
                    context=assistant_context,
                )

            if invocation.operation == "list":
                if assistant_context is None:
                    raise ValueError(
                        "processes.list requires 'assistant_context'."
                    )

                return self._process_access.list(
                    context=assistant_context,
                )

            if invocation.operation == "create":
                name = invocation.parameters.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("processes.create requires a non-empty 'name'.")
                return self._process_access.create(
                    context=assistant_context, name=name,
                    description=invocation.parameters.get("description"),
                )

            if invocation.operation == "update":
                reference = invocation.parameters.get("process_id") or invocation.parameters.get("process_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("processes.update requires 'process_id' or 'process_reference'.")
                return self._process_access.update(
                    reference, context=assistant_context,
                    name=invocation.parameters.get("name"),
                    description=invocation.parameters.get("description"),
                )

            if invocation.operation == "transition":
                reference = invocation.parameters.get("process_id") or invocation.parameters.get("process_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("processes.transition requires 'process_id' or 'process_reference'.")
                try:
                    target = ProcessStatus(invocation.parameters.get("target_status"))
                except (TypeError, ValueError) as exc:
                    raise ValueError("target_status de proceso no válido.") from exc
                updated = self._process_access.transition(reference, target, context=assistant_context)
                if updated is None:
                    raise ValueError("El proceso no existe dentro del contexto activo.")
                return updated

            raise ValueError(
                f"Unsupported processes operation: "
                f"{invocation.operation}"
            )


        if invocation.capability == "rules":
            if self._rule_access is None:
                raise RuntimeError(
                    "Rule cognitive capability is not available."
                )

            if invocation.operation == "find_relevant":
                if assistant_context is None:
                    raise ValueError(
                        "rules.find_relevant requires 'assistant_context'."
                    )

                return self._rule_access.find_relevant(
                    context=assistant_context,
                )

            if invocation.operation == "get":
                rule_id = invocation.parameters.get("rule_id")

                if not rule_id:
                    raise ValueError(
                        "rules.get requires 'rule_id'."
                    )

                if assistant_context is None:
                    raise ValueError(
                        "rules.get requires 'assistant_context'."
                    )

                return self._rule_access.get(
                    rule_id,
                    context=assistant_context,
                )

            if invocation.operation == "list":
                if assistant_context is None:
                    raise ValueError(
                        "rules.list requires 'assistant_context'."
                    )

                return self._rule_access.list(
                    context=assistant_context,
                )

            if invocation.operation == "create":
                name = invocation.parameters.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("rules.create requires a non-empty 'name'.")
                return self._rule_access.create(
                    context=assistant_context, name=name,
                    description=invocation.parameters.get("description"),
                )

            if invocation.operation == "update":
                reference = invocation.parameters.get("rule_id") or invocation.parameters.get("rule_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("rules.update requires 'rule_id' or 'rule_reference'.")
                return self._rule_access.update(
                    reference, context=assistant_context,
                    name=invocation.parameters.get("name"),
                    description=invocation.parameters.get("description"),
                )

            if invocation.operation == "set_status":
                reference = invocation.parameters.get("rule_id") or invocation.parameters.get("rule_reference")
                if not isinstance(reference, str) or not reference.strip():
                    raise ValueError("rules.set_status requires 'rule_id' or 'rule_reference'.")
                try:
                    target = RuleStatus(invocation.parameters.get("target_status"))
                except (TypeError, ValueError) as exc:
                    raise ValueError("target_status de regla no válido.") from exc
                updated = self._rule_access.set_status(reference, target, context=assistant_context)
                if updated is None:
                    raise ValueError("La regla no existe dentro del contexto activo.")
                return updated

        raise ValueError(
            f"Unsupported cognitive capability: "
            f"{invocation.capability}"
        )