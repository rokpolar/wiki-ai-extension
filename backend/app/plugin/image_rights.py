"""재사용 근거를 원본의 이미지별 표시와 대조한다. 출처 표시는 허가를 대체하지 않는다.

모델의 rights_status/confirmed 값은 받지 않는다. 모호한 범위, NC, 공정 이용은 자동 판정하지 않는다.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.integrations.http import FetchError, build_public_session, fetch

BASIS_TYPES = frozenset(
    {
        "creative_commons",
        "public_domain",
        "manufacturer_media_kit",
        "explicit_permission",
        "user_owned",
        "unknown",
    }
)


def assess_rights(record: dict) -> dict:
    """원본 페이지의 작은 이미지별 블록에서 라이선스/권리자를 확인한다.

    페이지 전체의 footer 라이선스를 제3자 사진에 적용하지 않는다.
    제조사/별도 허가는 이미지별 명시적 위키 재배포 문구가 필요하다.
    user_owned는 외부 URL의 모델 주장만으로 확인하지 않는다.
    """
    pending = {"rights_status": "needs_review", "rights_evidence": ""}
    kind = record.get("reuse_basis_type", "unknown")
    if kind not in BASIS_TYPES:
        raise ValueError("지원하지 않는 reuse_basis_type입니다.")
    if kind in {"unknown", "user_owned"}:
        return pending
    try:
        with build_public_session() as session:
            source = fetch(record["source_page_url"], session=session, max_bytes=2 * 1024 * 1024)
    except FetchError:
        return pending
    if source.status != 200:
        return pending
    soup = BeautifulSoup(source.text, "html.parser")
    for element in soup(["script", "style"]):
        element.decompose()
    target = record["image_url"]
    for link in soup.find_all(["a", "img"]):
        if urljoin(source.url, link.get("href") or link.get("src") or "") != target:
            continue
        block = link
        for _ in range(6):
            if block is None or block.name in {"body", "html", "[document]"}:
                break
            text = " ".join(block.get_text(" ", strip=True).split())
            if len(text) > 5000:
                break
            # Never widen an image's grant to sibling cards or a site's footer.
            if block.find("footer") or len(block.find_all("article")) > 1:
                break
            holder = record["rights_holder"]
            license_url = record.get("license_url", "").rstrip("/")
            urls = {urljoin(source.url, a.get("href", "")).rstrip("/") for a in block.find_all("a")}
            verified = False
            # Do not let a different basis label or a clipped quote bypass NC/restrictions.
            if re.search(
                r"by-nc|non.?commercial|비상업|not licensed|재사용 금지",
                text + " " + record.get("license_name", "") + " " + license_url,
                re.I,
            ):
                break
            if holder.casefold() in text.casefold():
                if kind == "creative_commons":
                    parsed = urlparse(license_url)
                    match = re.fullmatch(r"/licenses/(by|by-sa|by-nd)/4.0", parsed.path)
                    if (
                        parsed.scheme == "https"
                        and parsed.hostname == "creativecommons.org"
                        and match
                    ):
                        expected = f"CC {match[1].upper()} 4.0"
                        verified = (
                            record.get("license_name", "").upper() == expected
                            and expected.casefold() in text.casefold()
                            and license_url in urls
                            and bool(record.get("attribution_text", "").strip())
                        )
                elif kind == "public_domain":
                    verified = (
                        license_url in urls
                        and license_url
                        in {
                            "https://creativecommons.org/publicdomain/zero/1.0",
                            "https://creativecommons.org/publicdomain/mark/1.0",
                        }
                        and bool(re.search(r"public domain|CC0|퍼블릭 도메인", text, re.I))
                        and bool(
                            re.search(
                                r"public domain|CC0|퍼블릭 도메인",
                                record.get("license_name", ""),
                                re.I,
                            )
                        )
                    )
                elif kind in {"manufacturer_media_kit", "explicit_permission"}:
                    statement = " ".join(record["reuse_basis"].split())
                    # Exact published grant, scoped to the identified image and wiki use.
                    verified = (
                        len(statement) >= 30
                        and statement in text
                        and bool(re.search(r"SFFWiki|wiki|위키", statement, re.I))
                        and bool(
                            re.search(
                                r"may (?:reuse|republish|redistribute)|reuse permitted|재사용 허용|재배포 허용",
                                statement,
                                re.I,
                            )
                        )
                        and not re.search(
                            r"non.?commercial|no derivatives|not permitted|no permission|do not|금지|불가",
                            text,
                            re.I,
                        )
                    )
            if verified:
                return {"rights_status": "verified", "rights_evidence": text}
            block = block.parent
    return pending
