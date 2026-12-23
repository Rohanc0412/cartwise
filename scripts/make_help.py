"""List the Makefile targets that have a `## description`."""

import re
from pathlib import Path


def list_targets(makefile: str) -> list[tuple[str, str]]:
    """Return (target, description) pairs in file order."""
    return re.findall(r"^([\w-]+):.*?## (.+)$", makefile, flags=re.MULTILINE)


if __name__ == "__main__":
    makefile_path = Path(__file__).parent.parent / "Makefile"
    for target, description in list_targets(makefile_path.read_text(encoding="utf-8")):
        print(f"{target:<16} {description}")
