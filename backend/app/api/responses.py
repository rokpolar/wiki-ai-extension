"""API 라우터가 공유하는 응답 헬퍼."""

from pathlib import Path

from fastapi.responses import HTMLResponse, JSONResponse

from app.core.config import settings
from app.schemas import ErrorResponse

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    """에러 코드와 메시지로 JSON 오류 응답을 만든다."""
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(error=message, code=code).model_dump(),
    )


def serve_html(filename: str) -> HTMLResponse:
    """정적 HTML 파일을 읽어 베이스 경로 placeholder를 치환해 반환한다."""
    content = (STATIC_DIR / filename).read_text(encoding="utf-8")
    base = settings.ai_extension_base_path
    return HTMLResponse(
        content.replace("{{AI_EXTENSION_BASE}}", base).replace("{{WIKI_AI_EXTENSION_BASE}}", base)
    )
