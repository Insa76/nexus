from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass

from context.models import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from shared.sqlite_dataclass_store import SQLiteDataclassStore


@dataclass(frozen=True)
class _ActiveContextSelection:
    id: str = "active"
    user_id: str | None = None
    organization_id: str | None = None
    project_id: str | None = None


_UNSET = object()


class ContextStore:
    """SQLite-backed profiles for user, organization and project context."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._users = SQLiteDataclassStore(UserProfile, "context_users", db_path)
        self._organizations = SQLiteDataclassStore(OrganizationProfile, "context_organizations", db_path)
        self._projects = SQLiteDataclassStore(ProjectContext, "context_projects", db_path)
        self._settings = SQLiteDataclassStore(_ActiveContextSelection, "context_settings", db_path)

    def add_user(self, user: UserProfile) -> UserProfile:
        return self._users.add(user)

    def add_organization(self, organization: OrganizationProfile) -> OrganizationProfile:
        return self._organizations.add(organization)

    def add_project(self, project: ProjectContext) -> ProjectContext:
        return self._projects.add(project)

    def get_user(self, user_id: str) -> UserProfile | None:
        return self._users.get(user_id)

    def get_organization(self, organization_id: str) -> OrganizationProfile | None:
        return self._organizations.get(organization_id)

    def get_project(self, project_id: str) -> ProjectContext | None:
        return self._projects.get(project_id)

    def projects_for_organization(self, organization_id: str) -> tuple[ProjectContext, ...]:
        return tuple(project for project in self._projects.list() if project.organization_id == organization_id)

    def list_users(self) -> list[UserProfile]:
        return self._users.list()

    def list_organizations(self) -> list[OrganizationProfile]:
        return self._organizations.list()

    def list_projects(self) -> list[ProjectContext]:
        return self._projects.list()

    def build_context(
        self,
        *,
        user_id: str | None = None,
        organization_id: str | None = None,
        project_id: str | None | object = _UNSET,
    ) -> AssistantContext:
        user = self.get_user(user_id) if user_id is not None else None
        selected_organization_id = organization_id or (user.organization_id if user else None)
        organization = self.get_organization(selected_organization_id) if selected_organization_id else None
        projects = self.projects_for_organization(organization.id) if organization else ()
        metadata: dict[str, object] = {}
        if project_id is not _UNSET:
            if project_id is not None and not any(project.id == project_id for project in projects):
                raise ValueError("El proyecto activo no pertenece a la organización seleccionada.")
            metadata["active_project_id"] = project_id
        return AssistantContext(user=user, organization=organization, projects=projects, metadata=metadata)

    def set_active_context(
        self,
        *,
        user_id: str | None = None,
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> None:
        user = self.get_user(user_id) if user_id is not None else None
        selected_organization_id = organization_id or (user.organization_id if user else None)
        if project_id is not None:
            project = self.get_project(project_id)
            if project is None or project.organization_id != selected_organization_id:
                raise ValueError("El proyecto activo no pertenece a la organización seleccionada.")
        self._settings.add(_ActiveContextSelection(
            user_id=user_id,
            organization_id=selected_organization_id,
            project_id=project_id,
        ))

    def get_active_context(self) -> tuple[str | None, str | None] | None:
        selection = self._settings.get("active")
        if selection is None:
            return None
        return selection.user_id, selection.organization_id

    def get_active_project_id(self) -> str | None:
        selection = self._settings.get("active")
        return selection.project_id if selection is not None else None

    def build_active_context(self) -> AssistantContext:
        """Build a context consistent with the currently persisted selection.

        Stale references are reconciled after profile updates/deletions so the
        in-memory Engine can never keep a deleted project or organization as
        its active scope. The persisted selection remains the source of truth.
        """
        selection = self._settings.get("active")
        if selection is None:
            return AssistantContext()

        user = self.get_user(selection.user_id) if selection.user_id else None
        organization = (
            self.get_organization(selection.organization_id)
            if selection.organization_id else None
        )
        project_id = selection.project_id
        project = self.get_project(project_id) if project_id else None

        if project is not None and (
            organization is None
            or project.organization_id != organization.id
        ):
            project_id = None
        elif project_id is not None and project is None:
            project_id = None

        user_id = user.id if user is not None else None
        organization_id = organization.id if organization is not None else None
        if (
            user_id != selection.user_id
            or organization_id != selection.organization_id
            or project_id != selection.project_id
        ):
            self._settings.add(_ActiveContextSelection(
                user_id=user_id,
                organization_id=organization_id,
                project_id=project_id,
            ))

        return self.build_context(
            user_id=user_id,
            organization_id=organization_id,
            project_id=project_id,
        )

    def update_user(self, user: UserProfile) -> UserProfile:
        return self._users.update(user)

    def update_organization(self, organization: OrganizationProfile) -> OrganizationProfile:
        return self._organizations.update(organization)

    def update_project(self, project: ProjectContext) -> ProjectContext:
        return self._projects.update(project)

    def remove_user(self, user_id: str) -> UserProfile | None:
        return self._users.remove(user_id)

    def remove_organization(self, organization_id: str) -> OrganizationProfile | None:
        return self._organizations.remove(organization_id)

    def remove_project(self, project_id: str) -> ProjectContext | None:
        removed = self._projects.remove(project_id)
        if removed is not None and self.get_active_project_id() == project_id:
            selection = self._settings.get("active")
            if selection is not None:
                self._settings.add(_ActiveContextSelection(
                    user_id=selection.user_id,
                    organization_id=selection.organization_id,
                    project_id=None,
                ))
        return removed

    def close(self) -> None:
        self._users.close()
        self._organizations.close()
        self._projects.close()
        self._settings.close()