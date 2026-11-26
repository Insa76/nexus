from documents.file_writer import LocalDocumentWriter


def test_writer_creates_and_verifies_file_inside_workspace(tmp_path):
    writer = LocalDocumentWriter(tmp_path / "workspace")
    result = writer.write(name="nota-prueba.md", content="# Prueba\nContenido")
    target = tmp_path / "workspace" / "nota-prueba.md"
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "# Prueba\nContenido"
    assert result.size_bytes == target.stat().st_size


def test_writer_rejects_path_traversal(tmp_path):
    writer = LocalDocumentWriter(tmp_path / "workspace")
    try:
        writer.write(name="../afuera.txt", content="no")
    except ValueError:
        pass
    else:
        raise AssertionError("Path traversal was accepted")


def test_writer_is_idempotent_when_existing_file_has_identical_content(tmp_path):
    writer = LocalDocumentWriter(tmp_path / "workspace")
    first = writer.write(name="repetido.txt", content="contenido exacto")
    second = writer.write(name="repetido.txt", content="contenido exacto")

    target = tmp_path / "workspace" / "repetido.txt"
    assert first.path == second.path == str(target.resolve())
    assert first.size_bytes == second.size_bytes == target.stat().st_size
    assert target.read_text(encoding="utf-8") == "contenido exacto"
    assert not list(target.parent.glob("*.nexus-tmp"))


def test_writer_preserves_existing_file_when_content_differs(tmp_path):
    writer = LocalDocumentWriter(tmp_path / "workspace")
    target = tmp_path / "workspace" / "protegido.txt"
    target.parent.mkdir(parents=True)
    target.write_text("contenido original", encoding="utf-8")

    try:
        writer.write(name="protegido.txt", content="contenido nuevo")
    except FileExistsError as exc:
        assert "contenido diferente" in str(exc)
        assert "autorización explícita" in str(exc)
    else:
        raise AssertionError("A different existing file was overwritten")

    assert target.read_text(encoding="utf-8") == "contenido original"


def test_writer_replaces_existing_file_only_when_overwrite_is_explicit(tmp_path):
    writer = LocalDocumentWriter(tmp_path / "workspace")
    target = tmp_path / "workspace" / "actualizable.txt"
    target.parent.mkdir(parents=True)
    target.write_text("versión anterior", encoding="utf-8")

    result = writer.write(
        name="actualizable.txt", content="versión nueva", overwrite=True
    )

    assert result.path == str(target.resolve())
    assert target.read_text(encoding="utf-8") == "versión nueva"
    assert result.size_bytes == target.stat().st_size
    assert not list(target.parent.glob("*.nexus-tmp"))
