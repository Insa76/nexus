from __future__ import annotations

import json
import sqlite3

from context import ContextStore, OrganizationProfile, ProjectContext, UserProfile, project_ids_for_context


def test_legacy_active_selection_without_project_id_fails_closed(tmp_path):
    database = tmp_path / "assistant.db"
    store = ContextStore(database)
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project = ProjectContext.create("Previously active project", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(user_id=user.id, organization_id=organization.id, project_id=project.id)

    # Simulate a row written by the older schema, before project_id existed.
    connection = sqlite3.connect(database)
    row = connection.execute("SELECT payload FROM context_settings WHERE id = 'active'").fetchone()
    payload = json.loads(row[0])
    payload.pop("project_id", None)
    connection.execute(
        "UPDATE context_settings SET payload = ? WHERE id = 'active'",
        (json.dumps(payload),),
    )
    connection.commit()
    connection.close()
    store._settings._cache.clear()

    restored = store.build_active_context()

    assert store.get_active_project_id() is None
    assert restored.metadata["active_project_id"] is None
    assert project_ids_for_context(restored) == frozenset()
    store.close()
