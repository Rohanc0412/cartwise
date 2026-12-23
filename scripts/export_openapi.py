"""Write the OpenAPI document of each API to a folder, without starting a server.

make gen-client turns the documents into the TypeScript types of the storefront.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path

from commerce_api.main import create_app as create_commerce_api
from fastapi import FastAPI
from search_api.main import create_app as create_search_api

SERVICES: dict[str, Callable[[], FastAPI]] = {
    "commerce-api": create_commerce_api,
    "search-api": create_search_api,
}


def export(folder: Path) -> None:
    """Write <service>.json for every service."""
    folder.mkdir(parents=True, exist_ok=True)
    for service, create_app in SERVICES.items():
        document = json.dumps(create_app().openapi(), indent=2, ensure_ascii=False)
        (folder / f"{service}.json").write_text(f"{document}\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Write the OpenAPI document of each API.")
    parser.add_argument("folder", type=Path)
    export(parser.parse_args().folder)
