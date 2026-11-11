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
    """현재 요청 기록에 판단 근거를 덧붙인다. 요청 로그 밖에서 부르면 아무 일도 하지 않는다."""
    notes = _notes.get()
    if notes is None:
        if event.startswith(("publish_", "draft_state_", "web_document_")):
            logger.info("%s", json.dumps({"event": event, **mask(fields)}, ensure_ascii=False))
        return
    notes.append({"event": event, **mask(fields)})
