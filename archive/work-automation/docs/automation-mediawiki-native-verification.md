# SFFWiki 서버 검증 기록 — 2026-10-25

구현 브랜치는 `refactor/automation-mediawiki-native`, 기준 커밋은 운영 `0.11.0 / bbca611e1e12cccdf5da3dbce1b8e697c8b06f44`다. 기존 `feat/work-seed-automation` 작업 폴더의 변경은 보존했다.

변경 계약과 전환 절차는 [기능·실행 안내](automation-mediawiki-native.md), 기계 판독 결과는 [서버 검증 JSON](evidence/native-automation-server-20261025.json)에 있다.

## 검증 환경과 결과

SFFWiki 서버 `/home/ubuntu/validation/automation-mediawiki-native-20261025`에서 별도 compose 프로젝트를 사용했다. 운영 MediaWiki 이미지와 설치된 확장 파일을 복사했고 새 MariaDB·Redis·SQLite 볼륨을 사용했다. 운영 문서·DB·설정·볼륨은 변경하지 않았다.

실제 버전은 MediaWiki 1.45.3, Cargo 3.9.1, PageForms 6.0.7, TemplateData 0.2.0, ParserFunctions 1.6.1이다.

| 검사 | 결과 |
|---|---|
| 백엔드 전체 회귀 검사 | 937 passed |
| 그 뒤 변경한 게시·수집·호환 계약 관련 검사 | 142 passed |
| 최종 운영 스크립트·수집·공용 초안 관련 검사 | 86 passed |
| 최종 공용 초안·자료 수집 검사 | 27 passed |
| 별도 구성 표·일반 HTML 추출 추가 검사 | 50 passed |
| Web·Work·Codex 실행기 계약·복구 | 102 passed, 25 subtests passed |
| Firefox 확장 JavaScript | 55 passed |
| 제품 필터 회귀 검사 | 86 passed |
| 프런트엔드 | 28 passed, Svelte 오류 0·경고 0, 빌드 성공 |
| 자료 수집 의존성 감사 | 알려진 취약점 없음 |
| 최종 소스 대조 | 생성 보고서를 제외한 서버와 작업 폴더 593개 파일 SHA-256 일치 |

전체 937개 검사는 최종 보완 전 스냅샷에 해당한다. 이후 변경한 경로는 표의 관련 검사로 다시 확인했다. 중복되는 검사 수를 합산하지 않는다. Ruff·형식 검사·공유 제품 투영 스키마 검사·shell 문법 검사와 git diff 검사도 통과했다.

실제 위키 API로 확인한 항목:

- 공개 초안 생성, parse/compare 미리보기, 최종 게시 및 같은 요청 재시도.
- 초안 저장과 최종 게시 응답을 각각 유실시킨 뒤 작성자·표식·부모 revision·내용 hash로 복구. 각각 실제 쓰기 1회였고 최종 게시 revision은 23, 원본 초안 revision은 22였다.
- 다른 계정의 초안 편집을 감지하고 기존 검증 revision 사용 차단.
- 인포박스 부피를 12.34 L로 수동 수정한 뒤 현재 위키 읽기와 실제 필터 인덱스가 이 값을 사용함을 확인. 오래된 정규화 투영을 우선하지 않았다.
- Cargo 제품 목록과 필터 인덱스에서 초안 제외.
- 실제 HTTP receipt 조회의 무인증·잘못된 토큰 거절, 정확한 게시 revision 반환, 본문·출처 제외.
- PageForms로 부피를 12.35 L로 실제 변경하고 정규화 출처 메타데이터·문서 상태·본문이 보존되는지 확인. 최종 revision은 28이었다.

실제 Chromium의 JavaScript 표, Tesseract 이미지 OCR, Poppler 스캔 PDF 처리를 확인했다. 별도 Celery worker가 공개 W3C HTML 자료를 읽어 표 9개·후보 29개를 저장했고 같은 제출 키는 새 작업으로 재전송되지 않았다. 새 키를 생략한 새 조회는 이전 스냅샷에 영구 고정되지 않는다. 모델 API 호출은 없다.

기존 52개 MCP 도구의 입력·설명 계약은 그대로다. prepare_product에 선택 입력 draft_backend를 추가했고 get_wiki_product, start_source_extraction, get_source_extraction을 추가했다. 기존 비공개 초안과 이력 보존, 공개 경로의 비공개 초안 자동 이관 차단도 검사했다.

## 현재 적용 범위

구현·서버 검증까지 수행했다. 운영 서비스는 `0.11.0 / bbca611e`를 유지하며 최종 readiness도 정상이다. 운영 이름공간·틀·Cargo·PageForms 전환과 새 계약 활성화는 아직 적용하지 않았다. 실제 ChatGPT Web·Work·Codex의 모델 세션을 각각 시작한 검사는 수행하지 않았다.

검증 컨테이너는 중지했고 소스·컨테이너·볼륨·원본 로그는 보존했다. 서버 검증 폴더에서 `sudo docker compose start`로 다시 열 수 있다. 원본 로그 묶음은 같은 폴더의 `verification-evidence.tar.gz`이며 백업이나 운영 데이터와 섞지 않았다.
