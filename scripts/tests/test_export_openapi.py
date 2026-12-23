import json
from pathlib import Path

from export_openapi import export


def test_writes_the_document_of_every_service(tmp_path: Path) -> None:
    folder = tmp_path / "new" / "openapi"

    export(folder)

    documents = {path.name: json.loads(path.read_bytes()) for path in folder.iterdir()}
    assert set(documents) == {"commerce-api.json", "search-api.json"}
    assert "/products" in documents["commerce-api.json"]["paths"]
    assert documents["search-api.json"]["info"]["title"] == "search-api"


def test_files_are_the_same_on_every_system(tmp_path: Path) -> None:
    export(tmp_path)

    for path in tmp_path.iterdir():
        content = path.read_bytes()
        assert b"\r" not in content
        assert content.endswith(b"}\n")
