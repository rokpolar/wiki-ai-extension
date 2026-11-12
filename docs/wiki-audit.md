# 문서 품질 감사

기존 일반 문서를 읽어 품질 문제를 찾습니다. 위키와 DB에 쓰지 않습니다. 결과는 검토 근거이며 수정 승인이 아닙니다.

## 현재 작업 범위 — 2026-11-13

[주간 계획](sffwiki-week-plan-2026-11-13.md)에 따라 구조와 제품명만 점검한다. 아래는 도구의 전체 기능 설명이며, 사양·출처·이미지 검사를 실행하라는 계획이 아니다. 현재 작업에서는 `--check-sources`와 이미지 후속 조회를 실행하지 않는다. 선택 검사 기능이 없으면 기존 원문에서 구조 파싱·이름 대조만 수행한다. revision은 점검 조회 및 구조/이름 변경·편집 충돌에만 사용한다.

## 실행

`plugin` 컨테이너에서 실행합니다. 공개 API만 읽으므로 `MW_SITE_URL`과 `MW_PUBLIC_URL`을 위키 주소로 지정하면 로컬에서도 실행할 수 있습니다.

```bash
python -m app.cli.audit_wiki_pages --output audit.json --markdown audit.md
python -m app.cli.audit_wiki_pages --category psu --output psu.json
python -m app.cli.audit_wiki_pages --title "DAN C4-SFX"
python -m app.cli.audit_wiki_pages --output new.json --compare-to old.json
```

JSON 보고서에 run ID, 검사 당시 revision, 정책·스키마·서버 버전이 남습니다. 감사 기록은 이 파일로 보관하고 이전 파일과 비교합니다. `findings_hash`가 같으면 두 실행의 결과가 같습니다.

MCP의 `audit_wiki_pages`는 같은 검사를 한 번에 50건까지 실행합니다. 쓰기는 없습니다. 출처 접속 검사는 시간이 오래 걸려 CLI에서만 지원합니다.

## 결과 읽기

검사 묶음은 `identity`, `infobox`, `sources`, `source_links`, `body`, `images`, `image_model`, `structure`입니다.

| 검사 상태 | 뜻 |
|---|---|
| `ok` | 검사했고 문제가 없다 |
| `issue` | 검사했고 문제가 있다 |
| `not_applicable` | 이 문서에 해당하지 않는다 |
| `not_checked` | 검사하지 못했다. 문제가 없다는 뜻이 아니다 |

| 문서 상태 | 뜻 |
|---|---|
| `issues` | 참고 수준(`info`)을 넘는 문제가 있다 |
| `passed` | 수행한 검사에서 문제가 없다 |
| `passed_with_gaps` | 문제는 없지만 읽지 못한 검사가 있다 |
| `not_checked` | 문서나 인포박스를 읽지 못했다 |
| `excluded` | 테스트 표시가 있어 제품 검사에서 제외했다 |
| `not_applicable` | 제품 문서가 아니다 |

`priority_score`는 심각도 가중치의 합입니다(높음 8, 중간 3, 낮음 1, 참고 0). 같은 문제는 문서·코드·대상 칸으로 묶어 `fingerprint`로 구분합니다. revision이 바뀌어도 같은 문제로 비교됩니다.

## 판정 기준

- 본문 길이는 참고 지표입니다. `BODY_THIN`은 `info`이며 실패가 아닙니다.
- 테스트 문서는 `<!-- sffwiki:filter-test -->`, `문서 상태=test`, 같은 뜻의 명시적 표시로만 판단합니다. 제목만 테스트처럼 보이면 `UNMARKED_TEST_PAGE`로 알리고 제외하지 않습니다.
- 파일 권리는 `File:` 문서에 적힌 근거만 봅니다. 출처와 라이선스가 모두 있으면 `documented`, 아니면 `insufficient`입니다. `insufficient`는 권리가 없다는 판정이 아니며, `documented`도 업로드 허가가 아닙니다.
- 이미지와 모델의 일치는 자동 판정하지 않습니다. `image_model`은 `needs_visual_review`로 남습니다.
- 출처 접속은 404·410만 문제로 봅니다. 403·429·5xx·시간 초과는 `not_checked`입니다.
- 언어 혼합, 반복 문장, 버전 표현은 결정적 신호입니다. 내용 판단은 사람이나 모델이 합니다.
- SFX·SFX-L 크기는 W 125 mm, H 63.5 mm(±3 mm)와 비교합니다. `validate_document`도 같은 규칙을 씁니다. 값을 바꾼 경우에는 오류, 기존 값을 유지한 경우에는 경고입니다.

## PSU 보완

보고서의 `research`에 문서별로 비어 있는 칸(`missing_fields`)과 본문에서 다룰 주제(`body_topics`)가 나옵니다. +12V 출력, ATX 규격, PCIe 전원 규격은 PSU 틀에 칸이 없으므로 출처와 함께 본문에 적습니다. 값을 찾지 못하면 비워 둡니다.

실제 수정은 보고서를 근거로 문서별 승인을 받은 뒤 `prepare_document`부터 시작하는 기존 게시 흐름으로 진행합니다. 수정 후 감사를 다시 실행해 `--compare-to`로 해결 여부를 확인합니다.
