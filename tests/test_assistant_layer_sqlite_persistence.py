from pathlib import Path

from context import ContextStore, OrganizationProfile, ProjectContext, UserProfile
from documents import Document, DocumentStore
from processes.models import Process
from processes.store import ProcessStore
from rules.models import Rule
from rules.store import RuleStore
from tasks import Task, TaskStore


def test_context_profiles_survive_store_reopen(tmp_path: Path) -> None:
    database = tmp_path / "assistant.db"
    organization = OrganizationProfile.create("Acme")
    user = UserProfile.create("Ana", organization_id=organization.id)
    project = ProjectContext.create("Proyecto", organization.id)

    store = ContextStore(database)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.close()

    reopened = ContextStore(database)
    assert reopened.get_organization(organization.id) == organization
    assert reopened.get_user(user.id) == user
    assert reopened.get_project(project.id) == project
    assert reopened.build_context(user_id=user.id).projects == (project,)
    reopened.close()


def test_tasks_processes_rules_and_documents_survive_reopen(tmp_path: Path) -> None:
    database = tmp_path / "assistant.db"
    task = Task.create("Preparar reunión")
    process = Process.create("Alta de cliente")
    rule = Rule.create("Aprobación requerida")
    document = Document.create("guia.txt", "text/plain", "manual")

    stores = [TaskStore(database), ProcessStore(database), RuleStore(database), DocumentStore(database)]
    stores[0].add(task)
    stores[1].add(process)
    stores[2].add(rule)
    stores[3].add(document)
    for store in stores:
        store.close()

    reopened = [TaskStore(database), ProcessStore(database), RuleStore(database), DocumentStore(database)]
    assert reopened[0].get(task.id) == task
    assert reopened[1].get(process.id) == process
    assert reopened[2].get(rule.id) == rule
    assert reopened[3].get(document.id) == document
    for store in reopened:
        store.close()


def test_active_context_selection_survives_store_reopen(tmp_path: Path) -> None:
    database = tmp_path / "assistant.db"
    store = ContextStore(database)
    organization = OrganizationProfile.create("Acme")
    user = UserProfile.create("Ana", organization_id=organization.id)
    project = ProjectContext.create("Proyecto activo", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(user_id=user.id, organization_id=organization.id, project_id=project.id)
    store.close()

    reopened = ContextStore(database)
    assert reopened.get_active_context() == (user.id, organization.id)
    assert reopened.get_active_project_id() == project.id
    context = reopened.build_context(
        user_id=user.id,
        organization_id=organization.id,
        project_id=reopened.get_active_project_id(),
    )
    assert context.metadata["active_project_id"] == project.id
    reopened.close()


def test_ingested_document_content_and_type_evidence_survive_reopen(tmp_path: Path) -> None:
    from documents.artifacts import DocumentArtifact
    from documents.services import build_document_services

    database = tmp_path / "documents.db"
    source = tmp_path / "notes.txt"
    source.write_text("Contenido de NEXUS", encoding="utf-8")
    services = build_document_services(database)
    artifact = DocumentArtifact.create(location=f"local:{source}")
    services.artifact_store.add(artifact)
    document = services.document_service.create_document(
        name=source.name,
        mime_type="text/plain",
        source=f"local:{source}",
        artifact_id=artifact.id,
    )
    services.document_service.ingest(document)
    for store in (
        services.document_store,
        services.artifact_store,
        services.content_store,
        services.ingestion_record_store,
        services.content_version_store,
        services.knowledge_record_store,
    ):
        store.close()

    reopened = build_document_services(database)
    restored = reopened.document_store.get(document.id)
    assert restored is not None
    assert restored.ingestion_evidence is not None
    assert reopened.document_service.get_content(restored.content_id).text == "Contenido de NEXUS"
    for store in (
        reopened.document_store,
        reopened.artifact_store,
        reopened.content_store,
        reopened.ingestion_record_store,
        reopened.content_version_store,
        reopened.knowledge_record_store,
    ):
        store.close()