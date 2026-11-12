"""Request-local diagnostic notes shared by all application layers."""

import contextvars
import json
import logging
from typing import Any

from app.core.redaction import mask

logger = logging.getLogger("app.plugin.requests")

_notes: contextvars.ContextVar[list[dict] | None] = contextvars.ContextVar(
    "plugin_request_notes", default=None
)


def note(event: str, **fields: Any) -> None:
    """Add decision evidence to the current request record; do nothing outside request logging."""
    notes = _notes.get()
    if notes is None:
        if event.startswith(("publish_", "draft_state_", "web_document_")):
            logger.info("%s", json.dumps({"event": event, **mask(fields)}, ensure_ascii=False))
        return
    notes.append({"event": event, **mask(fields)})
