# 제품 필터·비교·탐색 개선 검토

2026-10-23, 운영 반영 및 비로그인 브라우저 확인 완료. 코드 기준은 `a6aa6936f91ec082d9f09458d7919146f351e7cb`에서 시작한 `fix/product-filter-explorer`이다.

## 문제별 원인과 변경

| 문제 | 확인한 원인 | 변경과 확인 결과 |
| --- | --- | --- |
| Meshlicious CPU/GPU 3mm | 일반 숫자 파서가 문장 첫 슬롯 수를 치수로 사용 | 단위·축·구성을 구분. 3슬롯은 CPU 73/GPU 332mm, 4슬롯은 CPU 53/GPU 336mm. GPU 배플 미포함 조건을 두 구성에 보존 |
| C4-SFX GPU 3.7mm | 첫 숫자 3.7 Slot을 길이로 사용 | 길이 336, 높이 138, 너비 72mm, 슬롯 3.7을 별도 필드로 저장 |
| LP-P6 GPU 4,060mm | 4060LP/5060LP 모델명을 숫자로 추출 | 길이 수치를 제거. 카드·비교표는 미확인, 숫자 필터는 제외, 정렬은 확인된 값 뒤에 배치 |
| 서로 다른 구성의 허위 호환 | 제품별 최대값만 보유 | `configurations`의 한 행에서 CPU/GPU/슬롯/배플 조건을 모두 만족해야 함. 정렬용 최대값은 검색의 호환 판정에 사용하지 않음 |
| DDR5에서 7800X3D 제외 | DDR5 UDIMM, 채널·속도 설명 전체가 한 태그 | 메모리 세대와 모듈 규격을 별도 표준 태그로 저장. 실제 7800X3D가 DDR5 결과에 포함 |
| 제조사·보드 규격 표기 차이 | 원문을 그대로 태그 또는 구분자로 분할 | 명시한 별칭으로 Intel/AMD, ITX/mITX/Mini-ITX, mATX/Micro ATX 등을 정규화. DDR5/LPDDR5/GDDR5, DTX/Mini-DTX/Deep-ITX는 구별. 원문 설명 보존 |
| 449 USD를 원으로 검색 | 일반 숫자와 override의 원 단위 결합 | 금액·통화·기준·날짜를 분리. USD 출시가격 수치 키와 KRW 출시가격 수치 키가 다름. 환산 없음 |
| 시험 문서 노출 | 제품 틀을 사용한 모든 문서를 제품으로 수집 | 기존 시험 제목 15개와 명시한 시험 분류를 제외. 55→40개, 13개 부품군 갱신 |
| LP-P6 설명 충돌 | V2 사양표의 5060LP와 본문의 장착 불가 설명 충돌, 출처 없음 | 원래 나머지 문장은 보존. GPU 항목과 해당 본문에서 V2의 5060LP 호환성·최대 길이를 미확인으로 표시 |
| 소개·정책 링크 | 연결 문서가 존재하지 않음 | 소개 작성. 개인정보처리방침·면책 조항은 미게시 초안을 준비하고 빈 문서로 가는 푸터 링크를 임시로 숨김 |
| 비로그인 분류 탐색 | 읽기 전용 특수 문서까지 허용 목록 밖에 있었음 | Categories/Allpages만 추가. 대문과 주 메뉴에 탐색 연결, 주요 분류 7개의 안내 페이지 생성. PHP OPcache의 변경 감지가 꺼져 있어 Apache graceful reload 후 실제 비로그인 접근 확인 |
| 긴 비교 설명 | 내용에 따른 자동 표 너비 | 고정된 제품 열, 줄바꿈, 원문 설명 펼치기, 표 내부 가로 스크롤. 데스크톱 제품 열 약 274px로 동일, 모바일 224px로 동일 |
| 검색 진입과 상태 | 검색창이 필터 패널 내부에 있음, 상태 안내 부족 | 검색창 상시 노출, 대문 제품 검색·주요 부품 링크, 읽을 수 있는 로딩/빈 결과/초기화 상태, 부품군 요청 역전 방지 |

정규화는 `product_specs.py`에서 한 번 수행한다. `index_builder.py`와 `facets.py`가 같은 정규화 결과로 카드, 필터, 정렬, 비교표 데이터를 만든다. API `num`은 정렬용 대표값, `values`는 확인한 모든 값, `tags`는 표준값, `details`는 원문, `prices`는 통화별 가격, `configurations`는 케이스 장착 조합이다. 필터 범위의 최솟값도 구성 전체의 실제 값에서 계산한다.

## 검증

- 백엔드 `pytest`: 43개 통과. 공개 문서 원문 fixture로 세 케이스, 7800X3D, 가격, 별칭, 시험 문서 제외, 범위와 카드 정합성을 확인했다.
- 프런트엔드 `vitest`: 12개 통과. RAM SKU 기존 회귀, Meshlicious의 서로 다른 구성 결합 거부, 배플 조건, LP-P6 숫자 제외, 미확인 정렬, 통화 분리 검증.
- `svelte-check`: 오류 0, 경고 0. Vite 빌드 성공. 변경 Python 파일 Ruff 검사 통과.
- 기존 GitHub Actions의 `filter-extension` 작업에 이 테스트들이 포함된다. 이번 검증은 로컬에서 수행했으며 원격 CI 실행 결과를 주장하지 않는다.
- 최종 실제 API에서 `format_version=3`, 13개 그룹 합계 40개와 주요 오류 사례를 assertion으로 재확인했다. [최종 API 응답](evidence/production-api-after.json).
- 실제 비로그인 브라우저: DDR5를 선택해 7800X3D와 449 USD 표시 확인. Meshlicious 검색+CPU 최솟값 70+GPU 최솟값 335에서 0개. 모바일 초기화 후 정상 목록 복구. 테스트 문서만 있던 DRAM은 공개 제품이 없다는 별도 안내를 표시한다.
- 데스크톱의 문서 너비 1265px와 모바일 375px에서 필터·비교표·빈 결과·로딩 상태를 확인했다. 모바일 비교표는 제품 열 224px, 항목 열 112px이며 문서 자체의 가로 넘침은 없었다. 브라우저 뷰포트 검사이며 실제 휴대전화에서 시험한 결과는 아니다.
- 대문→분류 목록→케이스 분류의 14개 문서를 비로그인으로 탐색했다. 소개 연결과 정책 푸터 숨김도 확인했다.

검증 명령:

```sh
python -m pytest -q filter-extension/backend/tests
cd filter-extension/frontend
npm run check
npm test
npm run build
```

[데스크톱 비교표](evidence/production-desktop-compare.png) · [모바일 비교표](evidence/production-mobile-compare.png) · [모바일 DDR5](evidence/production-mobile-ddr5.png) · [모바일 빈 결과](evidence/production-mobile-empty.png)

## 데이터 변환 검토와 색인

[전체 변환 검토표](conversion-review.json)는 공개 원문 스냅샷을 이전 색인과 새 색인에 적용한 제품별 수치·태그 변화를 기록한다. 시험 문서 15개 제외와 모든 변경 행을 검토했다. 원문 fixture의 리비전은 `backend/tests/fixtures/public-products.json`에 있다. LP-P6의 실제 문서 편집은 이후 리비전 302로 반영했으며 길이 미확인 판정은 같다.

축 이름이 없는 `140 × 325 × 65 mm`, 조건별 값의 관계가 명시되지 않은 설명은 첫 숫자를 임의로 길이로 사용하지 않는다. 이 때문에 일부 기존 수치가 미확인으로 바뀐다. 예를 들어 Fractal Terra/North/Ridge, LP-P8, FormD T1 등 복잡한 치수 설명은 [변환 검토표](conversion-review.json)의 원문과 함께 후속 구조화 대상으로 남겼다. 원문 정보 자체를 삭제한 것은 아니다.

운영 그룹별 개수: CPU 2, CPU쿨러 4, Fan 1, Laptop 0, MiniPC 0, Monitor 1, Motherboard 7, PSU 3, SSD 0, TabletPC 0, GPU 8, DRAM 0, Case 14.

캐시 키는 `filter:v3:*`로 분리했다. 배포 전에 새 키를 준비했고, 배포 후 전체 갱신 응답 `refreshed=13,total=13,failed=[]`를 확인했다. 최종 보정 후에도 모든 그룹을 다시 구성했다.

## 성능 측정

먼저 변경 전 운영 서버의 warm API를 측정했다. CPU 응답 본문 10,152B/3.18ms, Case 22,740B/4.40ms였다. 이는 서버 내부 loopback 단일 표본이며 사용자 페이지 로딩 시간이 아니다. 이 결과에서 서버 API 병목은 확인하지 못했다.

브라우저 비교는 같은 공개 문서 입력을 두 빌드에 재생한 loopback 환경에서 3회 수행했다. 각 그룹 API에 똑같이 150ms 지연을 넣어 로딩 상태를 확인했다. 아래 시간은 최초 스크립트 시작 또는 부품군 변경부터 카드 표시 후 두 animation frame까지이며, API 대기와 렌더링을 포함한다. 순수 렌더링 CPU 시간이나 실제 사용자 네트워크 속도를 뜻하지 않는다.

| 경로 | API 요청 수 이전→수정 | API 본문 B 이전→수정 | ResourceTiming 전송 B 이전→수정 | 표시 시간 중앙값 ms 이전→수정 |
| --- | --- | --- | --- | --- |
| 최초 CPU 진입 | 2→2 | 12,306→10,238 | 12,906→10,838 | 195.8→189.0 |
| CPU→Case 변경 | 1→1 | 24,281→33,237 | 24,581→33,537 | 188.3→191.4 |

최초 CPU 시간 범위는 이전 188.7–197.9ms/수정 182.5–192.3ms, Case 변경은 이전 185.2–189.3ms/수정 181.1–194.1ms였다. 반복 간 변동이 있으므로 속도 개선 수치로 해석하지 않았다. CPU 본문 감소는 시험 문서 제외의 결과이고, Case 본문 증가는 구성·조건·원문 보존의 비용이다. 전송량과 요청 수는 API만 집계했으며 외부 이미지·폰트·JS/CSS 전체 전송량은 이 표의 범위 밖이다. [원시 측정](evidence/controlled-browser-metrics.json).

실제로 확인한 병목이 없어 캐시 정책이나 전송 구조의 성능 최적화는 추가하지 않았다. 잘못된 수치와 오래된 응답 노출을 방지하는 수정은 정확성을 위한 것이다.

재현 도구는 `scripts/serve-review.py`다. 이전 정적 빌드는 기준 커밋의 `filter-extension/backend/static`을 별도 경로로 꺼내 사용한다. 두 데이터 입력은 `reports/fixtures/products-before.json`, `reports/fixtures/products-after.json`이다. 이 fixture는 당시 공개 원문을 고정한 입력이며 운영 DB와 연결하지 않는다.

## 운영 반영과 복구

[배포 파일 해시](evidence/deployment-hashes.json)로 테스트한 소스·정적 파일 9개와 운영 파일의 일치를 확인했다.

필터 컨테이너 `filter_extension_api`만 재시작했다. 해당 backend bind mount에 변경한 Python 모듈, CPU/Case/GPU override, 빌드한 정적 파일을 반영했다. MediaWiki는 분류 읽기 설정 반영을 위해 Apache graceful reload를 수행했다.

서버의 `/home/ubuntu/backups/product-explorer-20261023/`에 이전 backend와 LocalSettings.php를 보관했다(디렉터리 700, 백업 파일 600). 이전 v2 캐시와 기존 해시 정적 파일은 운영 서버에 보존했다. 저장소에는 재현 가능한 최신 빌드 산출물만 포함한다. 코드 복구는 해당 백업 복원 후 필터 컨테이너 재시작, 분류 설정 복구는 LocalSettings.php 백업 복원 후 Apache graceful reload로 수행할 수 있다. 문서 변경은 위키 편집 이력으로 되돌릴 수 있다.

[문서 변경 전후](wiki-content/revision-edits.json), [게시한 소개](wiki-content/about.wiki), [대문](wiki-content/main-page.wiki), [문서 리비전 기록](wiki-content/pages-after.json)을 함께 저장했다. 읽기 전용 허용 목록 변경은 `ops/allow-reader-browse.py`로 재현할 수 있다.

## 남은 미확인 사항

1. LP-P6 V2의 5060LP 호환성·최대 GPU 길이: 버전별 제조사 사양이나 실제 장착 출처가 필요하다. 호환·비호환 중 어느 쪽도 확정하지 않았다.
2. 축 이름이나 조건 연결이 없는 치수: 숫자 추측 대신 미확인이다. 여러 자유 형식 조건을 모두 구조화한 파서는 아니며, 명시적인 슬롯 구성만 조합 검색에 사용한다.
3. Meshlicious의 본문에만 있는 배플 포함 수치 342/346mm는 현재 인포박스 기반 색인에 넣지 않았다. 현재 검색 가능한 두 구성에는 배플 미포함 조건이 명시된다. 배플 포함을 확인한 것으로 검색되지 않는다.
4. 개인정보처리방침·면책 조항: [미게시 초안](policy-drafts.md)을 준비했다. 운영자 연락처, 실제 로그·보유기간, 위탁·이전 등 미확인 항목을 확정하고 문안을 검토해야 한다. 최종 정책으로 게시하지 않았다.
5. 성능 수치는 위 조건의 관측값이다. 실제 사용자 환경의 전체 요청·전송량·렌더링 프로파일과 장치별 성능 개선은 확인하지 않았다.
