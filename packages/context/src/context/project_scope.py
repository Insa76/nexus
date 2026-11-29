from __future__ import annotations

from context.models import AssistantContext


def project_ids_for_context(context: AssistantContext) -> frozenset[str]:
    """Return projects visible in a context, honoring an explicit selection.

    Contexts created before active-project selection was introduced do not
    contain the ``active_project_id`` metadata key; those retain the legacy
    behavior of exposing all projects already present in the context.
    An explicit ``None`` means that no project is active.
    """
    available = {project.id for project in context.projects}
    if "active_project_id" not in context.metadata:
        return frozenset(available)

    active_project_id = context.metadata.get("active_project_id")
    if not isinstance(active_project_id, str) or active_project_id not in available:
        return frozenset()
    return frozenset({active_project_id})
