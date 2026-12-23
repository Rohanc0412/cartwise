"""JSON logging for the command-line pipelines."""

import json
import logging
from datetime import UTC, datetime
from typing import override


class JsonFormatter(logging.Formatter):
    """Format a record as one JSON object, including the fields passed as `extra`."""

    _standard = frozenset(vars(logging.makeLogRecord({}))) | {"message", "taskName"}

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="seconds"),
            "level": record.levelname.lower(),
            "message": record.getMessage(),
        }
        entry |= {k: v for k, v in vars(record).items() if k not in self._standard}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    """Log to stderr, so stdout holds only a command's result."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.getLogger("httpx2").setLevel(logging.WARNING)
