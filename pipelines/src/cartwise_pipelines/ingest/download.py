"""Download the metadata and reviews of one Amazon Reviews 2023 category.

Data goes to <file>.part, which is renamed only when its size is right. So a file under its
final name is always complete, and a stopped download continues from the end of the .part file.
"""

import argparse
import logging
import re
import sys
import time
from pathlib import Path

import httpx2

from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import Settings

logger = logging.getLogger("ingest.download")

PROGRESS_SECONDS = 5.0


class DownloadError(Exception):
    """The file could not be downloaded."""


def download_category(client: httpx2.Client, base_url: str, category: str, raw_dir: Path) -> None:
    """Download both files of a category into raw_dir/<category>/."""
    files = CategoryFiles(raw_dir, category)
    files.folder.mkdir(parents=True, exist_ok=True)
    base = base_url.rstrip("/")
    download_file(client, f"{base}/meta_categories/{files.meta.name}", files.meta)
    download_file(client, f"{base}/review_categories/{files.reviews.name}", files.reviews)


def download_file(
    client: httpx2.Client, url: str, dest: Path, *, attempts: int = 5, retry_wait: float = 2.0
) -> None:
    """Download url to dest, resuming after lost connections; do nothing if dest exists."""
    if dest.exists():
        logger.info("already complete, skipped", extra={"file": dest.name})
        return
    part = dest.with_name(f"{dest.name}.part")
    for attempt in range(1, attempts + 1):
        try:
            _fetch(client, url, dest, part)
            break
        except httpx2.TransportError as error:
            details = {"file": dest.name, "attempt": attempt, "error": repr(error)}
            logger.warning("connection failed", extra=details)
            if attempt == attempts:
                message = f"{url}: {error!r}; run the command again to resume"
                raise DownloadError(message) from error
            time.sleep(retry_wait * attempt)
    part.replace(dest)
    logger.info("complete", extra={"file": dest.name, "bytes": dest.stat().st_size})


def _fetch(client: httpx2.Client, url: str, dest: Path, part: Path) -> None:
    """Make one request for the bytes that part does not have yet."""
    source = SourceVersion.load(dest)
    offset = 0
    # Without an ETag there is no proof that the partial data belongs to the current remote file.
    if source and source.url == url and source.etag and part.exists():
        offset = part.stat().st_size
        if offset == source.size:
            return
        if offset > source.size:
            offset = 0
    # The size and offsets count the bytes of the .gz file, so it must not be encoded again.
    headers = {"Accept-Encoding": "identity"}
    if offset and source and source.etag:
        # If-Range makes the server send the whole file (200) when it has changed.
        headers |= {"Range": f"bytes={offset}-", "If-Range": source.etag}
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code == httpx2.codes.PARTIAL_CONTENT:
            content_range = response.headers.get("Content-Range", "")
            match = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", content_range)
            if not match or int(match[1]) != offset:
                raise DownloadError(f"{url}: unexpected Content-Range {content_range!r}")
            size = int(match[2])
            logger.info("resuming", extra={"file": dest.name, "from_bytes": offset})
        elif response.status_code == httpx2.codes.OK:
            if "Content-Length" not in response.headers:
                raise DownloadError(f"{url}: the server did not send the file size")
            offset = 0
            size = int(response.headers["Content-Length"])
            # Old data must be gone before the version file describes the new data.
            part.unlink(missing_ok=True)
            SourceVersion(
                url=url,
                size=size,
                etag=response.headers.get("ETag"),
                last_modified=response.headers.get("Last-Modified"),
            ).save(dest)
        else:
            raise DownloadError(f"{url}: HTTP {response.status_code}; check the category name")
        _write_body(response, part, offset, size, dest.name)
    if part.stat().st_size != size:
        raise DownloadError(f"{url}: got {part.stat().st_size} of {size} bytes")


def _write_body(response: httpx2.Response, part: Path, offset: int, size: int, name: str) -> None:
    done = offset
    started = last_report = time.monotonic()
    with part.open("ab") as out:
        for chunk in response.iter_raw():
            out.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if now - last_report >= PROGRESS_SECONDS or done == size:
                last_report = now
                progress = {
                    "file": name,
                    "percent": round(100 * done / size, 1),
                    "mb": round(done / 1e6, 1),
                    "total_mb": round(size / 1e6, 1),
                    "mb_per_s": round((done - offset) / 1e6 / max(now - started, 1e-3), 1),
                }
                logger.info("downloading", extra=progress)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", nargs="?", help="default: INGEST_CATEGORY")
    args = parser.parse_args()
    configure_logging()
    settings = Settings()
    category = args.category or settings.ingest_category
    try:
        with httpx2.Client(timeout=30, follow_redirects=True) as client:
            download_category(client, settings.ingest_base_url, category, settings.ingest_raw_dir)
    except (DownloadError, ValueError) as error:
        logger.error(str(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
