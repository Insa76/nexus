from memory.episode import Episode
from bootstrap.bootstrap import build_engine
from context import ContextStore, OrganizationProfile, ProjectContext, UserProfile


def _close_engine(engine):
    stores = [
        engine.episode_memory,
        engine.conversation_memory,
        engine.semantic_memory,
        engine.runtime.execution_store,
        engine.context_store,
        engine.task_store,
        engine.process_store,
        engine.rule_store,
        engine.document_services.document_store,
        engine.document_services.artifact_store,
        engine.document_services.content_store,
        engine.document_services.ingestion_record_store,
        engine.document_services.content_version_store,
        engine.document_services.knowledge_record_store,
    ]
    for store in stores:
        close = getattr(store, "close", None)
        if callable(close):
            close()


def test_bootstrap_configures_persistent_episodic_memory(tmp_path, monkeypatch):
    assistant_db = tmp_path / "assistant.db"
    monkeypatch.setenv("NEXUS_ASSISTANT_DB_PATH", str(assistant_db))
    monkeypatch.setenv("NEXUS_SECURITY_DB_PATH", str(tmp_path / "security.db"))
    monkeypatch.setenv("NEXUS_EXECUTIONS_DB_PATH", str(tmp_path / "executions.db"))
    monkeypatch.setenv("NEXUS_SEMANTIC_MEMORY_DB_PATH", str(tmp_path / "semantic.db"))

    first = build_engine()
    assert first.episode_memory.is_persistent is True
    first.episode_memory.add(
        Episode(
            action="system.open_app",
            original_text="Abrí Notepad",
            output={"application": "Notepad"},
        )
    )
    assert first.episode_memory.count() == 1
    first.conversation_memory.add("user", "Retomar proyecto NEXUS")
    first.conversation_memory.add("assistant", "Contexto guardado.")
    _close_engine(first)

    second = build_engine()
    try:
        assert second.episode_memory.count() == 1
        assert second.episode_memory.last().original_text == "Abrí Notepad"
        assert second.conversation_memory.recent()[-1]["content"] == "Contexto guardado."
    finally:
        _close_engine(second)


def test_bootstrap_restores_persisted_active_context_and_project(tmp_path, monkeypatch):
    assistant_db = tmp_path / "assistant.db"
    monkeypatch.setenv("NEXUS_ASSISTANT_DB_PATH", str(assistant_db))
    monkeypatch.setenv("NEXUS_SECURITY_DB_PATH", str(tmp_path / "security.db"))
    monkeypatch.setenv("NEXUS_EXECUTIONS_DB_PATH", str(tmp_path / "executions.db"))
    monkeypatch.setenv("NEXUS_SEMANTIC_MEMORY_DB_PATH", str(tmp_path / "semantic.db"))

    store = ContextStore(assistant_db)
    organization = OrganizationProfile.create("NEXUS")
    user = UserProfile.create("Operador", organization_id=organization.id)
    project = ProjectContext.create("Proyecto persistido", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(
        user_id=user.id,
        organization_id=organization.id,
        project_id=project.id,
    )
    store.close()

    engine = build_engine()
    try:
        restored = engine.assistant_context
        assert restored.user is not None
        assert restored.user.id == user.id
        assert restored.organization is not None
        assert restored.organization.id == organization.id
        assert restored.metadata["active_project_id"] == project.id
        assert [item.id for item in restored.projects] == [project.id]
        assert engine._context_builder._assistant_context is restored
    finally:
        _close_engine(engine)
