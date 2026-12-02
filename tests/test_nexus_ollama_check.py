from tools.nexus_ollama_check import _model_names


def test_model_names_extracts_ollama_name_and_model_aliases() -> None:
    assert _model_names({"models": [{"name": "llama3:latest"}, {"model": "qwen3:8b"}]}) == {
        "llama3:latest",
        "qwen3:8b",
    }


def test_model_names_rejects_invalid_catalog_shapes() -> None:
    assert _model_names(None) == set()
    assert _model_names({"models": "llama3:latest"}) == set()
    assert _model_names({"models": [{"name": " "}, None]}) == set()
