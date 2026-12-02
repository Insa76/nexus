from __future__ import annotations

import time
import re
import secrets
from memory import WorkingMemory
from memory.episode import Episode
from memory.episode_memory import EpisodeMemory
from memory.conversation_memory import ConversationMemory
from memory.semantic_knowledge_extractor import (
    SemanticKnowledgeExtractor,
)
from memory.semantic_memory import SemanticMemory
from memory.semantic_retriever import SemanticRetriever

from planner.intent_provider import IntentProvider
from planner.conversation_provider import ConversationProvider
from planner.objective_factory import ObjectiveFactory
from planner.planner import Planner
from planner.execution_context import ExecutionContext
from planner.context_builder import ContextBuilder
from planner.decision import DecisionEngine

from planner.verification import Verifier
from context import AssistantContext

from runtime.execution_result import ExecutionResult
from runtime.runtime import Runtime
from response.formatter import ResponseFormatter

from presence.presence_event_bus import PresenceEventBus
from documents.capability import DocumentCapability
from documents.cognitive import DocumentCognitiveAccess
from engine.cognitive_capabilities import CognitiveCapabilityRouter
from engine.cognitive_capabilities import CognitiveCapabilityInvocation
from processes.capability import ProcessCapability
from processes.cognitive import ProcessCognitiveAccess
from rules.capability import RuleCapability
from rules.cognitive import RuleCognitiveAccess
from tasks.capability import TaskCapability
from tasks.cognitive import TaskCognitiveAccess
from tasks.models import Task, TaskStatus
from tasks.lifecycle import can_transition
from processes.models import Process, ProcessStatus
from rules.models import RuleStatus
from documents.file_writer import WrittenFile


class Engine:
    """
    Motor principal de NEXUS.

    Coordina el ciclo cognitivo completo:

        REQUEST
            ↓
        MEMORY
            ↓
        CONTEXT
            ↓
        CAPABILITIES
            ↓
        INTENT
            ↓
        DECISION
            ↓
        OBJECTIVE
            ↓
        PLAN
            ↓
        EXECUTION CONTEXT
            ↓
        RUNTIME
            ↓
        VERIFICATION
            ↓
        EPISODIC MEMORY
            ↓
        SEMANTIC LEARNING
            ↓
        RESPONSE

    El Engine coordina las capas.
    No ejecuta Actions directamente.
    """

    def __init__(
    self,
    runtime: Runtime,
    intent_provider: IntentProvider,
    memory: WorkingMemory | None = None,
    assistant_context: AssistantContext | None = None,
    document_capability: DocumentCapability | None = None,
    document_cognitive_access: DocumentCognitiveAccess | None = None,
    cognitive_capability_router: CognitiveCapabilityRouter | None = None,
    process_capability: ProcessCapability | None = None,
    process_cognitive_access: ProcessCognitiveAccess | None = None,
    rule_capability: RuleCapability | None = None,
    rule_cognitive_access: RuleCognitiveAccess | None = None,
    task_capability: TaskCapability | None = None,
    task_cognitive_access: TaskCognitiveAccess | None = None,
    default_actor_id: str | None = None,
    default_actor_type: str | None = None,
    semantic_memory: SemanticMemory | None = None,
    episode_memory: EpisodeMemory | None = None,
    conversation_provider: ConversationProvider | None = None,
    conversation_memory: ConversationMemory | None = None,
) -> None:

        self._runtime = runtime
        self._intent_provider = intent_provider
        self._conversation_provider = conversation_provider
        self._conversation_memory = conversation_memory or ConversationMemory()
        self._assistant_context = (
            assistant_context
            if assistant_context is not None
            else AssistantContext()
        )
        self._document_capability = document_capability
        self._document_cognitive_access = document_cognitive_access
        self._cognitive_capability_router = cognitive_capability_router
        self._process_capability = process_capability
        self._process_cognitive_access = process_cognitive_access
        self._rule_capability = rule_capability
        self._rule_cognitive_access = rule_cognitive_access
        self._task_capability = task_capability
        self._task_cognitive_access = task_cognitive_access
        self._default_actor_id = default_actor_id
        self._default_actor_type = default_actor_type
        self._pending_cognitive_operations: dict[str, dict[str, object]] = {}
        self._objective_factory = ObjectiveFactory()

        self._memory = (
            memory
            if memory is not None
            else WorkingMemory()
        )

        #
        # ---------------------------------------------------------
        # MEMORIA EPISÓDICA
        # ---------------------------------------------------------
        #

        self._episode_memory = (
            episode_memory
            if episode_memory is not None
            else EpisodeMemory(self._memory)
        )

        #
        # ---------------------------------------------------------
        # CONSULTA EPISÓDICA
        # ---------------------------------------------------------
        #

        from memory.episode_query_engine import (
            EpisodeQueryEngine,
        )

        self._episode_query_engine = (
            EpisodeQueryEngine(
                self._episode_memory
            )
        )

        #
        # ---------------------------------------------------------
        # MEMORIA SEMÁNTICA
        # ---------------------------------------------------------
        #

        self._semantic_memory = semantic_memory if semantic_memory is not None else SemanticMemory()

        self._semantic_knowledge_extractor = (
            SemanticKnowledgeExtractor(
                self._semantic_memory
            )
        )

        self._semantic_retriever = (
            SemanticRetriever(
                self._semantic_memory
            )
        )

        #
        # ---------------------------------------------------------
        # CONTEXTO COGNITIVO
        # ---------------------------------------------------------
        #

        self._context_builder = ContextBuilder(
            semantic_retriever=self._semantic_retriever,
            assistant_context=self._assistant_context,
        )

        #
        # ---------------------------------------------------------
        # RESPONSE FORMATTER
        # ---------------------------------------------------------
        #

        self._response_formatter = ResponseFormatter()

        #
        # ---------------------------------------------------------
        # DECISION ENGINE
        # ---------------------------------------------------------
        #

        self._decision_engine = DecisionEngine()

        #
        # ---------------------------------------------------------
        # VERIFIER
        # ---------------------------------------------------------
        #

        self._verifier = Verifier()

        #
        # ---------------------------------------------------------
        # PLANNER
        # ---------------------------------------------------------
        #

        self._planner = Planner(
            tool_resolver=(
                self._runtime.tool_registry.resolve
            )
        )

        self._presence_events = PresenceEventBus()

    @property
    def response_formatter(self) -> ResponseFormatter:
        """
        Expone el formatter de respuestas de NEXUS.
        """

        return self._response_formatter

    @property
    def memory(self) -> WorkingMemory:
        """
        Expone la WorkingMemory del Engine.
        """

        return self._memory

    @property
    def episode_memory(self) -> EpisodeMemory:
        return self._episode_memory

    @property
    def semantic_memory(self) -> SemanticMemory:
        """
        Expone la memoria semántica de NEXUS.

        Se utiliza para inspección y para las capas
        cognitivas que necesiten consultar conocimiento.
        """

        return self._semantic_memory

    @property
    def semantic_retriever(self) -> SemanticRetriever:
        """
        Expone el recuperador semántico.
        """

        return self._semantic_retriever

    @property
    def decision_engine(self) -> DecisionEngine:
        """
        Expone el motor de decisión.
        """

        return self._decision_engine

    @property
    def verifier(self) -> Verifier:
        """
        Expone el verificador de objetivos.
        """

        return self._verifier

    @property
    def presence_events(self) -> PresenceEventBus:
        """
        Expone el bus de presencia de NEXUS.

        Los consumidores externos pueden suscribirse
        para observar transiciones reales del runtime.
        """

        return self._presence_events

    @property
    def document_capability(self) -> DocumentCapability | None:
        """
        Expone la capability cognitiva de documentos.

        El Engine conoce la capability, pero no conoce
        stores ni detalles internos del subsistema Documents.
        """

        return self._document_capability

    @property
    def document_cognitive_access(self) -> DocumentCognitiveAccess | None:
        """
        Expone el acceso cognitivo a Documents.

        El Engine recibe el contrato cognitivo ya compuesto
        y no conoce stores ni detalles internos de Documents.
        """
        return self._document_cognitive_access

    @property
    def cognitive_capability_router(
        self,
    ) -> CognitiveCapabilityRouter | None:
        """
        Expone el router de capabilities cognitivas.

        El Engine recibe el router ya compuesto y no conoce
        stores ni detalles internos de las capabilities.
        """
        return self._cognitive_capability_router

    @property
    def assistant_context(self) -> AssistantContext:
        """
        Devuelve el contexto operativo actualmente activo.
        """
        return self._assistant_context

    @property
    def conversation_memory(self) -> ConversationMemory:
        """Expose the durable transcript store for orderly application shutdown."""
        return self._conversation_memory

    def set_assistant_context(
        self,
        context: AssistantContext,
    ) -> None:
        """
        Actualiza el contexto cognitivo activo sin reconstruir
        el Engine ni modificar la identidad de seguridad.

        La capa superior debe serializar este cambio con las
        ejecuciones del motor.
        """
        if not isinstance(context, AssistantContext):
            raise TypeError(
                "context debe ser una instancia de AssistantContext."
            )

        # Keep the Engine and its ContextBuilder on the same active context.
        # ContextBuilder also supports direct build() calls without an explicit
        # assistant_context override, so its configured default must stay in sync.
        self._context_builder.set_assistant_context(context)
        self._assistant_context = context

    def _cognitive_scope_snapshot(self) -> tuple[str | None, str | None, str | None]:
        return (
            self._assistant_context.user.id if self._assistant_context.user else None,
            self._assistant_context.organization.id if self._assistant_context.organization else None,
            self._assistant_context.metadata.get("active_project_id"),
        )

    def _propose_cognitive_mutation(
        self,
        invocation: CognitiveCapabilityInvocation,
    ) -> ExecutionResult:
        """Validate and queue a context-bound mutation without writing data."""
        router = self._cognitive_capability_router
        if router is None:
            return ExecutionResult(success=False, message="La capability cognitiva no está disponible.", output={"status": "unavailable"})

        capability = invocation.capability
        operation = invocation.operation
        action = f"{capability}.{operation}"
        parameters = dict(invocation.parameters)
        entity_labels = {"tasks": "tarea", "processes": "proceso", "rules": "regla"}
        entity_label = entity_labels[capability]
        display_name = ""
        change_details = ""

        try:
            if capability == "tasks":
                if operation == "create":
                    title = parameters.get("title")
                    priority = parameters.get("priority", "normal")
                    description = parameters.get("description")
                    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
                        raise ValueError("La tarea necesita un título válido de hasta 200 caracteres.")
                    if priority not in {"low", "normal", "high", "urgent"}:
                        raise ValueError("La prioridad debe ser low, normal, high o urgent.")
                    if description is not None and (not isinstance(description, str) or len(description) > 4000):
                        raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                    parameters["title"] = title.strip()
                    display_name = title.strip()
                    change_details = f"Prioridad: {priority}. Se guardará en el contexto activo."
                else:
                    reference = parameters.get("task_id") or parameters.get("task_reference")
                    if not isinstance(reference, str) or not reference.strip():
                        raise ValueError("Indicá qué tarea querés modificar.")
                    preview = router.get_task(task_id=reference, context=self._assistant_context)
                    if preview is None:
                        raise ValueError("No encontré esa tarea dentro del contexto activo.")
                    parameters["task_id"] = preview.id
                    parameters.pop("task_reference", None)
                    display_name = preview.title
                    if operation == "update":
                        fields = [key for key in ("title", "description", "priority") if parameters.get(key) is not None]
                        if not fields:
                            raise ValueError("Indicá qué dato de la tarea querés actualizar.")
                        title = parameters.get("title")
                        description = parameters.get("description")
                        priority = parameters.get("priority")
                        if title is not None and (not isinstance(title, str) or not title.strip() or len(title.strip()) > 200):
                            raise ValueError("El título debe contener entre 1 y 200 caracteres.")
                        if description is not None and (not isinstance(description, str) or len(description) > 4000):
                            raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                        if priority is not None and priority not in {"low", "normal", "high", "urgent"}:
                            raise ValueError("La prioridad debe ser low, normal, high o urgent.")
                        if title is not None:
                            parameters["title"] = title.strip()
                        change_details = "Campos a modificar: " + ", ".join(fields) + "."
                    else:
                        try:
                            target = TaskStatus(parameters.get("target_status"))
                        except (TypeError, ValueError) as exc:
                            raise ValueError("Indicá un estado válido: in_progress, completed o cancelled.") from exc
                        if not can_transition(preview.status, target):
                            raise ValueError(f"No se puede cambiar la tarea de {preview.status.value} a {target.value}.")
                        parameters["target_status"] = target.value
                        change_details = f"Nuevo estado: {target.value}."

            elif capability == "processes":
                if operation == "create":
                    name = parameters.get("name")
                    description = parameters.get("description")
                    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
                        raise ValueError("El nombre del proceso debe contener entre 1 y 200 caracteres.")
                    if description is not None and (not isinstance(description, str) or len(description) > 4000):
                        raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                    parameters["name"] = name.strip()
                    display_name = name.strip()
                    change_details = "Se creará dentro del contexto activo."
                else:
                    reference = parameters.get("process_id") or parameters.get("process_reference")
                    if not isinstance(reference, str) or not reference.strip():
                        raise ValueError("Indicá qué proceso querés modificar.")
                    preview = router.get_process(process_id=reference, context=self._assistant_context)
                    if preview is None:
                        raise ValueError("No encontré ese proceso dentro del contexto activo.")
                    parameters["process_id"] = preview.id
                    parameters.pop("process_reference", None)
                    display_name = preview.name
                    if operation == "update":
                        fields = [key for key in ("name", "description") if parameters.get(key) is not None]
                        if not fields:
                            raise ValueError("Indicá qué dato del proceso querés actualizar.")
                        name = parameters.get("name")
                        description = parameters.get("description")
                        if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 200):
                            raise ValueError("El nombre debe contener entre 1 y 200 caracteres.")
                        if description is not None and (not isinstance(description, str) or len(description) > 4000):
                            raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                        if name is not None:
                            parameters["name"] = name.strip()
                        change_details = "Campos a modificar: " + ", ".join(fields) + "."
                    else:
                        try:
                            target = ProcessStatus(parameters.get("target_status"))
                        except (TypeError, ValueError) as exc:
                            raise ValueError("Indicá un estado válido: in_progress, completed o cancelled.") from exc
                        allowed = {
                            ProcessStatus.PENDING: {ProcessStatus.IN_PROGRESS, ProcessStatus.CANCELLED},
                            ProcessStatus.IN_PROGRESS: {ProcessStatus.COMPLETED, ProcessStatus.CANCELLED},
                            ProcessStatus.COMPLETED: set(),
                            ProcessStatus.CANCELLED: set(),
                        }
                        if target not in allowed[preview.status]:
                            raise ValueError(f"No se puede cambiar el proceso de {preview.status.value} a {target.value}.")
                        parameters["target_status"] = target.value
                        change_details = f"Nuevo estado: {target.value}."

            else:  # rules
                if operation == "create":
                    name = parameters.get("name")
                    description = parameters.get("description")
                    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
                        raise ValueError("El nombre de la regla debe contener entre 1 y 200 caracteres.")
                    if description is not None and (not isinstance(description, str) or len(description) > 4000):
                        raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                    parameters["name"] = name.strip()
                    display_name = name.strip()
                    change_details = "Se creará dentro del contexto activo."
                else:
                    reference = parameters.get("rule_id") or parameters.get("rule_reference")
                    if not isinstance(reference, str) or not reference.strip():
                        raise ValueError("Indicá qué regla querés modificar.")
                    preview = router.get_rule(rule_id=reference, context=self._assistant_context)
                    if preview is None:
                        raise ValueError("No encontré esa regla dentro del contexto activo.")
                    parameters["rule_id"] = preview.id
                    parameters.pop("rule_reference", None)
                    display_name = preview.name
                    if operation == "update":
                        fields = [key for key in ("name", "description") if parameters.get(key) is not None]
                        if not fields:
                            raise ValueError("Indicá qué dato de la regla querés actualizar.")
                        name = parameters.get("name")
                        description = parameters.get("description")
                        if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 200):
                            raise ValueError("El nombre debe contener entre 1 y 200 caracteres.")
                        if description is not None and (not isinstance(description, str) or len(description) > 4000):
                            raise ValueError("La descripción debe ser texto de hasta 4000 caracteres.")
                        if name is not None:
                            parameters["name"] = name.strip()
                        change_details = "Campos a modificar: " + ", ".join(fields) + "."
                    else:
                        try:
                            target = RuleStatus(parameters.get("target_status"))
                        except (TypeError, ValueError) as exc:
                            raise ValueError("Indicá un estado válido: active o inactive.") from exc
                        parameters["target_status"] = target.value
                        change_details = f"Nuevo estado: {target.value}."

            normalized = CognitiveCapabilityInvocation(capability, operation, parameters)
            router.authorize_invocation(normalized)
        except PermissionError as exc:
            return ExecutionResult(success=False, message=str(exc), output={"status": "unauthorized"})
        except (TypeError, ValueError) as exc:
            return ExecutionResult(success=False, message=str(exc), output={"status": "invalid_parameters"})

        now = time.monotonic()
        self._pending_cognitive_operations = {
            key: value for key, value in self._pending_cognitive_operations.items()
            if float(value["expires_at"]) > now
        }
        if len(self._pending_cognitive_operations) >= 100:
            return ExecutionResult(success=False, message="Hay demasiadas operaciones pendientes. Resolvé alguna antes de continuar.", output={"status": "pending_limit"})

        token = secrets.token_urlsafe(32)
        self._pending_cognitive_operations[token] = {
            "action": action,
            "parameters": parameters,
            "scope": self._cognitive_scope_snapshot(),
            "expires_at": now + 300,
        }
        message = f"NEXUS propone {operation.replace('_', ' ')} de {entity_label}: {display_name}. {change_details} Confirmá para guardar el cambio."
        result = ExecutionResult(
            success=True,
            message=message,
            output={"status": "confirmation_required", "operation": action, "proposed_parameters": parameters},
            metadata={"action": action, "confirmation_required": True, "confirmation_token": token, "confirmation_expires_in": 300, "response": message},
        )
        self._memory.add("execution_result", {"success": True, "message": message, "output": result.output, "metadata": result.metadata})
        self._conversation_memory.add("assistant", message, {"action": action, "confirmation_required": True})
        self._presence_events.emit_state("needs_confirmation", message="NEXUS espera confirmación para guardar el cambio.", data={"action": action})
        return result

    def confirm_cognitive_operation(self, token: str, *, approved: bool) -> ExecutionResult:
        """Consume one pending mutation and revalidates scope and authorization."""
        if not isinstance(approved, bool):
            return ExecutionResult(success=False, message="La aprobación debe ser un valor booleano explícito.", output={"status": "invalid_approval"})
        if not isinstance(token, str) or not token:
            return ExecutionResult(success=False, message="Token de confirmación inválido.", output={"status": "invalid_token"})
        pending = self._pending_cognitive_operations.pop(token, None)
        if pending is None:
            return ExecutionResult(success=False, message="La confirmación no existe, expiró o ya fue utilizada.", output={"status": "not_found"})
        if time.monotonic() > float(pending["expires_at"]):
            return ExecutionResult(success=False, message="La propuesta expiró. Volvé a solicitar la operación.", output={"status": "expired"})
        if not approved:
            result = ExecutionResult(success=True, message="Operación cancelada. No se modificaron los datos.", output={"status": "cancelled"}, metadata={"confirmed": False})
            self._presence_events.emit_state("idle", message=result.message, data={"status": "cancelled"})
            return result
        if self._cognitive_scope_snapshot() != pending["scope"]:
            return ExecutionResult(success=False, message="El contexto activo cambió. La operación fue cancelada por seguridad.", output={"status": "scope_changed"})
        router = self._cognitive_capability_router
        if router is None:
            return ExecutionResult(success=False, message="La capability cognitiva solicitada no está disponible.", output={"status": "unavailable"})
        action = str(pending["action"])
        invocation = router.select(action=action, parameters=dict(pending["parameters"]))
        if invocation is None:
            return ExecutionResult(success=False, message="La operación ya no está disponible.", output={"status": "unavailable"})
        try:
            router.authorize_invocation(invocation)
            resource = router.invoke(invocation, context={}, assistant_context=self._assistant_context)
        except PermissionError as exc:
            return ExecutionResult(success=False, message=str(exc), output={"status": "unauthorized"})
        except Exception as exc:
            return ExecutionResult(success=False, message=f"No se pudo completar la operación: {exc}", output={"status": "failed"})
        if resource is None:
            return ExecutionResult(success=False, message="El recurso ya no existe dentro del contexto activo.", output={"status": "not_found"})

        resource_name = getattr(resource, "name", getattr(resource, "title", "recurso"))
        resource_data = {
            "id": resource.id,
            "name": resource_name,
            "description": getattr(resource, "description", None),
            "status": resource.status.value,
            "user_id": getattr(resource, "user_id", None),
            "organization_id": getattr(resource, "organization_id", None),
            "project_id": getattr(resource, "project_id", None),
            "created_at": resource.created_at.isoformat(),
        }
        if hasattr(resource, "priority"):
            resource_data["priority"] = resource.priority
        if hasattr(resource, "due_at"):
            resource_data["due_at"] = resource.due_at.isoformat() if resource.due_at else None
        singular = {"tasks": "task", "processes": "process", "rules": "rule"}[action.split(".", 1)[0]]
        result = ExecutionResult(
            success=True,
            message=f"Operación confirmada: {singular} {resource_name}.",
            output={"operation": action, "status": "completed", singular: resource_data},
            metadata={"action": action, "confirmed": True, "verified_persisted": True},
        )
        self._memory.add("execution_result", {"success": True, "message": result.message, "output": result.output, "metadata": result.metadata})
        self._conversation_memory.add("assistant", result.message, {"action": action, "confirmed": True})
        self._presence_events.emit_state("completed", message=result.message, data={"action": action, "success": True})
        return result

    @property
    def task_capability(self) -> TaskCapability | None:
        return self._task_capability

    @property
    def task_cognitive_access(self) -> TaskCognitiveAccess | None:
        return self._task_cognitive_access

    @property
    def process_capability(self) -> ProcessCapability | None:
        return self._process_capability


    @property
    def process_cognitive_access(self) -> ProcessCognitiveAccess | None:
        return self._process_cognitive_access

    @property
    def rule_capability(self) -> RuleCapability | None:
        return self._rule_capability

    @property
    def rule_cognitive_access(self) -> RuleCognitiveAccess | None:
        return self._rule_cognitive_access

    def _handle_semantic_memory_intent(
        self,
        intent,
        original_text: str,
    ) -> ExecutionResult | None:
        # Resuelve las intenciones explícitas de memoria semántica de V1.
        supported_actions = {
            "system.remember_fact",
            "system.recall_fact",
            "system.recall_last_fact",
        }
        sub_intents = getattr(intent, "sub_intents", None)

        if isinstance(sub_intents, (list, tuple)) and sub_intents:
            intents = list(sub_intents)
        else:
            intents = [intent]
        # No interceptar compuestas que mezclen memoria con otras acciones.
        if not all(item.action in supported_actions for item in intents):
            return None

        
        # Validar todas las intenciones antes de modificar la memoria.
        for item in intents:
            parameters = item.parameters

            if item.action == "system.remember_fact":
                subject = parameters.get("subject")
                predicate = parameters.get("predicate")
                value = parameters.get("value")

                if not all(
                    isinstance(part, str) and part.strip()
                    for part in (subject, predicate, value)
                ):
                    return None

            elif item.action == "system.recall_fact":
                subject = parameters.get("subject", "user")
                predicate = parameters.get("predicate")

                if (
                    not isinstance(subject, str)
                    or not isinstance(predicate, str)
                    or not predicate.strip()
                ):
                    return None


        operations: list[dict[str, object]] = []
        responses: list[str] = []
        for item in intents:
            parameters = item.parameters
            if item.action == "system.remember_fact":
                subject = parameters.get("subject")
                predicate = parameters.get("predicate")
                value = parameters.get("value")
                if not all(
                    isinstance(part, str) and part.strip()
                    for part in (subject, predicate, value)
                ):
                    return None
                fact = self._semantic_memory.learn(
                    subject=subject,
                    predicate=predicate,
                    value=value.strip(),
                    source="user",
                )
                responses.append(f"Recordado: {fact.predicate} = {fact.value}.")
                operations.append({
                    "action": item.action,
                    "status": "stored",
                    "subject": fact.subject,
                    "predicate": fact.predicate,
                    "value": fact.value,
                })
                continue

            if item.action == "system.recall_fact":
                subject = parameters.get("subject", "user")
                predicate = parameters.get("predicate")

                if (
                    not isinstance(subject, str)
                    or not isinstance(predicate, str)
                    or not predicate.strip()
                ):
                    return None

                
                if predicate == "__all__":
                    user_facts = [
                        known_fact
                        for known_fact in self._semantic_memory.find_by_subject(
                            subject
                        )
                        if known_fact.source == "user"
                    ]

                    if not user_facts:
                        responses.append(
                            "Todavía no tengo ningún dato que me hayas pedido recordar."
                        )
                        operations.append({
                            "action": item.action,
                            "status": "not_found",
                        })
                    else:
                        facts_text = "; ".join(
                            f"{known_fact.predicate} = {known_fact.value}"
                            for known_fact in sorted(
                                user_facts,
                                key=lambda known_fact: known_fact.updated_at,
                                reverse=True,
                            )
                        )
                        responses.append(
                            f"Tengo registrado sobre vos: {facts_text}."
                        )
                        operations.append({
                            "action": item.action,
                            "status": "found",
                            "count": len(user_facts),
                        })

                    continue



                # Priorizar la coincidencia exacta.
                fact = self._semantic_memory.get(subject, predicate)

                # Si no existe una coincidencia exacta, buscar semánticamente.
                if fact is None:
                    matches = self._semantic_retriever.search(
                        original_text,
                        limit=10,
                    )
                    fact = next(
                        (
                            match.fact
                            for match in matches
                            if match.fact.subject == subject
                        ),
                        None,
                    )

                if fact is None:
                    responses.append(
                        f"Todavía no tengo registrado ese dato: {predicate}."
                    )
                    operations.append({
                        "action": item.action,
                        "status": "not_found",
                        "predicate": predicate,
                    })
                else:
                    responses.append(
                        f"Tengo registrado que {fact.predicate} es {fact.value}."
                    )
                    operations.append({
                        "action": item.action,
                        "status": "found",
                        "predicate": fact.predicate,
                        "value": fact.value,
                    })

                continue

            user_facts = [
                fact for fact in self._semantic_memory.find_by_subject("user")
                if fact.source == "user"
            ]
            if not user_facts:
                responses.append("Todavía no tengo ningún dato que me hayas pedido recordar.")
                operations.append({"action": item.action, "status": "not_found"})
            else:
                fact = max(user_facts, key=lambda known_fact: known_fact.updated_at)
                responses.append(f"Me pediste recordar: {fact.predicate} = {fact.value}.")
                operations.append({
                    "action": item.action,
                    "status": "found",
                    "predicate": fact.predicate,
                    "value": fact.value,
                })

        message = " ".join(responses)
        return ExecutionResult(
            success=True,
            message=message,
            output={"operations": operations},
            metadata={"action": intent.action, "original_text": original_text, "response": message},
        )

    @property
    def runtime(self) -> Runtime:
        """Runtime coordinator exposed for diagnostics and local API history."""
        return self._runtime

    async def execute(
        self,
        text: str,
    ) -> ExecutionResult:

        total_started_at = time.perf_counter()

        timings: dict[str, float] = {}

        #
        # ---------------------------------------------------------
        # 1. MEMORY
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        self._memory.add(
            "user_request",
            {
                "text": text,
            },
        )
        self._conversation_memory.add("user", text)

        self._presence_events.emit_state(
        "listening",
        message="NEXUS recibió una solicitud.",
        )

        timings["memory"] = (
            time.perf_counter()
            - stage_started_at
        )

        #
        # ---------------------------------------------------------
        # 2. CONTEXTO COGNITIVO
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        memory_context = self._context_builder.build(
            self._memory,
            semantic_query=text,
            assistant_context=self._assistant_context,
        )

        timings["cognitive_context"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "cognitive_context",
            memory_context,
        )

        self._presence_events.emit_state(
            "understanding",
            message="NEXUS recuperó el contexto relevante.",
        )

        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        capabilities = self._runtime.tool_registry.describe()

        if self._cognitive_capability_router is not None:
            cognitive_operations = (
                self._cognitive_capability_router.available_operations()
            )

            capabilities = [
                *capabilities,
                *[
                    {
                        "action": operation.action,
                        "capability": operation.capability,
                        "operation": operation.operation,
                        "type": "cognitive",
                    }
                    for operation in cognitive_operations
                ],
            ]

        timings["capabilities"] = (
            time.perf_counter()
            - stage_started_at
        )

        #
        # ---------------------------------------------------------
        # 4. INTENT
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        self._presence_events.emit_state(
            "thinking",
            message="NEXUS está interpretando la solicitud.",
        )

        intent = (
            await self._intent_provider.recognize(
                text,
                capabilities,
                memory_context,
            )
        )

        timings["intent"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "intent",
            {
                "action": intent.action,
                "confidence": intent.confidence,
                "parameters": intent.parameters,
                "original_text": intent.original_text,
            },
        )

        semantic_memory_result = self._handle_semantic_memory_intent(intent, text)
        if semantic_memory_result is not None:
            semantic_memory_result.metadata = {
                **semantic_memory_result.metadata,
                "timings": {
                    **timings,
                    "total": time.perf_counter() - total_started_at,
                },
            }
            self._memory.add(
                "execution_result",
                {
                    "success": semantic_memory_result.success,
                    "message": semantic_memory_result.message,
                    "output": semantic_memory_result.output,
                    "metadata": semantic_memory_result.metadata,
                },
            )
            self._presence_events.emit_state(
                "completed",
                message=semantic_memory_result.message,
                data={"action": intent.action},
            )
            return semantic_memory_result

        # Las consultas sobre la identidad y las capacidades de NEXUS
        # son respuestas conversacionales. No requieren seleccionar ni
        # ejecutar una herramienta, ni deben pasar por el DecisionEngine.
        if intent.action == "system.about_nexus":
            conversation_kind = intent.parameters.get("conversation_kind", "about")
            if conversation_kind == "greeting":
                message = "¡Hola! Soy NEXUS. Estoy acá y listo para ayudarte. ¿Qué necesitás?"
            elif conversation_kind == "status":
                message = (
                    "Sí, estoy operativo. El runtime de NEXUS está respondiendo "
                    "y puedo atender tus solicitudes. Decime qué necesitás hacer."
                )
            else:
                message = (
                    "Soy NEXUS, un asistente local que coordina un runtime "
                    "cognitivo. Puedo interpretar tus solicitudes, ayudarte "
                    "a consultar y gestionar tareas, procesos, reglas y "
                    "documentos, recuperar información de memoria y ejecutar "
                    "acciones locales cuando las herramientas y los permisos "
                    "correspondientes están disponibles. También puedo mostrar "
                    "en la consola cómo avanza cada ciclo de trabajo. Mis "
                    "capacidades concretas dependen de los módulos habilitados "
                    "en este equipo; las acciones sensibles siguen sujetas a "
                    "los controles de autorización de NEXUS."
                )
            result = ExecutionResult(
                success=True,
                message=message,
                output={
                    "kind": "about_nexus",
                    "response": message,
                },
                metadata={
                    "action": intent.action,
                    "original_text": text,
                    "response": message,
                    "requires_execution": False,
                    "timings": {
                        **timings,
                        "total": time.perf_counter() - total_started_at,
                    },
                },
            )
            self._memory.add(
                "decision",
                {
                    "decision_id": "conversation-about-nexus",
                    "selected_action": intent.action,
                    "confidence": intent.confidence,
                    "reason": "Conversational capability description; no system action required.",
                    "requires_execution": False,
                    "alternatives": [],
                    "metadata": {"kind": "conversation"},
                },
            )
            self._conversation_memory.add("assistant", message, {"provider": "deterministic"})
            self._memory.add(
                "execution_result",
                {
                    "success": True,
                    "message": message,
                    "output": result.output,
                    "metadata": result.metadata,
                },
            )
            self._presence_events.emit_state(
                "completed",
                message=message,
                data={"action": intent.action, "kind": "conversation"},
            )
            return result

        #
        # ---------------------------------------------------------
        # 5. DECISION
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        self._presence_events.emit_state(
            "deciding",
            message="NEXUS está evaluando la acción.",
            data={
                "intent": intent.action,
                "confidence": intent.confidence,
            },
        )

        cognitive_capability = None
        cognitive_capability_result = None
        is_cognitive_mutation = False

        if self._cognitive_capability_router is not None:
            cognitive_capability = self._cognitive_capability_router.select(
                action=intent.action,
                parameters=intent.parameters,
            )

        if cognitive_capability is not None:
            is_cognitive_mutation = (
                (cognitive_capability.capability == "tasks" and cognitive_capability.operation in {"create", "update", "transition"})
                or (cognitive_capability.capability == "processes" and cognitive_capability.operation in {"create", "update", "transition"})
                or (cognitive_capability.capability == "rules" and cognitive_capability.operation in {"create", "update", "set_status"})
            )

        if cognitive_capability is not None and not is_cognitive_mutation:
            self._memory.add(
                "cognitive_capability",
                {
                    "capability": cognitive_capability.capability,
                    "operation": cognitive_capability.operation,
                    "parameters": dict(
                        cognitive_capability.parameters,
                    ),
                },
            )

            cognitive_capability_result = (
                self._cognitive_capability_router.invoke(
                    cognitive_capability,
                    context=memory_context,
                    assistant_context=self._assistant_context,
                )
            )

            if cognitive_capability.capability == "documents" and cognitive_capability.operation == "write_file":
                if not isinstance(cognitive_capability_result, WrittenFile):
                    raise TypeError("documents.write_file did not return a verified WrittenFile.")
                written = cognitive_capability_result
                message = f"Documento creado y verificado: {written.path} ({written.size_bytes} bytes)."
                result = ExecutionResult(
                    success=True, message=message,
                    output={"kind": "document", "operation": "written", "path": written.path, "name": written.name, "size_bytes": written.size_bytes, "verified": True},
                    metadata={"action": "documents.write_file", "verified_persisted": True},
                )
                self._conversation_memory.add("assistant", message, {"action": "documents.write_file", "verified_persisted": True})
                self._memory.add("execution_result", {"success": True, "message": message, "output": result.output})
                self._presence_events.emit_state("completed", message=message, data={"action": "documents.write_file", "success": True})
                return result

            if cognitive_capability.capability == "tasks" and cognitive_capability.operation == "create":
                if not isinstance(cognitive_capability_result, Task):
                    raise TypeError("tasks.create did not return a persisted Task.")
                created = cognitive_capability_result
                message = f"Tarea creada y guardada: {created.title}. Prioridad: {created.priority}. Vencimiento: {created.due_at.isoformat() if created.due_at else 'sin fecha'}. ID: {created.id}."
                result = ExecutionResult(
                    success=True,
                    message=message,
                    output={"kind": "task", "operation": "created", "task": {
                        "id": created.id, "title": created.title, "description": created.description,
                        "status": created.status.value, "priority": created.priority,
                        "created_at": created.created_at.isoformat(), "due_at": created.due_at.isoformat() if created.due_at else None,
                    }},
                    metadata={"action": "tasks.create", "verified_persisted": True},
                )
                self._conversation_memory.add("assistant", message, {"action": "tasks.create", "verified_persisted": True})
                self._memory.add("execution_result", {"success": True, "message": message, "output": result.output})
                self._presence_events.emit_state("completed", message=message, data={"action": "tasks.create", "success": True})
                return result

            if cognitive_capability.capability == "tasks" and cognitive_capability.operation == "get":
                task = cognitive_capability_result
                if task is None:
                    message = "No encontré una tarea guardada con ese ID en el almacenamiento de NEXUS."
                    result = ExecutionResult(success=True, message=message,
                        output={"kind": "task", "operation": "get", "found": False},
                        metadata={"action": "tasks.get", "verified_from_store": True})
                else:
                    message = (f"Tarea encontrada en el almacenamiento: {task.title}. "
                        f"Prioridad: {task.priority}. Estado: {task.status.value}. "
                        f"Vencimiento: {task.due_at.isoformat() if task.due_at else 'sin fecha'}. ID: {task.id}.")
                    result = ExecutionResult(success=True, message=message,
                        output={"kind": "task", "operation": "get", "found": True,
                            "task": {"id": task.id, "title": task.title, "priority": task.priority,
                                "status": task.status.value, "due_at": task.due_at.isoformat() if task.due_at else None}},
                        metadata={"action": "tasks.get", "verified_from_store": True})
                self._conversation_memory.add("assistant", message, {"action": "tasks.get", "verified_from_store": True})
                return result

            if cognitive_capability.capability == "tasks" and cognitive_capability.operation == "list":
                tasks = cognitive_capability_result
                if not isinstance(tasks, tuple):
                    raise TypeError("tasks.list must return a tuple of persisted tasks")
                pending = [t for t in tasks if t.status.value in ("pending", "in_progress")]
                if pending:
                    message = "Tareas pendientes guardadas:\n" + "\n".join(
                        f"- {t.title} | prioridad: {t.priority} | vencimiento: {t.due_at.isoformat() if t.due_at else 'sin fecha'} | ID: {t.id}"
                        for t in pending
                    )
                else:
                    message = "No hay tareas pendientes guardadas."
                result = ExecutionResult(success=True, message=message,
                    output={"kind":"tasks", "operation":"list", "tasks":[{"id":t.id,"title":t.title,"priority":t.priority,"status":t.status.value} for t in pending]},
                    metadata={"action":"tasks.list", "verified_from_store":True})
                self._conversation_memory.add("assistant", message, {"action":"tasks.list", "verified_from_store":True})
                return result

            self._memory.add(
                "cognitive_capability_result",
                {
                    "operation": cognitive_capability.operation,
                    "result": cognitive_capability_result,
                },
            )

            cognitive_capability_summary = (
                self._cognitive_capability_router.summarize_operation_result(
                    result=cognitive_capability_result,
                    operation=(
                        f"{cognitive_capability.capability}."
                        f"{cognitive_capability.operation}"
                    ),
                )
            )

            memory_context = {
    **memory_context,
    "cognitive_capability_result": cognitive_capability_result,
    "cognitive_capability_summary": cognitive_capability_summary,
    "cognitive_evidence": {
    "operation": cognitive_capability_summary["operation"],
    "status": cognitive_capability_summary["status"],
    "has_results": cognitive_capability_summary["has_results"],
    "result_count": cognitive_capability_summary["result_count"],
},
}

        decision = self._decision_engine.decide(
            intent=intent,
            context=memory_context,
            capabilities=capabilities,
        )

        timings["decision"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "decision",
            {
                "decision_id": decision.decision_id,
                "selected_action": (
                    decision.selected_action
                ),
                "confidence": decision.confidence,
                "reason": decision.reason,
                "requires_execution": (
                    decision.requires_execution
                ),
                "alternatives": list(
                    decision.alternatives
                ),
                "metadata": dict(
                    decision.metadata
                ),
            },
        )

        # Las consultas processes.list ya fueron resueltas por la capability
        # cognitiva. El resultado es de solo lectura y debe cerrar aquí el ciclo,
        # sin intentar resolver processes.list como una Action del Runtime.
        if (
            cognitive_capability is not None
            and cognitive_capability.capability == "processes"
            and cognitive_capability.operation == "list"
        ):
            if not isinstance(cognitive_capability_result, tuple):
                raise TypeError(
                    "processes.list must return a tuple of context-visible processes"
                )

            processes = cognitive_capability_result
            process_items = []
            for process in processes:
                if not isinstance(process, Process):
                    raise TypeError(
                        "processes.list must return only Process instances"
                    )
                status = getattr(process.status, "value", process.status)
                process_items.append(
                    {
                        "id": process.id,
                        "name": process.name,
                        "description": process.description,
                        "status": status,
                    }
                )

            count = len(process_items)
            result = ExecutionResult(
                success=True,
                message=(
                    f"Consulta de procesos completada. Se encontraron {count} "
                    f"proceso(s) visible(s) en el contexto activo."
                ),
                output={
                    "operation": "processes.list",
                    "status": "found" if count else "empty",
                    "processes": process_items,
                    "total": count,
                },
                metadata={
                    "action": intent.action,
                    "original_text": text,
                    "read_only": True,
                    "context_scope": "active",
                    "cognitive_summary": cognitive_capability_summary,
                    "decision": {
                        "decision_id": decision.decision_id,
                        "selected_action": decision.selected_action,
                        "confidence": decision.confidence,
                        "reason": decision.reason,
                        "requires_execution": decision.requires_execution,
                    },
                },
            )

            response_text = self._response_formatter.format(result)
            result.message = response_text
            result.metadata = {
                **result.metadata,
                "response": response_text,
                "timings": {
                    **timings,
                    "total": time.perf_counter() - total_started_at,
                },
            }

            self._memory.add(
                "execution_result",
                {
                    "success": result.success,
                    "message": result.message,
                    "output": result.output,
                    "metadata": result.metadata,
                },
            )
            self._presence_events.emit_state(
                "completed",
                message="Consulta cognitiva de Processes completada.",
                data={
                    "action": intent.action,
                    "result_count": count,
                    "read_only": True,
                },
            )
            return result

        #
        # ---------------------------------------------------------
        # 6. INTENT DESCONOCIDO
        # ---------------------------------------------------------
        #


        if intent.action in {"system.unknown", "conversation.respond"}:
            # Las intenciones conversacionales reconocidas llegan directamente
            # a este circuito. Solo las intenciones desconocidas requieren
            # comprobar si el usuario intentó una operación no soportada.
            operational_request = (
                re.search(
                r"\b(cre[aá]r?|gener[aá]r?|guard[aá]r?|escrib[ií]r?|"
                r"envi[aá]r?|mand[aá]r?|public[aá]r?|compr[aá]r?|"
                r"reserv[aá]r?|elimin[aá]r?|borr[aá]r?|instal[aá]r?|"
                r"ejecut[aá]r?|abr[ií]r?|descarg[aá]r?)\b",
                text, re.IGNORECASE,
                )
                if intent.action == "system.unknown"
                else None
            )
            if operational_request:
                message = (
                    "No puedo ejecutar esa operación porque no tengo una herramienta "
                    "habilitada para realizarla. No hice ningún cambio ni guardé nada."
                )
                result = ExecutionResult(
                    success=False, message=message,
                    output={"kind": "unsupported_operation", "executed": False},
                    metadata={"action": "system.unsupported_operation", "original_text": text, "tools_enabled": False},
                )
                self._conversation_memory.add("assistant", message, {"action": "system.unsupported_operation", "executed": False})
                self._memory.add("execution_result", {"success": False, "message": message, "output": result.output})
                self._presence_events.emit_state("idle", message=message, data={"action": "system.unsupported_operation", "success": False})
                return result

            self._presence_events.emit_state(
                "conversing",
                message="NEXUS está preparando una respuesta conversacional.",
                data={"action": "conversation", "tools_enabled": False},
            )
            deterministic_output = (
                intent.action == "conversation.respond"
                and intent.parameters.get("conversation_kind") == "explicit_output"
            )
            conversation_provider_name = "deterministic" if deterministic_output else "ollama"
            history = self._conversation_memory.recent(limit=12)
            try:
                if self._conversation_provider is None:
                    raise RuntimeError("El proveedor conversacional no está configurado.")
                self._presence_events.emit_state(
                    "responding",
                    message="NEXUS está generando una respuesta.",
                    data={"provider": conversation_provider_name, "tools_enabled": False},
                )
                message = await self._conversation_provider.respond(
                    text=text,
                    context=memory_context,
                    history=history[:-1],
                )
                success = True
                provider_status = conversation_provider_name
            except Exception as exc:
                # No se ejecuta ninguna herramienta como fallback conversacional.
                provider_error = f"{type(exc).__name__}: {str(exc)}"[:900]
                message = (
                    "No pude generar la respuesta conversacional. "
                    f"Detalle: {provider_error} "
                    "No ejecuté ninguna acción."
                )
                success = False
                provider_status = "unavailable"
                self._presence_events.emit_state(
                    "error",
                    message="El proveedor conversacional no está disponible.",
                    data={"provider": conversation_provider_name, "error": provider_error},
                )

            self._conversation_memory.add("assistant", message, {"provider": provider_status})
            result = ExecutionResult(
                success=success,
                message=message,
                output={"kind": "conversation", "response": message},
                metadata={
                    "action": "conversation.respond",
                    "original_text": text,
                    "provider": provider_status,
                    "requires_execution": False,
                    "tools_enabled": False,
                    "provider_error": provider_error if not success else None,
                    "timings": {**timings, "total": time.perf_counter() - total_started_at},
                },
            )
            # Para una intención ya reconocida como conversacional, la decisión
            # registrada antes de este bloque ya es la definitiva. Solo el
            # fallback de system.unknown necesita reemplazar su decisión inicial.
            if intent.action == "system.unknown":
                self._memory.add("decision", {
                    "decision_id": "conversation-no-tools",
                    "selected_action": "conversation.respond",
                    "confidence": 1.0,
                    "reason": "Unknown intent routed to isolated conversation provider.",
                    "requires_execution": False,
                    "alternatives": [],
                    "metadata": {"kind": "conversation", "tools_enabled": False},
                })
            self._memory.add("execution_result", {
                "success": success, "message": message,
                "output": result.output, "metadata": result.metadata,
            })
            self._presence_events.emit_state(
                "completed" if success else "idle",
                message=message,
                data={"action": "conversation.respond", "success": success},
            )
            return result

        # Las consultas cognitivas de Rules y Processes ya fueron
        # resueltas por sus capabilities. No deben volver a Runtime.
        if (
            cognitive_capability is not None
            and cognitive_capability.capability in {"rules", "processes", "tasks"}
            and cognitive_capability.operation == "find_relevant"
            and (
                decision.is_executable
                or (
                    isinstance(cognitive_capability_summary, dict)
                    and cognitive_capability_summary.get("status") == "empty"
                )
            )
        ):
            capability_name = cognitive_capability.capability
            operation = f"{capability_name}.find_relevant"
            collection_name = capability_name

            items = getattr(
                cognitive_capability_result,
                collection_name,
                (),
            )

            item_items = []
            for item in items:
                item_status = getattr(item, "status", None)
                if hasattr(item_status, "value"):
                    item_status = item_status.value
                elif item_status is not None:
                    item_status = str(item_status)

                item_data = {
                    "id": getattr(item, "id", None),
                    "description": getattr(item, "description", None),
                    "status": item_status,
                }
                item_name = getattr(item, "name", None)
                item_title = getattr(item, "title", None)
                if item_name is not None:
                    item_data["name"] = item_name
                if item_title is not None:
                    item_data["title"] = item_title
                item_items.append(item_data)

            result = ExecutionResult(
                success=True,
                message=f"Consulta cognitiva de {capability_name.title()} completada.",
                output={
                    "operation": operation,
                    "status": "found" if item_items else "empty",
                    collection_name: item_items,
                    "total": len(item_items),
                },
                metadata={
                    "action": intent.action,
                    "original_text": text,
                    "cognitive_summary": cognitive_capability_summary,
                    "decision": {
                        "decision_id": decision.decision_id,
                        "selected_action": decision.selected_action,
                        "confidence": decision.confidence,
                        "reason": decision.reason,
                        "requires_execution": decision.requires_execution,
                    },
                },
            )

            response_text = self._response_formatter.format(result)
            total_time = time.perf_counter() - total_started_at

            result.metadata = {
                **result.metadata,
                "response": response_text,
                "timings": {
                    **timings,
                    "total": total_time,
                },
            }

            self._memory.add(
                "execution_result",
                {
                    "success": result.success,
                    "message": result.message,
                    "output": result.output,
                    "metadata": result.metadata,
                },
            )

            self._presence_events.emit_state(
                "completed",
                message=result.message,
                data={
                    "action": intent.action,
                    "result_count": len(item_items),
                },
            )

            return result


        # Las consultas cognitivas de Documents ya fueron resueltas
        # por la capability. No deben volver a ejecutarse en Runtime.
        if (
            cognitive_capability is not None
            and cognitive_capability.capability == "documents"
            and cognitive_capability.operation == "find_relevant"
            and (
                decision.is_executable
                or (
                    isinstance(cognitive_capability_summary, dict)
                    and cognitive_capability_summary.get("status") == "empty"
                )
            )
        ):
            query_result = getattr(
                cognitive_capability_result,
                "query",
                None,
            )
            documents = getattr(
                cognitive_capability_result,
                "documents",
                (),
            )

            document_items = [
                {
                    "name": getattr(document, "name", None),
                    "mime_type": getattr(document, "mime_type", None),
                    "description": getattr(document, "description", None),
                    "source": getattr(document, "source", None),
                }
                for document in documents
            ]

            result = ExecutionResult(
                success=True,
                message="Consulta cognitiva de Documents completada.",
                output={
                    "operation": "documents.find_relevant",
                    "status": (
                        "found" if document_items else "empty"
                    ),
                    "documents": document_items,
                    "total": getattr(
                        query_result,
                        "total",
                        len(document_items),
                    ),
                    "offset": getattr(query_result, "offset", 0),
                    "limit": getattr(query_result, "limit", None),
                    "has_more": getattr(
                        query_result,
                        "has_more",
                        False,
                    ),
                },
                metadata={
                    "action": intent.action,
                    "original_text": text,
                    "cognitive_summary": cognitive_capability_summary,
                    "decision": {
                        "decision_id": decision.decision_id,
                        "selected_action": decision.selected_action,
                        "confidence": decision.confidence,
                        "reason": decision.reason,
                        "requires_execution": decision.requires_execution,
                    },
                },
            )

            response_text = self._response_formatter.format(result)
            total_time = time.perf_counter() - total_started_at

            result.metadata = {
                **result.metadata,
                "response": response_text,
                "timings": {
                    **timings,
                    "total": total_time,
                },
            }

            self._memory.add(
                "execution_result",
                {
                    "success": result.success,
                    "message": result.message,
                    "output": result.output,
                    "metadata": result.metadata,
                },
            )

            self._presence_events.emit_state(
                "completed",
                message="Consulta cognitiva de Documents completada.",
                data={
                    "action": intent.action,
                    "result_count": len(document_items),
                },
            )

            return result



        #
        # ---------------------------------------------------------
        # 7. DECISION BLOCK
        # ---------------------------------------------------------
        #

        if not decision.is_executable:

            result = ExecutionResult(
                success=False,
                message=(
                    "NEXUS decidió no ejecutar "
                    "la acción solicitada."
                ),
                output={},
                metadata={
                    "action": intent.action,
                    "original_text": text,
                    "decision": {
                        "decision_id": (
                            decision.decision_id
                        ),
                        "selected_action": (
                            decision.selected_action
                        ),
                        "confidence": (
                            decision.confidence
                        ),
                        "reason": decision.reason,
                        "requires_execution": (
                            decision.requires_execution
                        ),
                        "alternatives": list(
                            decision.alternatives
                        ),
                    },
                    "timings": {
                        **timings,
                        "total": (
                            time.perf_counter()
                            - total_started_at
                        ),
                    },
                },
            )

            result.metadata = {
                **result.metadata,
                "response": (
                    self._response_formatter.format(
                        result
                    )
                ),
            }

            self._memory.add(
                "execution_result",
                {
                    "success": result.success,
                    "message": result.message,
                    "output": result.output,
                    "metadata": result.metadata,
                },
            )

            self._presence_events.emit_state(
                "needs_confirmation",
                message="NEXUS decidió no ejecutar la acción.",
                data={
                    "action": intent.action,
                    "decision": decision.reason,
                },
            )

            return result

        if is_cognitive_mutation and cognitive_capability is not None:
            return self._propose_cognitive_mutation(cognitive_capability)

        #
        # ---------------------------------------------------------
        # 8. OBJECTIVE
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        objective = (
            self._objective_factory.create(
                intent
            )
        )

        timings["objective"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "objective",
            objective.model_dump(),
        )

        #
        # ---------------------------------------------------------
        # 9. PLAN
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        plan = self._planner.create_plan(
            objective,
            intent,
        )

        timings["planner"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "plan",
            plan.model_dump(),
        )

        #
        # ---------------------------------------------------------
        # 10. EXECUTION CONTEXT
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        # La identidad de seguridad se configura explícitamente en el
        # bootstrap. El perfil cognitivo del usuario aporta contexto, pero
        # no reemplaza al actor autorizado de esta instalación local.
        actor_id = self._default_actor_id
        actor_type = self._default_actor_type

        # Compatibilidad con instancias Engine construidas fuera del
        # bootstrap que todavía no reciben una identidad predeterminada.
        if not actor_id or not actor_type:
            user = getattr(self._assistant_context, "user", None)
            profile_actor_id = getattr(user, "id", None)
            if isinstance(profile_actor_id, str) and profile_actor_id.strip():
                actor_id = profile_actor_id.strip()
                actor_type = "user"

        execution_context = ExecutionContext(
            objective=objective,
            plan=plan,
            request_text=text,
            actor_id=actor_id,
            actor_type=actor_type,
        )

        timings["execution_context"] = (
            time.perf_counter()
            - stage_started_at
        )

        #
        # ---------------------------------------------------------
        # 11. RUNTIME
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        self._presence_events.emit_state(
            "executing",
            message="NEXUS está ejecutando la acción.",
            data={
                "action": intent.action,
            },
        )

        result = await self._runtime.execute(
            execution_context
        )

        timings["runtime"] = (
            time.perf_counter()
            - stage_started_at
        )

        #
        # ---------------------------------------------------------
        # 12. VERIFICATION
        # ---------------------------------------------------------
        #

        stage_started_at = time.perf_counter()

        self._presence_events.emit_state(
            "verifying",
            message="NEXUS está verificando el resultado.",
            data={
                "action": intent.action,
            },
        )

        verification = self._verifier.verify(
            objective=objective,
            plan=plan,
            result=result,
        )

        timings["verification"] = (
            time.perf_counter()
            - stage_started_at
        )

        self._memory.add(
            "verification",
            {
                "verified": verification.verified,
                "confidence": (
                    verification.confidence
                ),
                "reason": verification.reason,
                "evidence": list(
                    verification.evidence
                ),
                "metadata": dict(
                    verification.metadata
                ),
            },
        )

        #
        # ---------------------------------------------------------
        # 13. ESTADO FINAL DEL OBJECTIVE
        # ---------------------------------------------------------
        #

        self._memory.add(
            "objective",
            objective.model_dump(),
        )

        #
        # ---------------------------------------------------------
        # 14. ESTADO FINAL DEL PLAN
        # ---------------------------------------------------------
        #

        self._memory.add(
            "plan_final",
            plan.model_dump(),
        )

        #
        # ---------------------------------------------------------
        # 15. RESPONSE + EXECUTION RESULT
        # ---------------------------------------------------------
        #

        total_time = (
            time.perf_counter()
            - total_started_at
        )

        timings["total"] = total_time

        result.metadata = {
            **result.metadata,
            "decision": {
                "decision_id": (
                    decision.decision_id
                ),
                "selected_action": (
                    decision.selected_action
                ),
                "confidence": decision.confidence,
                "reason": decision.reason,
                "requires_execution": (
                    decision.requires_execution
                ),
                "alternatives": list(
                    decision.alternatives
                ),
            },
            "verification": {
                "verified": (
                    verification.verified
                ),
                "confidence": (
                    verification.confidence
                ),
                "reason": verification.reason,
                "evidence": list(
                    verification.evidence
                ),
                "metadata": dict(
                    verification.metadata
                ),
            },
        }

        response_text = (
            self._response_formatter.format(
                result
            )
        )

        result.metadata = {
            **result.metadata,
            "response": response_text,
            "timings": timings,
        }

        self._memory.add(
            "execution_result",
            {
                "success": result.success,
                "message": result.message,
                "output": result.output,
                "artifacts": result.artifacts,
                "metadata": result.metadata,
                "execution_time": result.execution_time,
            },
        )

        #
        # ---------------------------------------------------------
        # 16. MEMORIA EPISÓDICA
        # ---------------------------------------------------------
        #
        # Solamente registramos acciones externas
        # exitosas Y verificadas.
        #
        # Esto es importante:
        #
        # ejecución exitosa
        #        ≠
        # objetivo confirmado
        #
        # El episodio pasa a memoria solamente cuando
        # existe evidencia suficiente para considerar
        # alcanzado el objetivo.
        #

        action = (
            self._runtime.action_registry.get(
                intent.action
            )
        )

        if (
            action is not None
            and not action.internal
            and result.success
            and verification.verified
        ):

            episode = Episode(
                action=intent.action,
                parameters=intent.parameters.copy(),
                original_text=text,
                success=True,
                output=result.output,
            )

            self._episode_memory.add(
                episode
            )

            #
            # -----------------------------------------------------
            # APRENDIZAJE SEMÁNTICO
            # -----------------------------------------------------
            #
            # Solamente aprendemos de experiencias
            # externas exitosas y verificadas.
            #

            self._semantic_knowledge_extractor.extract(
                episode
            )

        #
        # ---------------------------------------------------------
        # 17. ERROR
        # ---------------------------------------------------------
        #

        if not result.success:

            self._memory.add(
                "error",
                {
                    "message": result.message,
                    "action": intent.action,
                    "original_text": text,
                },
            )

        #
        # ---------------------------------------------------------
        # 18. VERIFICACIÓN FALLIDA
        # ---------------------------------------------------------
        #

        elif not verification.verified:

            self._memory.add(
                "verification_failure",
                {
                    "action": intent.action,
                    "original_text": text,
                    "reason": verification.reason,
                    "confidence": (
                        verification.confidence
                    ),
                    "evidence": list(
                        verification.evidence
                    ),
                },
            )

        if result.success and verification.verified:
            self._presence_events.emit_state(
                "completed",
                message="NEXUS completó y verificó la acción.",
                data={
                    "action": intent.action,
                    "verification_confidence": (
                        verification.confidence
                    ),
                },
            )
        else:
            self._presence_events.emit_state(
                "failed",
                message="NEXUS no pudo completar y verificar la acción.",
                data={
                    "action": intent.action,
                    "verification_confidence": (
                        verification.confidence
                    ),
                },
            )

        self._conversation_memory.add(
            "assistant",
            result.message,
            {"provider": "runtime", "action": intent.action, "success": result.success},
        )

        return result
