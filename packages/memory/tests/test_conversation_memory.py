from memory.conversation_memory import ConversationMemory


def test_conversation_memory_persists_and_trims(tmp_path):
    db = tmp_path / "assistant.db"
    memory = ConversationMemory(db, max_turns=3)
    memory.add("user", "Hola")
    memory.add("assistant", "Hola, ¿qué necesitás?")
    memory.add("user", "Recordá el contexto")
    memory.add("assistant", "Lo tengo")
    assert [turn["role"] for turn in memory.recent()] == ["assistant", "user", "assistant"]
    memory.close()
    reopened = ConversationMemory(db, max_turns=3)
    assert reopened.recent()[-1]["content"] == "Lo tengo"
    reopened.close()
