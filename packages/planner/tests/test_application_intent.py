import pytest

from planner.intent_recognizer import IntentRecognizer


@pytest.mark.parametrize(
    "phrase, application",
    [
        ("abrí notepad", "notepad"),
        ("abrir el bloc de notas", "bloc de notas"),
        ("ejecutá calc", "calc"),
        ("iniciá paint", "paint"),
        ("abrime spotify", "spotify"),
        ("abrí explorer", "explorer"),
        ("abrí explorer.exe", "explorer"),
        ("abrí el explorador", "explorer"),
        ("abrí el explorador de archivos", "explorer"),
        ("abrí el explorador de windows", "explorer"),
    ],
)
def test_known_applications_are_not_misclassified_as_desktop_files(
    phrase: str, application: str
) -> None:
    intent = IntentRecognizer().recognize(phrase)

    assert intent.action == "system.open_app"
    assert intent.parameters["application"] == application


def test_explicit_file_extension_still_uses_open_file() -> None:
    intent = IntentRecognizer().recognize("abrí informe.pdf")

    assert intent.action == "system.open_file"
    assert intent.parameters["file_name"] == "informe.pdf"
