from context import (
    AssistantContext,
    OrganizationProfile,
    ProjectContext,
    UserProfile,
)

from memory import WorkingMemory

from planner.context_builder import ContextBuilder


def test_engine_context_builder_receives_assistant_context():
    organization = OrganizationProfile.create(
        name="NEXUS Labs",
        industry="Software",
        description="Organización de desarrollo.",
        areas=["Technology"],
        rules=["Security first"],
        priorities=["Reliability"],
    )

    user = UserProfile.create(
        name="Carlos",
        role="Founder",
        organization_id=organization.id,
        preferences={
            "language": "es",
        },
        responsibilities=[
            "Product",
            "Architecture",
        ],
        priorities=[
            "NEXUS",
        ],
    )

    project = ProjectContext.create(
        name="NEXUS",
        organization_id=organization.id,
        description="Cognitive runtime.",
        status="active",
        responsible_user_ids=[
            user.id,
        ],
    )

    assistant_context = AssistantContext(
        user=user,
        organization=organization,
        projects=[project],
    )

    builder = ContextBuilder(
        assistant_context=assistant_context
    )

    memory = WorkingMemory()

    memory.add(
        "user_request",
        {
            "text": "Abrí Chrome",
        },
    )

    context = builder.build(
        memory,
        semantic_query="Abrí Chrome",
    )

    assistant = context["assistant_context"]

    assert assistant is not None

    assert assistant["user"]["id"] == user.id
    assert assistant["user"]["name"] == "Carlos"

    assert (
        assistant["organization"]["id"]
        == organization.id
    )

    assert (
        assistant["organization"]["name"]
        == "NEXUS Labs"
    )

    assert (
        assistant["projects"][0]["id"]
        == project.id
    )

    assert (
        assistant["projects"][0]["name"]
        == "NEXUS"
    )



def test_engine_context_switch_updates_context_builder_default():
    from unittest.mock import MagicMock

    from engine.engine import Engine
    from runtime.runtime import Runtime

    first_organization = OrganizationProfile.create(name="Organización A")
    first_user = UserProfile.create("Usuario A", organization_id=first_organization.id)
    first_context = AssistantContext(
        user=first_user,
        organization=first_organization,
    )

    second_organization = OrganizationProfile.create(name="Organización B")
    second_user = UserProfile.create("Usuario B", organization_id=second_organization.id)
    second_context = AssistantContext(
        user=second_user,
        organization=second_organization,
    )

    runtime = MagicMock(spec=Runtime)
    runtime.tool_registry = MagicMock()
    runtime.tool_registry.resolve = MagicMock()

    engine = Engine(
        runtime=runtime,
        intent_provider=MagicMock(),
        assistant_context=first_context,
    )

    engine.set_assistant_context(second_context)

    assert engine.assistant_context is second_context
    assert engine._context_builder._assistant_context is second_context

    built = engine._context_builder.build(WorkingMemory())
    assert built["assistant_context"]["user"]["id"] == second_user.id
    assert built["assistant_context"]["organization"]["id"] == second_organization.id
