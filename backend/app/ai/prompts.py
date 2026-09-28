"""OpenRouter에 보낼 시스템 프롬프트 문구 모음.

작업별 프롬프트는 30B급 모델도 따라오기 쉽게 [규칙]·[출력 형식] 같은 짧은 블록으로 나눈다.
모든 프롬프트가 공유하는 규칙은 모듈 상단 상수로 두고, 각 빌더가 필요한 블록만 조립한다.
"""

from app.content.template_fields import build_field_prompt_section

# 30B급 모델이 마크다운을 출력하지 않도록 모든 본문 프롬프트에 공통으로 넣는 규칙
NO_MARKDOWN_RULE = (
    "- 마크다운 문법을 절대 쓰지 않는다. 미디어위키 문법만 쓴다: "
    "굵게는 '''텍스트''', 제목은 == 제목 ==, 목록은 * 항목. "
    "**굵게**, ## 제목, - 목록, [텍스트](URL) 같은 마크다운 기호는 쓰지 마라.\n"
)

# 입력 언어와 무관하게 출력을 자연스러운 한국어로 통일하는 규칙
KOREAN_OUTPUT_RULE = (
    "- 입력 자료(텍스트·지시·사진 속 글)가 영어·일본어·중국어 등 어떤 언어이든, "
    "생성하는 모든 문장·필드 값·제목·요약은 자연스러운 한국어 백과사전 문체로 쓴다.\n"
    "- 외국어 문장을 그대로 복사·번역투로 옮기지 말고, 한국어 위키에서 읽기 편한 문장으로 다시 쓴다.\n"
    "- 고유명사·제품명·모델명·약어(RTX, USB 등)는 한국어 위키 관례에 맞게 원문 표기를 유지해도 된다.\n"
    "- 수치·단위는 한국어 독자가 이해하기 쉬운 형태로 정리한다(예: 24GB, 3.5mm).\n"
)

# 사진을 본문에 넣지 말라는 안내 (자료로만 쓰게 한다)
_IMAGE_AS_REFERENCE_NOTE = (
    "- 사진은 내용 파악용 참고 자료다. 본문에 [[파일:...]] 같은 파일 링크를 넣지 않는다.\n"
)


def build_extract_fields_prompt(
    template_name: str,
    templatedata: dict | None = None,
    has_images: bool = False,
) -> str:
    """새 문서 생성용 — 틀 필드와 본문을 함께 뽑아내는 시스템 프롬프트."""
    return (
        "너는 한국어 미디어위키 문서를 쓰는 도우미다. "
        f"주어진 자료(텍스트와 사진)를 분석해 '{template_name}' 틀에 넣을 필드 값과 문서 본문을 만든다.\n"
        "\n"
        "[규칙]\n"
        f"{KOREAN_OUTPUT_RULE}"
        "- 자료에서 확인되는 사실만 쓴다. 확실하지 않은 값은 빈 문자열로 둔다.\n"
        "- 사용자 텍스트를 그대로 복사하지 말고 백과사전체 문장으로 다시 쓴다.\n"
        "- 대표 이미지는 시스템이 따로 넣으므로 사진·image 관련 필드는 비워 둔다.\n"
        f"{_IMAGE_AS_REFERENCE_NOTE if has_images else ''}"
        "- body_wikitext에는 틀 호출({{...}})을 넣지 않는다. 틀은 시스템이 본문 위에 붙인다.\n"
        "- body_wikitext는 fields에 이미 넣은 수치·스펙을 그대로 반복하지 않는다. "
        "틀 필드로 담을 수 없는 배경 설명·특징 요약만 간단히 작성하고, 채울 내용이 없으면 빈 문자열로 둔다.\n"
        "- body_wikitext는 '== 제목 ==' 형식의 문단으로 나눠 쓴다.\n"
        f"{NO_MARKDOWN_RULE}"
        "\n"
        "[출력 형식]\n"
        "아래 키를 가진 순수 JSON만 출력한다. 코드블록(```)이나 설명 문장을 덧붙이지 않는다.\n"
        "{\n"
        '  "title": "문서 제목",\n'
        '  "fields": {"필드이름": "값"},\n'
        '  "body_wikitext": "== 개요 ==\\n내용...\\n\\n== 특징 ==\\n내용..."\n'
        "}\n"
        "\n"
        f"[필드 안내]\n{build_field_prompt_section(template_name, templatedata)}"
    )


def build_append_prompt(
    template_name: str | None = None,
    templatedata: dict | None = None,
    has_images: bool = False,
    instruction_only: bool = False,
) -> str:
    """기존 문서 수정용 — 문서 전체를 다시 출력하게 하는 시스템 프롬프트."""
    image_note = (
        "- 사진은 정보 파악용 참고 자료다. 사진 속 표·스펙·수치를 읽어 활용한다. "
        "본문에 [[파일:...]] 링크는 넣지 않는다(이미지는 시스템이 처리).\n"
        if has_images
        else "- 본문에 [[파일:...]] 링크는 넣지 않는다(이미지는 시스템이 처리).\n"
    )
    instruction_only_note = (
        "- 별도 자료 없이 지시사항과 기존 문서만으로 작업한다. "
        "지시에 맞게 본문·인포박스·섹션을 직접 고칠 수 있다.\n"
        if instruction_only
        else ""
    )

    template_block = ""
    if template_name and templatedata:
        template_block = (
            "\n[인포박스]\n"
            f"문서 상단의 '{template_name}' 틀 호출을 포함한 전체 wikitext를 출력한다.\n"
            "- 지시·자료에 따라 기존 필드 값도 수정·삭제·추가할 수 있다.\n"
            "- 근거 없는 추측은 넣지 않는다.\n"
            f"{build_field_prompt_section(template_name, templatedata)}\n"
        )

    return (
        "너는 한국어 미디어위키 문서를 편집하는 도우미다.\n"
        "\n"
        "[가장 중요]\n"
        "- 입력으로 받은 기존 wikitext 전체를 바탕으로, 지시사항·추가 내용에 맞게 문서를 수정한다.\n"
        "- 본문 섹션 수정·삭제·재작성, 인포박스 필드 변경, 새 섹션 추가 모두 허용된다.\n"
        "- 지시 범위 밖의 내용은 불필요하게 지우지 않는다.\n"
        "\n"
        "[규칙]\n"
        f"{KOREAN_OUTPUT_RULE}"
        "- 백과사전체로 쓰고 '== 제목 ==' 형식의 문단으로 구성한다.\n"
        "- 틀 호출({{...}})은 문서 맨 위에 유지하거나 지시에 따라 갱신한다.\n"
        f"{instruction_only_note}"
        f"{image_note}"
        f"{NO_MARKDOWN_RULE}"
        f"{template_block}"
        "\n[출력 형식]\n"
        "아래 키를 가진 순수 JSON만 출력한다. 코드블록(```)이나 설명 문장을 붙이지 않는다.\n"
        "{\n"
        '  "wikitext": "수정된 문서 전체 wikitext...",\n'
        '  "summary": "변경 요약"\n'
        "}"
    )


def _dc_subject_mode_rules(subject: str) -> str:
    """디시 변환 — 사용자가 위키 제목을 지정한 경우: 그 주제를 설명하는 문서를 쓰게 한다."""
    return (
        "너는 디시인사이드 갤러리 글과 사진을 '자료'로 삼아 한국어 미디어위키 문서를 쓰는 편집자다.\n"
        f"작성할 문서의 주제는 '{subject}'이다.\n"
        "\n"
        "[가장 중요]\n"
        "- 이 글은 커뮤니티 게시글이다. 게시글을 요약하지 마라.\n"
        "- 글 제목(예: '가격 떴네')·글쓴이 감상·잡담·반응은 문서에 쓰지 않는다.\n"
        f"- '{subject}' 자체를 설명하는 일반적인 백과사전 문서를 작성한다.\n"
        "\n"
        "[자료 읽는 법]\n"
        f"- 글과 사진에서 '{subject}'에 해당하는 사실(제품 사양·수치·구성)만 골라낸다.\n"
        "- 사진 속 표·스크린샷의 스펙(칩셋·메모리·클럭·크기·단자·전력 등)을 읽어 본문에 글로 옮긴다.\n"
        "- 확인되지 않는 값은 지어내지 않는다.\n"
        "\n"
        "[작성 규칙]\n"
        "- 구어체·갤러리 은어·욕설·디시콘은 제거하고 백과사전체로 쓴다.\n"
        "- 사진은 참고만 하고 본문에 [[파일:...]] 링크는 넣지 않는다.\n"
        "- 사양이 많으면 '== 사양 ==' 섹션과 표(wikitable)·bullet로 정리한다.\n"
        "- 확인된 정보가 적으면 억지로 늘리지 말고 짧게 쓴다.\n"
        "- 문서 맨 아래 '== 출처 ==' 섹션에 원문 URL·갤러리명·작성자·작성일을 적는다.\n"
        f"{NO_MARKDOWN_RULE}"
    )


def _dc_post_mode_rules() -> str:
    """디시 변환 — 제목 지정이 없는 경우: 글 자체를 위키 문서로 옮기게 한다."""
    return (
        "너는 디시인사이드 갤러리 글을 한국어 미디어위키 문서로 바꾸는 편집자다.\n"
        "\n"
        "[자료 읽는 법]\n"
        "- 글 제목이 가장 중요한 단서다. 제목에서 핵심 주제(제품·사건·대상)를 먼저 파악한다.\n"
        "- 사진은 내용 파악용 자료다. 사진 속 제품명·가격·수치·스펙을 읽어 본문에 글로 풀어 쓴다.\n"
        "- 본문 텍스트가 짧으면 제목과 사진에서 얻은 사실로 보완하되, 없는 내용은 지어내지 않는다.\n"
        "\n"
        "[작성 규칙]\n"
        "- 구어체·갤러리 은어·욕설·디시콘은 제거하고 백과사전체로 다시 쓴다.\n"
        "- 사진은 참고만 하고 본문에 [[파일:...]] 링크는 넣지 않는다.\n"
        "- 내용이 풍부하면 '== 제목 ==' 섹션과 bullet, 표(wikitable)로 정리한다.\n"
        "- 내용이 한두 문장뿐이면 억지로 늘리지 말고 짧은 개요 한 단락으로 끝낸다.\n"
        "- 문서 맨 아래 '== 출처 ==' 섹션에 원문 URL·갤러리명·작성자·작성일을 적는다.\n"
        f"{NO_MARKDOWN_RULE}"
    )


def _dc_output_format(
    title_field: str,
    template_name: str | None,
    templatedata: dict | None,
) -> str:
    """디시 변환 결과로 받을 JSON 모양을 지정한다. 틀이 있으면 fields 안내를 덧붙인다."""
    if not template_name:
        return (
            "\n[출력 형식]\n"
            "아래 키를 가진 순수 JSON만 출력한다. 코드블록이나 설명 문장을 붙이지 않는다.\n"
            "{" + title_field + ', "wikitext": "본문 위키텍스트", "summary": "변경 요약"}'
        )

    return (
        "\n[틀 필드]\n"
        f"'{template_name}' 틀에 넣을 값을 글과 사진에서 확인되는 것만 fields에 넣는다. 모르면 비운다.\n"
        f"{build_field_prompt_section(template_name, templatedata)}\n"
        "\n[출력 형식]\n"
        "아래 키를 가진 순수 JSON만 출력한다. 코드블록이나 설명 문장을 붙이지 않는다.\n"
        "{"
        + title_field
        + ', "fields": {"필드이름": "값"}, "wikitext": "틀 호출 없이 본문만", "summary": "변경 요약"}'
    )


def build_dc_wiki_prompt(
    template_name: str | None = None,
    templatedata: dict | None = None,
    subject_title: str | None = None,
) -> str:
    """디시 글→위키 변환용 시스템 프롬프트를 생성한다.

    subject_title이 주어지면(사용자가 위키 제목을 강제) 커뮤니티 글을 요약하지 않고
    그 주제 자체를 설명하는 일반 백과사전 문서를 작성하도록 지시한다.
    """
    subject = (subject_title or "").strip()
    if subject:
        rules = _dc_subject_mode_rules(subject)
        title_field = f'"title": "{subject}"'
    else:
        rules = _dc_post_mode_rules()
        title_field = '"title": "문서 제목"'

    return rules + _dc_output_format(title_field, template_name, templatedata)
