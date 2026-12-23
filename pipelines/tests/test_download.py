import re
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from cartwise_pipelines.ingest.download import DownloadError, download_category, download_file

URL = "https://example.test/raw/file.jsonl.gz"
BODY = bytes(range(256)) * 40


class FakeServer:
    """Serves BODY like the real server: ETag, Range and If-Range; can cut a response short."""

    def __init__(self, body: bytes = BODY, etag: str = '"v1"') -> None:
        self.body = body
        self.etag = etag
        self.cut_after: list[int] = []  # One entry per response to break after that many bytes.
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if "Nope" in request.url.path:
            return httpx2.Response(404)
        start = 0
        headers = {"ETag": self.etag}
        match = re.fullmatch(r"bytes=(\d+)-", request.headers.get("Range", ""))
        if match and request.headers.get("If-Range") == self.etag:
            start = int(match[1])
            headers["Content-Range"] = f"bytes {start}-{len(self.body) - 1}/{len(self.body)}"
        content = self.body[start:]
        headers["Content-Length"] = str(len(content))
        cut = self.cut_after.pop(0) if self.cut_after else None
        return httpx2.Response(
            206 if "Content-Range" in headers else 200,
            headers=headers,
            content=self._stream(content, cut),
        )

    @staticmethod
    def _stream(content: bytes, cut: int | None) -> Iterator[bytes]:
        yield content[:cut]
        if cut is not None:
            raise httpx2.ReadError("connection lost")

    def client(self) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(self))


def test_downloads_file_and_leaves_no_partial(tmp_path: Path) -> None:
    dest = tmp_path / "file.jsonl.gz"

    download_file(FakeServer().client(), URL, dest)

    assert dest.read_bytes() == BODY
    assert not list(tmp_path.glob("*.part"))


def test_complete_file_is_skipped_without_a_request(tmp_path: Path) -> None:
    server = FakeServer()
    dest = tmp_path / "file.jsonl.gz"
    download_file(server.client(), URL, dest)

    download_file(server.client(), URL, dest)

    assert len(server.requests) == 1


def test_lost_connection_is_retried_from_where_it_stopped(tmp_path: Path) -> None:
    server = FakeServer()
    server.cut_after = [1000]
    dest = tmp_path / "file.jsonl.gz"

    download_file(server.client(), URL, dest, retry_wait=0)

    assert dest.read_bytes() == BODY
    assert [r.headers.get("Range") for r in server.requests] == [None, "bytes=1000-"]


def test_next_run_resumes_after_retries_run_out(tmp_path: Path) -> None:
    server = FakeServer()
    server.cut_after = [1000]
    dest = tmp_path / "file.jsonl.gz"
    with pytest.raises(DownloadError, match="again to resume"):
        download_file(server.client(), URL, dest, attempts=1, retry_wait=0)
    assert not dest.exists()

    download_file(server.client(), URL, dest)

    assert dest.read_bytes() == BODY
    assert server.requests[-1].headers["Range"] == "bytes=1000-"


def test_restarts_when_the_remote_file_changed(tmp_path: Path) -> None:
    server = FakeServer()
    server.cut_after = [1000]
    dest = tmp_path / "file.jsonl.gz"
    with pytest.raises(DownloadError):
        download_file(server.client(), URL, dest, attempts=1, retry_wait=0)
    server.body, server.etag = b"new content" * 500, '"v2"'

    download_file(server.client(), URL, dest)

    assert dest.read_bytes() == server.body


def test_fully_downloaded_partial_is_finished_without_a_request(tmp_path: Path) -> None:
    server = FakeServer()
    dest = tmp_path / "file.jsonl.gz"
    download_file(server.client(), URL, dest)
    dest.rename(tmp_path / "file.jsonl.gz.part")  # As if stopped just before the final rename.

    download_file(server.client(), URL, dest)

    assert dest.read_bytes() == BODY
    assert len(server.requests) == 1


def test_category_downloads_metadata_and_reviews(tmp_path: Path) -> None:
    server = FakeServer()

    download_category(server.client(), "https://example.test/raw/", "Video_Games", tmp_path)

    assert [str(r.url) for r in server.requests] == [
        "https://example.test/raw/meta_categories/meta_Video_Games.jsonl.gz",
        "https://example.test/raw/review_categories/Video_Games.jsonl.gz",
    ]
    assert (tmp_path / "Video_Games" / "meta_Video_Games.jsonl.gz").read_bytes() == BODY
    assert (tmp_path / "Video_Games" / "Video_Games.jsonl.gz").read_bytes() == BODY


def test_unknown_category_fails_without_retrying(tmp_path: Path) -> None:
    server = FakeServer()

    with pytest.raises(DownloadError, match="404"):
        download_category(server.client(), "https://example.test/raw", "Nope", tmp_path)

    assert len(server.requests) == 1


@pytest.mark.parametrize("category", ["", "../secrets", "Video Games", "a/b"])
def test_invalid_category_name_is_rejected(category: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="category"):
        download_category(FakeServer().client(), "https://example.test", category, tmp_path)
