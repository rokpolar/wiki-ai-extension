# 대표 이미지 업로드 변경과 회귀 검증

## 원인과 승인 흐름

기준: clone 시 최신 origin/main `9593b97`.

기존 외부 후보 등록은 바이트 검사와 candidate_id 생성을 성공했지만, 업로드가
ask_external_upload → ctx.elicit에 의존했다. 세션 왕복을 제공하지 않는 ChatGPT 호출은
`approval_unavailable`로 종료되어 MediaWiki에 도달하지 못했다. 기존 첨부 업로드도
같은 문제였다. 제공된 correlation ID는 운영 로그 접근 없이 코드 원인 분석에만 참고했다.
해당 운영 요청을 직접 조회하거나 재실행하지 않았다.

| 단계 | 이전 | 변경 후 |
|---|---|---|
| 후보 | 이미지 검사, pending_review | 이미지 검사/SHA256 + 이미지별 권리 근거 대조 |
| 권리 상태 | 업로드 승인 dialog의 rights_reviewed boolean | 별도 rights_status=verified/needs_review/rejected |
| 실행 확인 | host write 보호 + 서버 일반 업로드 elicitation | host의 앱 권한/write 보호 |
| 추가 정보 | 실행 확인과 혼합 | review_image_candidate_rights에서만 라이선스/소유권 추가 정보 입력 |
| 업로드 | dialog allow 필수 | write scope/사용자 권한/rate limit/owner/verified rights 검사 |
| 바이트 | 재다운로드/hash 비교 | 유지, SHA256 누락도 거부 |
| 파일 설명 | 작업 요약만 | 원본 출처/권리자/라이선스/변경/SHA256 기록 및 재조회 |
| 문서 | 모델이 사진 필드 수정 | update_wiki_page의 선택 인자로 빈 필드만 삽입 및 최종 검증 |

OpenAI 공식 문서는 write annotation이 클라이언트 보호를 돕지만 서버 인증/검증을
대체하지 않는다고 설명한다. elicitation은 원래 tool call에 없는 추가 구조화 정보를
입력받는 용도다. 이 변경은 일반 사진 실행 확인을 host에 맡기고 서버 정책은 유지한다.

- [MCP server: annotations / elicitation](https://developers.openai.com/plugins/build/mcp-server)
- [Tool annotations](https://developers.openai.com/plugins/plan/tools)
- [Host confirmations / defense in depth](https://developers.openai.com/plugins/guides/security-privacy)
- [App permission controls](https://developers.openai.com/plugins/changelog)

register_external_image도 후보를 영속 저장하므로 read-only 대신 write/open-world로
표시했다. upload_image_candidate는 readOnlyHint=false, destructiveHint=false,
openWorldHint=true이다. 기존 파일 덮어쓰기/경고 무시는 하지 않는다.
update_wiki_page는 destructiveHint=true와 revision locking을 유지한다.
프로필 server_version과 MCP 버전은 0.3.0이다.

## 호환성과 migration

기존 upload_representative_image 인자/반환값은 provenance 미지정 시 str/None으로 유지한다.
외부 후보 호출은 필수 provenance를 넘겨 filename, upload_status, provenance_status 객체를
받는다. 첨부 경로는 nullable하다. 기존 register 인자도 유지하지만, 새 권리 메타데이터가
없으면 needs_review로 분류한다. 예전 review_status는 호환/감사를 위해 보존하며 허가로 쓰지 않는다.

SQLite에 additive migration이 필요하며 store.connect가 누락된 열을 자동 추가한다.
새 열: reuse_basis_type, license_name, license_url, attribution_text, rights_status,
rights_evidence, changes, provenance_status, uploaded_at. 기존 행은 unknown/needs_review로
초기화한다. 기존 approved_by_user를 verified로 승격하지 않는다. 배포 전에 PLUGIN_DB_PATH
볼륨을 백업하고 서버를 중지/재시작하여 migration을 실행한다. 구버전으로 rollback해도
추가 열은 보존하되 구버전의 elicitation 의존 동작이 다시 적용됨에 주의한다.

기존 파일명을 변경하지 않는다. 새 외부 파일명은 제품명 + 원본 이름 + 짧은 SHA256을
우선하며 이미 원본 이름에 모델명이 있으면 반복하지 않는다. UTF-8 바이트 길이 제한,
충돌 재시도, 중복 파일 재사용, 삭제 이력 경고 거부를 유지한다.

구식 attachment 사전 승인 API는 호환상 남기지만 현재 인터랙티브 사진 업로드의 실행
조건으로 쓰지 않는다. Work 초안 게시/게시 사전 승인 정책은 이번 사진 수정 범위 밖이며
기존 publish_wiki_draft의 elicitation 정책은 유지한다. 기존 제품에 대표사진을 추가하는
흐름은 update_wiki_page로 직접 진행하도록 서버 안내문을 수정했다.

## 실제 출처 fixture

2026-10-05 읽기 전용 확인:

- [Thermalright AXP90-X47 FULL](https://www.thermalright.com/product/axp90-x47-full/):
  Product Images Pack 및 리뷰에 적합하다는 안내를 확인했다. 위키 재배포의 명시적 범위는
  이 문구만으로 확정하지 않아 needs_review로 남긴다. 1500×1500 PNG는 사용자 제공 관측
  크기를 합성 테스트 바이트로 재현한다.
- [TK Lab O076](https://cooling.tklab.club/tests/O076): 원문 HTML의 M319 사진 블록에서
  CC BY 4.0, TK Lab 크레딧, 해당 사진 원본 링크를 확인했다. 회귀 fixture는 해당 블록의
  최소 추출본이며, 생산 candidate_id를 하드코딩하지 않는다. full-image HTML은
  원본 크기 5712×4284를 표시하지만 display URL의 실제 응답은 WebP 1600×1200,
  189832 bytes였다. 이 CC BY 4.0 display 바이트를 크레딧/출처/라이선스/SHA256과 함께
  저장하여 네트워크 없는 실제 회귀 fixture로 사용한다. 과거 후보와 SHA256이 같다고
  가정하지 않으며 새 후보를 생성해 검사한다.

테스트는 실제 DNS/HTTP를 차단한다. 제품 동일성/화질 선택은 별도 사람/모델 검토가
필요하며 라이선스 자동 검증이 해당 제품의 적합성까지 증명하지 않는다.

## ChatGPT 실측 절차

실제 ChatGPT와 MediaWiki를 연결한 end-to-end 검증은 아직 실행하지 않았다. 이 작업은
프로덕션 SFFWiki 문서/파일을 수정하지 않았고 서버 배포도 하지 않았다.
배포 검증은 별도 mock MediaWiki 또는 명시적으로 지정한 테스트 위키/테스트 페이지에서만 한다.

1. 테스트 서버에 새 코드를 배포한다. DB 백업/볼륨 유지, PLUGIN_BUILD_COMMIT 주입,
   plugin 프로세스 재시작 후 get_profile에서 server_version=0.3.0과 새 도구를 확인한다.
2. ChatGPT Plugin Refresh / 앱 업데이트 후 새 대화를 시작한다. 도구 정의가 남아 있으면
   다시 연결한다. 앱 권한을 “변경 전 확인”/“항상 확인”으로 설정하여 host 확인을 관찰한다.
3. wiki:write와 실제 edit/upload 권한이 있는 테스트 계정으로 연결한다.
   사진 필드가 비어 있는 테스트 제품 문서에 “이 제품 문서에 대표사진 추가해줘”라고 요청한다.
4. register_external_image에 이미지별 CC BY 4.0 출처, rights_holder, reuse_basis_type,
   license_name, license_url, attribution_text를 넣는다. status=validated 및
   rights_status=verified를 확인한다. 실제로 받은 candidate_id를 사용한다.
5. upload_image_candidate를 호출하고 host write 확인을 수락한다. 서버의 별도
   “업로드할까요?” elicitation은 없어야 한다. elicitation 미지원 환경에서도 verified 후보는
   업로드되어야 한다. filename, mime, width, height, source_page_url, license,
   status=verified, provenance_status=written을 확인한다.
6. check_wiki_file로 실제 파일을 확인한다. File:<filename> 설명에서 원본 페이지/이미지,
   권리자/CC 링크/크레딧/변경 표시를 읽는다.
7. get_wiki_page로 최신 revision_id와 인포박스 틀 이름을 확인한다.
   update_wiki_page에 동일 revision, 기존 전체 new_wikitext,
   representative_image_filename=<verified filename>, template_name을 넣는다.
   필요하면 new_wikitext의 출처에 보조 크레딧도 추가한다.
8. saved=true, status=verified, image_verified=true, infobox_image_referenced=true를
   확인한다. check_wiki_file 및 get_wiki_page를 다시 호출해 최종 파일과 |사진=을 확인한다.
9. 테스트 위키에서 기존 사람 사진이 있으면 existing_image_preserved로 저장하지 않는지,
   다른 편집 후 낡은 revision이면 충돌로 저장하지 않는지 검사한다.
10. read-only OAuth/권한 없는 계정, unknown/NC 권리, 바뀐 원본 SHA256, 차단된 원본,
    설명 기록 실패를 mock으로 재현한다. 미확인 후보/설명 실패 파일은 자동 삽입하지 않는다.

host 확인에서 거부한 호출은 서버 업로드 도구를 실행하지 않아야 한다. Annotation이 있다고
확인 창이 항상 표시되는 것은 아니므로 실제 계정/워크스페이스 앱 권한 정책도 기록한다.

## 로컬 검증

실행 환경: 격리된 .venv, Python 3.11.16, 저장소 requirements-dev.txt.
검증 명령과 최종 결과는 아래 표에 기록한다. frontend 변경은 없다.

| 명령 (backend에서 실행) | 결과 |
|---|---|
| ../.venv/bin/ruff check . | All checks passed |
| ../.venv/bin/ruff format --check . | 155 files already formatted |
| ../.venv/bin/python -m pytest -q | 450 passed, 1 warning, 2.11s |

추가 테스트는 권리 종류/NC/출처만 존재/권리자 누락/소유 선언, OAuth scope/승인계정/owner/rate limit,
elicitation 미지원, 원본 변경/invalid_image, 중복 파일 재사용, imageinfo/설명 기록 실패,
설명 injection, 403/468/사설 IP/redirect/CAPTCHA, 임시 URL redaction, legacy migration,
빈 사진 삽입/기존 사진 보존/revision conflict/최종 참조/URL 거부/write annotation을 다룬다.

경고 1개는 기존 Starlette TestClient의 anyio BlockingPortal alias deprecation이다.
`git diff --check`도 통과했다. 실제 ChatGPT UI/host 확인은 위 절차의 배포 후 검증으로 남아 있다.
