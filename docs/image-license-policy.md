# 대표 이미지 라이선스 정책

출처 표시는 저작권 허가를 대체하지 않는다. `source URL exists != permission exists`.
공식 홈페이지, 판매 페이지, Google 이미지 검색, 출처 링크 예정이라는 설명만으로
이미지 업로드를 허용하지 않는다. 저작권 예외나 공정 이용을 자동 판정하지 않는다.

## write 실행과 재사용 권리

ChatGPT의 앱 권한 및 write-action 확인은 실행 의사를 보호한다. 서버는 별도로 OAuth
`wiki:write`, 현재 위키 사용자/승인 그룹, MediaWiki edit/upload 권한, rate limit,
후보 owner, 이미지 정책을 검사한다. Annotation은 보안 토큰이나 사용자 동의 증명이
아니며 서버가 실제 host 확인 창의 표시 여부를 증명할 수는 없다. 다른 MCP 클라이언트도
이 도구를 write action으로 처리해야 한다. 모델의 `confirmed=true` 같은 값은 받지 않는다.

제품 일치(`match_status`)와 사용 권리(`rights_status`)는 각각 `verified`, `needs_review`, `rejected`다. 파일 존재·업로드·문서 반영 상태와 섞지 않는다. 제품명이나 문서 제목만으로 일치로 보지 않는다. 여러 모델·색상에 공통이거나 색상이 정해지지 않은 이미지는 검토로 남기고, 임의의 색상을 대표 이미지로 고르지 않는다. 공식 페이지라는 사실만으로는 사용 허가가 아니다.

외부 후보의 `rights_status`는 서버가 결정한다. 모델은 해당 상태를 지정할 수 없다.
`verified`만 자동 업로드한다. `needs_review`, `rejected`는 업로드하지 않는다.
등록 성공 자체는 재사용 허가가 아니다.

| reuse_basis_type | 자동 verified 요건 |
|---|---|
| creative_commons | 원본 페이지의 해당 이미지 블록에 권리자, CC BY / BY-SA / BY-ND 4.0 이름과 실제 CC 라이선스 링크가 있고 attribution_text가 있음 |
| public_domain | 해당 이미지에 권리자/제공자와 Public Domain / CC0 표시 및 CC0 또는 Public Domain Mark 링크가 있음 |
| manufacturer_media_kit | 해당 이미지의 권리자와 명시적인 위키 재사용/재배포 허가 문구가 원문에 있음 |
| explicit_permission | 해당 이미지에 적용되는 공개 허가 기록과 위키 재사용/재배포 허가 범위가 원문에 있음 |
| user_owned | 모델 인자로는 확인하지 않음. 추가 정보 elicitation에서 사용자가 저작권 보유 및 SFFWiki 재사용 허용을 직접 선언하면 확인 가능 |
| unknown | needs_review |

기본 자동 검증기는 보수적이다. 지원하지 않는 CC 버전, 이미지별 적용 범위가 불분명한
사이트 전체 footer 라이선스, 비공개 허가서, 출처 요청 실패 등은 needs_review로 남긴다.
이는 법적 불허 판단이 아니라 자동 검증 근거 부족을 뜻한다. 공개 원본에 적용 범위를
명확히 표시한 뒤 다시 등록하거나, 권리를 보유한 사진을 직접 첨부할 수 있다.
사용자 소유 선언은 법적 소유권의 독립적인 증명이 아닌 해당 사용자의 기록된 선언이다.

## CC 저작자 표시와 변경

File: 설명에는 대상 제품/이미지 식별, 원본 페이지 및 이미지 URL, 저작자/권리자,
라이선스 이름/URL, 이용 근거, attribution_text, 변경 여부, 확인일, SHA256을 기록한다.
저작자가 제공한 추가 크레딧, 저작권 고지, 이전 변경 표시 및 면책 고지는
attribution_text에 보존한다. 현재 외부 경로는 원본 바이트를 그대로 업로드하므로
서버 변경은 `none`이다. 기존 변경 내역이 있으면 attribution_text에 함께 기록한다.

NC는 위키 운영의 상업성에 관한 자동 판단 없이 review로 남긴다. ND 원본은 변경 없이
사용한다. 이 경로는 리사이즈, crop, 재인코딩을 구현하지 않는다. 향후 변환을 도입할
경우 단순 기술적 포맷 변경과 adaptation을 구분하고, 실제 변경 내역 및 라이선스의
제한을 검토해야 한다. SA 원본의 라이선스도 그대로 유지한다.

CC BY 4.0의 표시 의무는 [공식 deed](https://creativecommons.org/licenses/by/4.0/)를,
ND의 adaptation 제한과 포맷 변경 설명은
[CC BY-ND 4.0 deed](https://creativecommons.org/licenses/by-nd/4.0/)를 따른다.

## canonical provenance

`mwclient==0.10.1`은 `Site.upload(..., description=..., comment=...)`를 지원하며
description을 업로드 API의 `text`로 전달한다. 새 파일은 바이트와 설명을 함께 보낸 뒤
설명을 다시 읽어 확인한다. 중복 파일이면 기존 파일을 재사용하고, 필요한 설명이 없을
때 기존 설명을 보존하며 baserevid로 설명을 추가한다. 프로덕션 틀은 자동 생성하지 않는다.

바이트 업로드 상태(`upload_status=uploaded/reused`)와 설명 상태
(`provenance_status=written/failed`)를 구분한다. 설명 기록이 실패하면
`status=failed`, `error_code=provenance_write_failed`이고 filename을 보존한다.
imageinfo는 별도로 검사한다. 검증된 경우 `file_status=verified`도 반환한다.
모든 외부 이미지에 설명 기록을 요구하므로, CC attribution이 필요한 파일도 설명 실패를
성공으로 간주하지 않는다. 파일을 자동 삭제하거나 기존 파일 바이트를 덮어쓰지 않는다.

제품 문서의 `== 출처 ==`에는 필요할 때 다음과 같이 보조 크레딧을 추가할 수 있다.
`update_wiki_page`의 new_wikitext에 기존 출처를 보존하며 추가한다.

```wiki
== 출처 ==
* 대표 이미지: [https://cooling.tklab.club/tests/O076 원본 페이지] — TK Lab, CC BY 4.0
```

이 링크만으로 rights_status를 통과시키지 않는다. 동일 파일을 여러 문서에 사용해도
canonical 저작권 메타데이터는 File: 설명 페이지다.

## 차단된 원본과 감사 기록

403, 468, 사설 IP, 사설 IP redirect는 `source_blocked`로 실패한다. CAPTCHA HTML은
이미지 검사를 통과하지 못한다. bot protection, CAPTCHA, 인증 및 IP 제한을 우회하지 않는다.
다른 제조사 media/press 다운로드, 공개적으로 접근 가능한 동일 원본, 라이선스를 확인한
제3자 사진, 사용자 첨부 사진, 이미 위키에 존재하는 검증된 파일만 fallback으로 쓴다.
각 외부 fallback은 별도로 rights 검증을 거친다. 차단 해제는 저작권 허가가 아니다.

SQLite image_candidates는 candidate_id, owner, product_id, source_page_url, image_url,
sha256, rights_holder, reuse_basis_type, license_name, license_url, attribution_text,
rights_status, rights_evidence, wiki_filename, uploaded_at, provenance_status를 저장한다.
OAuth 토큰, 위키 쿠키, ChatGPT 임시 파일 URL은 이 감사 테이블에 저장하지 않는다.
임시 URL은 외부 후보 등록에서 거부하며 요청 로그에서도 제거한다. 기존 토큰/쿠키
redaction은 유지한다. DB와 로그 접근 권한/보존 정책은 기존 운영 정책을 적용한다.
