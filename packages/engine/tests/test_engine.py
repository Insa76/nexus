from unittest.mock import MagicMock

from documents import DocumentCapability
from documents.context_access import DocumentContextAccess

from engine.engine import Engine
from runtime.runtime import Runtime


def test_engine_exposes_document_capability():
    context_access = MagicMock(
        spec=DocumentContextAccess,
    )

    capability = DocumentCapability(
        context_access=context_access,
    )

    runtime = MagicMock(
        spec=Runtime,
    )

    runtime.tool_registry = MagicMock()
    runtime.tool_registry.resolve = MagicMock()

    engine = Engine(
        runtime=runtime,
        intent_provider=MagicMock(),
        document_capability=capability,
    )

    assert engine.document_capability is capability


def test_engine_uses_injected_episode_memory_instance(tmp_path):
    from memory.episode_memory import EpisodeMemory
    from memory.working_memory import WorkingMemory

    working_memory = WorkingMemory()
    episode_memory = EpisodeMemory(working_memory, db_path=tmp_path / "episodes.db")
    runtime = MagicMock(spec=Runtime)
    runtime.tool_registry = MagicMock()
    runtime.tool_registry.resolve = MagicMock()

    engine = Engine(
        runtime=runtime,
        intent_provider=MagicMock(),
        memory=working_memory,
        episode_memory=episode_memory,
    )

    assert engine.episode_memory is episode_memory
    assert engine.episode_memory.is_persistent is True
    engine.episode_memory.close()