from __future__ import annotations

import os
from pathlib import Path

from core.kernel import Kernel

from engine.engine import Engine
from memory.semantic_memory import SemanticMemory

from runtime.runtime import Runtime
from runtime.executor import Executor
from runtime.execution_store import SQLiteExecutionStore

from actions.registry import ActionRegistry
from actions.manager import ActionManager

from security import (
    ActionAuthorization,
    ActionPolicy,
    ActionPolicyStore,
    Actor,
    ActorRoleAssignment,
    AssignmentStore,
    AuthorizationService,
    Permission,
    PermissionAction,
    Role,
)

from security.sqlite_security_store import SQLiteSecurityStore
from security.sqlite_stores import (
    SQLiteAssignmentStore,
    SQLiteRoleStore,
)

from actions.open_app import OpenAppAction
from actions.open_file import OpenFileAction
from actions.set_volume import SetVolumeAction
from actions.get_volume import GetVolumeAction
from actions.get_time import GetTimeAction
from actions.mute import MuteAction
from actions.unmute import UnmuteAction
from actions.close_app import CloseAppAction
from actions.process_list import ProcessListAction
from actions.screen_capture import ScreenCaptureAction
from actions.get_volume_history import GetVolumeHistoryAction
from actions.restore_previous_volume import RestorePreviousVolumeAction
from actions.restore_previous_mute import RestorePreviousMuteAction
from actions.get_mute import GetMuteAction
from actions.get_recent_episodes import GetRecentEpisodesAction
from actions.get_last_episode import GetLastEpisodeAction
from actions.get_previous_episode import GetPreviousEpisodeAction
from actions.inspect_capture import InspectCaptureAction
from actions.inspect_screen import InspectScreenAction
from actions.query_episode import QueryEpisodeAction

from providers.provider_manager import ProviderManager
from providers.local_provider import LocalProvider
from providers.tool_registry import ToolRegistry

from planner.intent_recognizer import IntentRecognizer
from planner.rule_intent_provider import RuleIntentProvider
from planner.ollama_intent_provider import OllamaIntentProvider
from planner.conversation_provider import ConversationProvider
from planner.hybrid_intent_provider import HybridIntentProvider

from memory import WorkingMemory
from memory.conversation_memory import ConversationMemory
from memory.state_history import StateHistory
from memory.episode_memory import EpisodeMemory

from context import (
    AssistantContext,
    AssistantSession,
    AssistantSessionManager,
    ContextStore,
)

from documents import (
    DocumentCapability,
    DocumentCognitiveAccess,
    DocumentServices,
    build_document_services as compose_document_services,
)

from processes.capability import ProcessCapability
from processes.cognitive import ProcessCognitiveAccess
from processes.resolver import ProcessResolver
from processes.store import ProcessStore

from tasks.store import TaskStore
from tasks.resolver import TaskResolver
from tasks.capability import TaskCapability
from tasks.cognitive import TaskCognitiveAccess

from rules.capability import RuleCapability
from rules.cognitive import RuleCognitiveAccess
from rules.resolver import RuleResolver
from rules.store import RuleStore

from bootstrap.assistant_services import (
    AssistantServices,
    build_assistant_services,
)

from bootstrap.assistant_services_lifecycle import (
    AssistantServicesLifecycle,
)

from engine.cognitive_capabilities import CognitiveCapabilityRouter


def build_document_services(db_path: str | Path | None = None) -> DocumentServices:
    """
    Construye el subsistema Documents de NEXUS.

    Documents mantiene sus propias dependencias y no conoce
    Runtime, Engine ni Scheduler.
    """
    return compose_document_services(db_path=db_path)


def build_engine(
    assistant_context: AssistantContext | None = None,
    assistant_session: AssistantSession | None = None,
) -> Engine:
    """
    Construye y configura completamente NEXUS.

    El AssistantContext es opcional para mantener compatibilidad
    con el arranque actual de NEXUS.
    """

    # La identidad de seguridad de esta instalación local
    # es independiente del perfil cognitivo del asistente.
    #
    # El contexto puede describir al usuario, organización
    # y proyectos, pero no concede permisos por sí mismo.
    # Las acciones siguen autorizándose mediante el actor
    # local registrado en SQLite.

    local_console_actor = Actor.system(
        "local-console",
        name="NEXUS Local Console",
    )

    security_actor = local_console_actor

    assistant_db_path = os.environ.get(
        "NEXUS_ASSISTANT_DB_PATH",
        str(Path.home() / ".nexus" / "assistant.db"),
    )

    #
    # Working Memory
    #

    memory = WorkingMemory()

    episode_memory = EpisodeMemory(
        memory,
        db_path=assistant_db_path,
    )

    #
    # State History
    #

    state_history = StateHistory(memory)

    #
    # Kernel
    #

    kernel = Kernel()

    #
    # Runtime
    #

    runtime = Runtime(kernel=kernel)

    execution_db_path = os.environ.get(
        "NEXUS_EXECUTIONS_DB_PATH",
        str(Path.home() / ".nexus" / "executions.db"),
    )

    runtime.execution_store = SQLiteExecutionStore(execution_db_path)

    # No se reejecutan automáticamente las acciones interrumpidas.
    runtime.execution_store.recover_interrupted()

    #
    # Provider Manager
    #

    provider_manager = ProviderManager()
    provider_manager.register(LocalProvider())

    #
    # Action Registry
    #

    registry = ActionRegistry()

    #
    # Applications
    #

    registry.register(OpenAppAction(provider_manager))
    registry.register(OpenFileAction(provider_manager))
    registry.register(CloseAppAction())
    registry.register(ProcessListAction(provider_manager))
    registry.register(ScreenCaptureAction(provider_manager))
    registry.register(InspectScreenAction())
    registry.register(InspectCaptureAction())
    registry.register(GetTimeAction())

    #
    # Episodic Memory
    #

    registry.register(
        QueryEpisodeAction(episode_memory)
    )

    #
    # Volume
    #

    registry.register(SetVolumeAction(provider_manager))
    registry.register(GetVolumeAction(provider_manager))
    registry.register(GetVolumeHistoryAction(state_history))
    registry.register(GetRecentEpisodesAction(episode_memory))
    registry.register(GetPreviousEpisodeAction(episode_memory))
    registry.register(GetLastEpisodeAction(episode_memory))

    registry.register(
        RestorePreviousVolumeAction(
            provider_manager,
            state_history,
        )
    )

    #
    # Mute / Unmute
    #

    registry.register(MuteAction(provider_manager))
    registry.register(UnmuteAction(provider_manager))
    registry.register(GetMuteAction(provider_manager))

    registry.register(
        RestorePreviousMuteAction(
            provider_manager,
            state_history,
        )
    )

    #
    # Security: permisos de ejecución.
    #

    # Las operaciones cognitivas no son Actions registradas en el Runtime,
    # pero también deben tener permisos explícitos en el mismo servicio.
    cognitive_action_names = (
        "documents.find_relevant", "documents.write_file",
        "processes.find_relevant", "processes.get", "processes.list",
        "processes.create", "processes.update", "processes.transition",
        "rules.find_relevant", "rules.get", "rules.list",
        "rules.create", "rules.update", "rules.set_status",
        "tasks.create", "tasks.find_relevant", "tasks.get", "tasks.list",
        "tasks.update", "tasks.transition",
    )
    action_names = tuple(dict.fromkeys((*registry.list(), *cognitive_action_names)))

    permissions = frozenset(
        Permission(
            resource=action_name,
            action=PermissionAction.EXECUTE,
        )
        for action_name in action_names
    )

    local_role = Role(
        id="local_operator",
        name="Local Operator",
        permissions=permissions,
    )

    security_db_path = os.environ.get(
        "NEXUS_SECURITY_DB_PATH",
        str(Path.home() / ".nexus" / "security.db"),
    )

    security_database = SQLiteSecurityStore(security_db_path)
    role_store = SQLiteRoleStore(security_database)
    assignment_store = SQLiteAssignmentStore(security_database)

    stored_role = role_store.get(local_role.id)

    if stored_role is None:
        role_store.add(local_role)
    elif stored_role != local_role:
        role_store.update(local_role)

    persisted_local_role = role_store.get(local_role.id)

    if persisted_local_role is None:
        raise RuntimeError(
            "No se pudo recuperar el rol local desde SQLite."
        )

    assignment_store.add(
        ActorRoleAssignment(
            actor=local_console_actor,
            role=persisted_local_role,
        )
    )

    policy_store = ActionPolicyStore()

    for action_name in action_names:
        policy_store.register(
            ActionPolicy(
                action_name=action_name,
                permission=Permission(
                    resource=action_name,
                    action=PermissionAction.EXECUTE,
                ),
            )
        )

    authorization_service = AuthorizationService(assignment_store)

    action_authorization = ActionAuthorization(
        policy_store=policy_store,
        authorization=authorization_service,
    )

    manager = ActionManager(
        registry,
        action_authorization=action_authorization,
    )

    runtime.configure_actions(registry, manager)

    #
    # Tool Registry
    #

    tool_registry = ToolRegistry()

    tool_registry.register_many(provider_manager.tools())
    tool_registry.register_many(registry.describe())

    runtime.tool_registry = tool_registry

    #
    # Intent Providers
    #

    rule_provider = RuleIntentProvider(IntentRecognizer())

    ollama_host = os.environ.get(
        "OLLAMA_HOST",
        "http://127.0.0.1:11434",
    )

    intent_model = os.environ.get(
        "NEXUS_OLLAMA_INTENT_MODEL",
        "llama3:latest",
    )

    conversation_model = os.environ.get(
        "NEXUS_OLLAMA_CONVERSATION_MODEL",
        "llama3:latest",
    )

    ollama_provider = OllamaIntentProvider(
        model=intent_model,
        host=ollama_host,
    )

    conversation_provider = ConversationProvider(
        model=conversation_model,
        host=ollama_host,
        timeout=float(
            os.environ.get(
                "NEXUS_OLLAMA_CONVERSATION_TIMEOUT",
                "120",
            )
        ),
        keep_alive=os.environ.get(
            "NEXUS_OLLAMA_CONVERSATION_KEEP_ALIVE",
            "20m",
        ),
        num_ctx=int(
            os.environ.get(
                "NEXUS_OLLAMA_CONVERSATION_NUM_CTX",
                "3072",
            )
        ),
        num_predict=int(
            os.environ.get(
                "NEXUS_OLLAMA_CONVERSATION_NUM_PREDICT",
                "256",
            )
        ),
    )

    conversation_memory = ConversationMemory(
        db_path=assistant_db_path,
        max_turns=int(
            os.environ.get(
                "NEXUS_CONVERSATION_MAX_TURNS",
                "24",
            )
        ),
    )

    intent_provider = HybridIntentProvider(
        rule_provider=rule_provider,
        ollama_provider=ollama_provider,
    )

    #
    # Executor
    #

    executor = Executor(runtime)
    runtime.configure_executor(executor)

    session_manager = AssistantSessionManager()

    if assistant_session is not None:
        active_session = assistant_session

    elif assistant_context is not None:
        active_session = session_manager.start(assistant_context)

    else:
        active_session = None

    if active_session is not None:
        assistant_context = active_session.context

    #
    # Documents Capability
    #

    context_store = ContextStore(assistant_db_path)

    # When no context is explicitly injected, restore the last persisted
    # selection before constructing Engine and ContextBuilder. The REST
    # ContextStore alone is not enough: cognitive capabilities and API scope
    # read Engine.assistant_context from memory.
    if assistant_context is None and assistant_session is None:
        active_selection = context_store.get_active_context()
        if active_selection is not None:
            stored_user_id, stored_organization_id = active_selection

            original_user_id = stored_user_id
            original_organization_id = stored_organization_id

            if (
                stored_user_id is not None
                and context_store.get_user(stored_user_id) is None
            ):
                stored_user_id = None

            if (
                stored_organization_id is not None
                and context_store.get_organization(stored_organization_id) is None
            ):
                # Do not silently fall back to the user's default organization:
                # that could activate a different scope after a stale selection.
                stored_organization_id = None
                stored_user_id = None

            active_project_id = context_store.get_active_project_id()
            if active_project_id is not None:
                active_project = context_store.get_project(active_project_id)
                if (
                    active_project is None
                    or active_project.organization_id != stored_organization_id
                ):
                    # Fail closed when the persisted project selection is stale.
                    active_project_id = None

            if (
                stored_user_id != original_user_id
                or stored_organization_id != original_organization_id
                or active_project_id != context_store.get_active_project_id()
            ):
                context_store.set_active_context(
                    user_id=stored_user_id,
                    organization_id=stored_organization_id,
                    project_id=active_project_id,
                )

            assistant_context = context_store.build_context(
                user_id=stored_user_id,
                organization_id=stored_organization_id,
                project_id=active_project_id,
            )

    task_store = TaskStore(assistant_db_path)
    task_resolver = TaskResolver(task_store)

    task_capability = TaskCapability(
        store=task_store,
        resolver=task_resolver,
    )

    task_cognitive_access = TaskCognitiveAccess(
        task_capability,
        profile_mode=os.environ.get("NEXUS_PROFILE_MODE", "local_single_user"),
    )
    document_services = build_document_services(assistant_db_path)

    # Restore the last explicitly selected Assistant Context.
    if active_session is None and assistant_context is None:
        saved_selection = context_store.get_active_context()

        if saved_selection is not None:
            saved_user_id, saved_organization_id = saved_selection

            assistant_context = context_store.build_context(
                user_id=saved_user_id,
                organization_id=saved_organization_id,
                project_id=context_store.get_active_project_id(),
            )

    document_capability = DocumentCapability(
        context_access=document_services.context_access,
    )

    document_cognitive_access = DocumentCognitiveAccess(
        document_capability
    )

    #
    # Processes Capability
    #

    process_store = ProcessStore(assistant_db_path)

    process_resolver = ProcessResolver(process_store)

    process_capability = ProcessCapability(
        store=process_store,
        resolver=process_resolver,
    )

    process_cognitive_access = ProcessCognitiveAccess(
        process_capability,
    )

    #
    # Rules Capability
    #

    rule_store = RuleStore(assistant_db_path)

    rule_resolver = RuleResolver(rule_store)

    rule_capability = RuleCapability(
        store=rule_store,
        resolver=rule_resolver,
    )

    rule_cognitive_access = RuleCognitiveAccess(
        rule_capability
    )

    #
    # Cognitive Capability Router
    #

    cognitive_capability_router = CognitiveCapabilityRouter(
        document_access=document_cognitive_access,
        process_access=process_cognitive_access,
        rule_access=rule_cognitive_access,
        task_access=task_cognitive_access,
        authorization=authorization_service,
        actor=local_console_actor,
    )

    #
    # Engine
    #

    semantic_memory_db_path = os.environ.get(
        "NEXUS_SEMANTIC_MEMORY_DB_PATH",
        str(Path.home() / ".nexus" / "semantic_memory.db"),
    )

    semantic_memory = SemanticMemory(
        db_path=semantic_memory_db_path
    )

    engine = Engine(
        runtime,
        intent_provider=intent_provider,
        semantic_memory=semantic_memory,
        memory=memory,
        episode_memory=episode_memory,
        conversation_provider=conversation_provider,
        conversation_memory=conversation_memory,
        assistant_context=assistant_context,
        document_capability=document_capability,
        document_cognitive_access=document_cognitive_access,
        cognitive_capability_router=cognitive_capability_router,
        process_capability=process_capability,
        process_cognitive_access=process_cognitive_access,
        rule_capability=rule_capability,
        rule_cognitive_access=rule_cognitive_access,
        task_capability=task_capability,
        task_cognitive_access=task_cognitive_access,
        default_actor_id=security_actor.id,
        default_actor_type=security_actor.actor_type.value,
    )

    # Assistant Layer repositories are exposed to the local API boundary;
    # Engine capabilities continue to use their existing service contracts.
    engine.context_store = context_store
    engine.task_store = task_store
    engine.document_services = document_services
    engine.process_store = process_store
    engine.rule_store = rule_store

    return engine


def build_assistant_runtime(
    assistant_context: AssistantContext | None = None,
    assistant_session: AssistantSession | None = None,
) -> tuple[
    Engine,
    AssistantServices,
    AssistantServicesLifecycle,
]:
    """
    Construye el Engine cognitivo, los servicios del Assistant Layer
    y su lifecycle.

    El Engine, los servicios y su ciclo de vida mantienen
    responsabilidades separadas.
    """

    engine = build_engine(
        assistant_context=assistant_context,
        assistant_session=assistant_session,
    )

    services = build_assistant_services()

    lifecycle = AssistantServicesLifecycle(services)

    return engine, services, lifecycle


def _print_result(result) -> None:
    """
    Presenta el resultado de una ejecución
    de NEXUS de forma legible.
    """

    if result.success:
        print("NEXUS >", end=" ")

        response = (
            result.metadata.get("response")
            if isinstance(result.metadata, dict)
            else None
        )

        if response:
            print(response)
        elif result.message and result.message != "Execution completed successfully.":
            print(result.message)
        elif result.output:
            print(result.output)
        else:
            print("Listo.")

        return

    print(f"NEXUS > {result.message}")


async def _interactive_loop(
    engine: Engine,
) -> None:
    """
    Loop interactivo persistente de NEXUS.

    El Engine y el event loop permanecen vivos
    durante toda la sesión.
    """

    print()
    print("Escribí una instrucción.")
    print("Escribí 'salir' para cerrar NEXUS.")
    print()

    while True:
        try:
            text = input("Usuario > ").strip()

        except (
            EOFError,
            KeyboardInterrupt,
        ):
            print()
            break

        if not text:
            continue

        if text.lower() in {
            "salir",
            "exit",
            "quit",
        }:
            break

        try:
            result = await engine.execute(text)
            _print_result(result)

        except Exception as exc:
            print(f"NEXUS > Error interno: {exc}")

        print()


async def _main_async() -> None:
    """
    Inicializa NEXUS, mantiene una sesión interactiva
    persistente y gestiona el ciclo de vida de sus servicios.
    """

    print()
    print("=" * 50)
    print("          NEXUS Cognitive OS")
    print("=" * 50)
    print()

    engine, services, lifecycle = build_assistant_runtime()

    print("✓ Kernel")
    print("✓ Runtime")
    print("✓ Providers")
    print("✓ Actions")
    print("✓ Intent Providers")
    print("✓ Executor")
    print("✓ Engine")
    print("✓ Reminder Store")
    print("✓ Reminder Scheduler")
    print()

    try:
        await lifecycle.start()

        print("=" * 50)
        print("NEXUS READY")
        print("=" * 50)

        await _interactive_loop(engine)

    finally:
        await lifecycle.stop()

        close_semantic_memory = getattr(
            engine.semantic_memory,
            "close",
            None,
        )

        if callable(close_semantic_memory):
            close_semantic_memory()

        close_episode_memory = getattr(
            engine.episode_memory,
            "close",
            None,
        )

        if callable(close_episode_memory):
            close_episode_memory()

        close_conversation_memory = getattr(
            engine.conversation_memory,
            "close",
            None,
        )

        if callable(close_conversation_memory):
            close_conversation_memory()

        print()
        print("NEXUS detenido.")


def main() -> None:
    """
    Punto de entrada de NEXUS.
    """

    import asyncio

    asyncio.run(_main_async())