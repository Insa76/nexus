from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from documents import Document, DocumentStore
from documents.context_access import DocumentContextAccess
from documents.context_resolver import DocumentContextResolver
from documents.services import build_document_services
from processes.models import Process
from processes.resolver import ProcessResolver
from processes.store import ProcessStore
from rules.models import Rule
from rules.resolver import RuleResolver
from rules.store import RuleStore
from tasks import Task, TaskResolver, TaskStore


def _context():
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project_a = ProjectContext.create("A", organization.id)
    project_b = ProjectContext.create("B", organization.id)
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={"active_project_id": project_a.id},
    )
    return context, project_a, project_b


def test_task_process_and_rule_resolvers_obey_active_project():
    context, project_a, project_b = _context()
    task_store = TaskStore()
    process_store = ProcessStore()
    rule_store = RuleStore()
    for project in (project_a, project_b):
        task_store.add(Task.create(f"Task {project.name}", user_id=context.user.id, organization_id=context.organization.id, project_id=project.id))
        process_store.add(Process.create(f"Process {project.name}", user_id=context.user.id, organization_id=context.organization.id, project_id=project.id))
        rule_store.add(Rule.create(f"Rule {project.name}", user_id=context.user.id, organization_id=context.organization.id, project_id=project.id))

    assert [item.title for item in TaskResolver(task_store).resolve(context)] == ["Task A"]
    assert [item.name for item in ProcessResolver(process_store).resolve(context)] == ["Process A"]
    assert [item.name for item in RuleResolver(rule_store).resolve(context)] == ["Rule A"]

    context_without_project = AssistantContext(
        user=context.user,
        organization=context.organization,
        projects=context.projects,
        metadata={"active_project_id": None},
    )
    assert TaskResolver(task_store).resolve(context_without_project) == []
    assert ProcessResolver(process_store).resolve(context_without_project) == []
    assert RuleResolver(rule_store).resolve(context_without_project) == []

    task_store.close()
    process_store.close()
    rule_store.close()


def test_document_context_resolver_obeys_active_project_and_preserves_order():
    context, project_a, project_b = _context()
    services = build_document_services()
    doc_a = services.access.create_document(
        name="A.txt", mime_type="text/plain", source="a.txt",
        user_id=context.user.id, organization_id=context.organization.id,
        project_id=project_a.id,
    )
    services.access.create_document(
        name="B.txt", mime_type="text/plain", source="b.txt",
        user_id=context.user.id, organization_id=context.organization.id,
        project_id=project_b.id,
    )
    resolver = DocumentContextResolver(services.access)

    assert resolver.resolve_from_context(context).documents == (doc_a,)
    no_project = AssistantContext(
        user=context.user,
        organization=context.organization,
        projects=context.projects,
        metadata={"active_project_id": None},
    )
    assert resolver.resolve_from_context(no_project).documents == ()

    services.document_store.close()
    services.artifact_store.close()
    services.content_store.close()
    services.ingestion_record_store.close()
    services.content_version_store.close()
    services.knowledge_record_store.close()
