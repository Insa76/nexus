from memory.episode import Episode
from memory.episode_memory import EpisodeMemory
from memory.working_memory import WorkingMemory


def test_episode_memory_survives_reopening_sqlite_store(tmp_path):
    db_path = tmp_path / "assistant.db"
    first = EpisodeMemory(WorkingMemory(), db_path=db_path)
    episode = Episode(
        action="system.set_volume",
        parameters={"level": 30},
        original_text="Poné el volumen al 30%",
        success=True,
        output={"volume": 30, "status": "set"},
    )

    first.add(episode)
    assert first.count() == 1
    first.close()

    reopened = EpisodeMemory(WorkingMemory(), db_path=db_path)
    restored = reopened.last()

    assert restored is not None
    assert restored.action == "system.set_volume"
    assert restored.parameters == {"level": 30}
    assert restored.original_text == "Poné el volumen al 30%"
    assert restored.output == {"volume": 30, "status": "set"}
    assert reopened.count() == 1
    reopened.close()


def test_episode_memory_recent_previous_and_action_search_are_durable(tmp_path):
    db_path = tmp_path / "assistant.db"
    memory = EpisodeMemory(WorkingMemory(), db_path=db_path)
    memory.add(Episode(action="system.open_app", original_text="Abrí Notepad"))
    memory.add(Episode(action="system.set_volume", original_text="Volumen al 30%"))
    memory.add(Episode(action="system.open_app", original_text="Abrí Calculadora"))
    memory.close()

    reopened = EpisodeMemory(WorkingMemory(), db_path=db_path)
    assert [episode.original_text for episode in reopened.recent(2)] == [
        "Volumen al 30%",
        "Abrí Calculadora",
    ]
    assert reopened.previous().original_text == "Volumen al 30%"
    assert reopened.find_latest_by_action("system.open_app").original_text == "Abrí Calculadora"
    assert len(reopened.find_by_action("system.open_app", limit=2)) == 2
    reopened.close()


def test_episode_memory_clear_does_not_clear_other_working_entries(tmp_path):
    working = WorkingMemory()
    working.add("request", {"text": "hola"})
    memory = EpisodeMemory(working, db_path=tmp_path / "assistant.db")
    memory.add(Episode(action="system.open_app", original_text="Abrí Notepad"))

    memory.clear()

    assert memory.count() == 0
    assert [entry.type for entry in working.all()] == ["request"]
    memory.close()
