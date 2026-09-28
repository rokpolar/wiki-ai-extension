"""작업별 AI 호출 — 입력 자료를 사용자 메시지로 정리하고 결과 JSON을 받아 온다.

각 함수는 "사용자 메시지 조립 → 시스템 프롬프트 선택 → JSON 요청 → 필수 키 확인" 순서다.
프롬프트 문구는 ai_prompts, OpenRouter 통신은 openrouter_client에 있다.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.ai.openrouter import build_messages, request_json
from app.ai.prompts import build_append_prompt, build_dc_wiki_prompt, build_extract_fields_prompt
from app.core.config import settings
from app.integrations.dcinside import DcPostData

if TYPE_CHECKING:
    from app.tasks.progress import TaskProgress

# 사진을 본문에 삽입하지 않으므로 디시 본문의 [IMAGE:n] 위치 마커는 제거한다
_IMAGE_MARKER_RE = re.compile(r"\[IMAGE:\d+\]")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def _join_sections(sections: list[str]) -> str:
    """[제목] 블록들을 빈 줄로 이어 하나의 사용자 메시지 텍스트로 만든다."""
    return "\n\n".join(sections)


def extract_template_fields(
    text: str,
    template_name: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    templatedata: dict | None = None,
    progress: TaskProgress | None = None,
    llm_profile: str = "default",
) -> dict:
    """OpenRouter로 틀 필드와 본문 위키텍스트 JSON을 생성한다."""
    settings.validate_openrouter_key()

    sections: list[str] = []
    if text.strip():
        sections.append(f"[원본 텍스트]\n{text.strip()}")
    if instruction:
        sections.append(f"[추가 지시]\n{instruction.strip()}")
    if not sections and images:
        sections.append("[안내] 별도 텍스트가 없으니 첨부된 사진만으로 작성한다.")
    user_text = _join_sections(sections) or "[안내] 자료가 부족하면 확인되는 항목만 채운다."

    messages = build_messages(
        build_extract_fields_prompt(template_name, templatedata, has_images=bool(images)),
        user_text,
        images,
    )
    return request_json(
        messages,
        repair_hint=(
            "이전 응답이 유효한 JSON이 아니다. "
            "title, fields, body_wikitext 키를 가진 순수 JSON만 다시 출력하라."
        ),
        progress=progress,
        llm_profile=llm_profile,
    )


def append_to_existing_page(
    existing_wikitext: str,
    text: str,
    instruction: str | None = None,
    images: list[dict] | None = None,
    template_name: str | None = None,
    templatedata: dict | None = None,
    progress: TaskProgress | None = None,
) -> dict:
    """OpenRouter로 기존 문서 전체를 수정한 wikitext를 생성한다."""
    settings.validate_openrouter_key()
    instruction_only = bool(instruction and instruction.strip()) and not text.strip() and not images

    sections = [f"[기존 문서 wikitext]\n{existing_wikitext}"]
    if text.strip():
        sections.append(f"[추가·반영할 내용]\n{text.strip()}")
    if instruction:
        sections.append(f"[편집 지시]\n{instruction.strip()}")
    if instruction_only:
        sections.append("[안내] 별도 텍스트·이미지 없이 지시사항과 기존 문서만 참고해 편집한다.")
    elif not text.strip() and images:
        sections.append("[안내] 별도 텍스트가 없으니 첨부된 사진을 분석해 편집한다.")

    messages = build_messages(
        build_append_prompt(
            template_name,
            templatedata,
            has_images=bool(images),
            instruction_only=instruction_only,
        ),
        _join_sections(sections),
        images,
    )
    data = request_json(
        messages,
        repair_hint=(
            "이전 응답이 유효한 JSON이 아니다. wikitext, summary 키를 가진 순수 JSON만 다시 출력하라."
        ),
        required_keys=("wikitext",),
        progress=progress,
    )
    if "wikitext" not in data:
        raise ValueError("AI 응답에 wikitext가 없습니다.")
    return data


def _clean_dc_body(body_text: str) -> str:
    """디시 본문에서 이미지 위치 마커와 과도한 빈 줄을 제거한다."""
    without_markers = _IMAGE_MARKER_RE.sub("", body_text)
    return _BLANK_LINES_RE.sub("\n\n", without_markers).strip()


def _dc_user_sections(
    post: DcPostData, subject: str, images: list[dict] | None, instruction: str | None
) -> list[str]:
    """디시 글 자료를 [블록] 단위 사용자 메시지 조각으로 정리한다."""
    sections: list[str] = []
    if subject:
        sections.append(f"[문서 주제 — 이 제목의 대상을 설명할 것]\n{subject}")
        sections.append(f"[참고: 커뮤니티 글 제목 — 자료일 뿐, 문서에 쓰지 말 것]\n{post.title}")
    else:
        sections.append(f"[글 제목]\n{post.title}")

    sections.append(
        "[원문 정보]\n"
        f"갤러리: {post.gallery_name} ({post.gallery_id})\n"
        f"작성자: {post.author or '알 수 없음'}\n"
        f"작성일: {post.posted_at or '알 수 없음'}\n"
        f"원문 URL: {post.source_url}"
    )

    body = _clean_dc_body(post.body_text)
    if body:
        sections.append(f"[본문]\n{body}")
    else:
        sections.append("[본문]\n(본문 텍스트가 거의 없음 — 제목과 사진으로 작성한다)")

    if post.attachments:
        sections.append("[첨부파일]\n" + ", ".join(post.attachments))
    if images:
        sections.append(f"[사진]\n{len(images)}장 제공됨 (내용 파악용, 본문에 파일 링크 넣지 않음)")
    if instruction:
        sections.append(f"[추가 지시]\n{instruction.strip()}")
    return sections


def transform_dc_post_to_wiki(
    post: DcPostData,
    images: list[dict] | None = None,
    instruction: str | None = None,
    template_name: str | None = None,
    templatedata: dict | None = None,
    page_title: str | None = None,
    progress: TaskProgress | None = None,
) -> dict:
    """디시 글을 위키 문서 JSON으로 변환합니다.

    page_title(사용자가 강제한 위키 제목)이 주어지면 그 주제 자체를 설명하는
    일반 백과사전 문서를 작성한다. 커뮤니티 글의 제목·잡담은 자료로만 쓴다.
    """
    settings.validate_openrouter_key()

    subject = (page_title or "").strip()
    messages = build_messages(
        build_dc_wiki_prompt(template_name, templatedata, subject_title=subject or None),
        _join_sections(_dc_user_sections(post, subject, images, instruction)),
        images,
    )

    expected_keys = (
        "title, fields, wikitext, summary" if template_name else "title, wikitext, summary"
    )
    data = request_json(
        messages,
        repair_hint=(
            f"이전 응답이 유효한 JSON이 아니다. {expected_keys} 키를 가진 순수 JSON만 다시 출력하라."
        ),
        required_keys=("title", "wikitext"),
        progress=progress,
    )
    if "wikitext" not in data or "title" not in data:
        raise ValueError("AI 응답에 title 또는 wikitext가 없습니다.")
    return data
