"""Names and versions of the raw files of one category."""

import re
from pathlib import Path

from pydantic import BaseModel, ValidationError


class CategoryFiles:
    """Local paths of one category; the file names are the same as on the server."""

    def __init__(self, raw_dir: Path, category: str) -> None:
        # The name becomes part of a path and a URL.
        if not re.fullmatch(r"\w+", category, flags=re.ASCII):
            raise ValueError(f"invalid category name: {category!r}")
        self.folder = raw_dir / category
        self.meta = self.folder / f"meta_{category}.jsonl.gz"
        self.reviews = self.folder / f"{category}.jsonl.gz"
        self.profile = self.folder / "profile.json"


class SourceVersion(BaseModel):
    """Which remote version a file holds; kept next to it as <file>.source.json."""

    url: str
    size: int
    etag: str | None
    last_modified: str | None

    @staticmethod
    def path_for(file: Path) -> Path:
        return file.with_name(f"{file.name}.source.json")

    @classmethod
    def load(cls, file: Path) -> "SourceVersion | None":
        try:
            return cls.model_validate_json(cls.path_for(file).read_bytes())
        except (FileNotFoundError, ValidationError):
            return None

    def save(self, file: Path) -> None:
        self.path_for(file).write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
