"""페이지 wikitext에서 인포박스 틀 호출의 파라미터를 추출한다.

mwparserfromhell로 견고하게 파싱하고, 실패/깨진 틀은 조용히 건너뛴다.
"""

from __future__ import annotations

import mwparserfromhell


def _norm_name(name: str) -> str:
    """틀 이름 비교용 정규화: 네임스페이스 제거, 공백/밑줄 통일, 소문자."""
    n = str(name).strip()
    if ":" in n:
        n = n.split(":", 1)[1]
    return n.replace("_", " ").strip().casefold()


def parse_template_fields(
    wikitext: str, accepted_names: set[str]
) -> dict[str, str] | None:
    """wikitext에서 accepted_names 중 하나와 일치하는 첫 틀 호출의 필드를 반환.

    accepted_names: 허용되는 틀 이름 집합(정규화 전 원본). 캐논명 + 리다이렉트 별칭.
    반환: {파라미터명: 값(strip)} / 일치 틀 없으면 None.
    """
    if not wikitext:
        return None
    accepted = {_norm_name(n) for n in accepted_names}
    try:
        code = mwparserfromhell.parse(wikitext)
    except Exception:
        return None
    for tpl in code.filter_templates(recursive=True):
        try:
            if _norm_name(str(tpl.name)) not in accepted:
                continue
            fields: dict[str, str] = {}
            for param in tpl.params:
                key = str(param.name).strip()
                value = str(param.value).strip()
                if key:
                    fields[key] = value
            return fields
        except Exception:
            continue
    return None
