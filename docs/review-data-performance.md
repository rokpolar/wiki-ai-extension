# 수집 데이터·출처 캐시 전후 성능 측정 (2026-10-24)

기준 커밋 `c88a1ea`의 backend를 `/tmp`에 `git archive`로 격리 추출하고, 현재 작업 트리 backend와 **동일 fixture·동일 반복 수·동일 Python 의존성**으로 비교했다. 실제 운영 DB·위키·모델·외부 네트워크는 사용하지 않았다. 이 자료는 A05의 동기 I/O 분리, A06의 cache hit writer 진입, A10의 선택 제품 조회에 대한 격리 근거이며 운영 p95나 일반적인 개선 배수를 보장하지 않는다.

원시 결과는 다음 두 JSON에 보존했다. 각 호출의 시간 표본, JSON 해독 수·바이트, SQL 실행계획, cache accounting 방식, heartbeat 표본과 실행 thread 판정이 들어 있다.

- [변경 전: c88a1ea](evidence/review-20261024/performance-before-c88a1ea.json)
- [변경 후: 현재 작업 트리](evidence/review-20261024/performance-after-working-tree.json)
- [실행 스크립트](../scripts/bench_collection.py)

## 비교 조건과 출처

- Python 3.12.14, macOS 15.7.9 arm64, SQLite 3.53.1. 양쪽 모두 MCP 2.2.0, FastAPI 0.161.1, Pydantic 2.14.1, jsonschema 4.26.0을 사용했다. **과거 배포 당시 의존성 전체를 복원한 비교는 아니다.** 소스 변경 효과를 같은 현재 runtime에서 관측한 것이다.
- 변경 전 파일은 `git show c88a1ea:backend/...`와 SHA-256이 일치함을 확인했다. 변경 후는 미커밋 작업 트리이며 두 JSON의 `source_sha256`에 dataset/cache/tools 파일 해시가, `script_sha256`에 동일 스크립트 해시가 들어 있다. `git_head_at_run`은 실행 저장소 HEAD라서 두 결과 모두 c88a1ea이며, 변경 후 소스의 커밋 식별자라는 뜻이 아니다. 측정 시작 시각과 실제 backend 경로도 기록했다.
- 각 크기마다 별도 자식 프로세스와 새 `/tmp` SQLite DB를 만들고 종료 시 삭제한다. 제품은 1,000개로 고정하고 snapshot/outcome은 각각 1,000·10,000·100,000개, 제품당 이력은 1·10·100개다. Record·configuration·출처·본문·결과는 같은 `fixture()`가 결정적으로 생성한다.
- cache 원문은 외부 fetch 대신 65,536바이트의 고정 응답이다. worker에서 `socket.getaddrinfo`, `socket.socket.connect`, `socket.create_connection`을 차단해 예기치 않은 네트워크 경로도 실패하게 했다. 실제 인증·권한·위키 쓰기는 수행하지 않는다.
- 각 연산은 준비 실행 1회 후 7회 측정했다. p50은 중앙값, p95는 정렬한 7개 표본의 `ceil(0.95×7)`번째 값이므로 이번에는 최댓값이다. `json.loads` 계측 wrapper와 연결 열기/닫기 비용을 포함한다. 준비 실행은 측정 표본에서 제외한다.
- 변경 전 전체 크기 묶음을 먼저 실행하고 변경 후 묶음을 실행했다. CPU 세부 모델·전원·열 상태·동시 시스템 부하·OS cold cache는 통제하거나 기록하지 않았다. 양쪽을 반복 교차 실행한 통계 실험은 아니다.

## A10: export·status, A06: cache hit 시간

| Snapshot / outcome 수 | 연산 | 전 p50 (ms) | 후 p50 (ms) | 전 p95 (ms) | 후 p95 (ms) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | 지정 제품 1개 최신 export | 4.200 | 1.337 | 4.756 | 1.411 |
| 1,000 | 지정 제품 20개 최신 export | 5.111 | 2.312 | 10.724 | 2.361 |
| 1,000 | 소유자 status 집계 | 53.507 | 3.233 | 61.079 | 3.734 |
| 1,000 | 64 KiB 출처 cache hit | 1.524 | 0.854 | 1.643 | 0.882 |
| 10,000 | 지정 제품 1개 최신 export | 68.544 | 1.433 | 74.580 | 1.548 |
| 10,000 | 지정 제품 20개 최신 export | 68.602 | 2.361 | 76.460 | 2.472 |
| 10,000 | 소유자 status 집계 | 124.945 | 3.849 | 130.674 | 4.190 |
| 10,000 | 64 KiB 출처 cache hit | 1.490 | 0.872 | 1.681 | 0.913 |
| 100,000 | 지정 제품 1개 최신 export | 764.916 | 1.388 | 974.078 | 1.529 |
| 100,000 | 지정 제품 20개 최신 export | 745.410 | 2.380 | 824.463 | 2.531 |
| 100,000 | 소유자 status 집계 | 880.387 | 10.297 | 898.883 | 10.430 |
| 100,000 | 64 KiB 출처 cache hit | 1.485 | 0.869 | 1.745 | 0.886 |

이 fixture의 100,000개 이력에서 단일 제품 export p50은 764.916→1.388ms, 20개 제품은 745.410→2.380ms였다. 변경 전 소스는 owner 전체 snapshot/outcome을 `fetchall()`한 뒤 원하는 제품과 최신본을 Python에서 고른다. 변경 후는 지정 제품·최신 snapshot을 SQL에서 제한한다. 소스 구조와 시간·메모리 관측이 같은 방향을 보이지만 각 내부 단계의 기여도를 별도로 분리한 측정은 아니다.

양쪽 모두 지정 제품 1개/20개 export의 Python JSON 해독은 **4회/80회로 동일**했다. 변경 전도 전체 이력을 모두 JSON 해독하는 것은 아니며, 전체 SQL payload를 읽은 뒤 선택된 Record 등을 해독한다. 따라서 이 비교에서 export 개선을 “JSON 해독 횟수 감소”로 설명하면 틀리다. 반면 status는 변경 전 호출당 4,000회, 변경 후 0회였다. 이 fixture는 최신 제품이 항상 1,000개라서 변경 전 status의 해독 수도 이력 크기와 무관하게 4,000회다. SQLite `json_extract`와 base64 해독은 Python `json.loads` 수에 포함되지 않는다.

실행계획의 변경 전 fallback은 실제 export에서 trace한 snapshot/outcome SELECT 둘 다를 포함하며 `owner=?` index 조회와 정렬용 임시 B-tree를 보여 준다. 변경 후 `_snapshot_selection` 계획은 snapshot 선택 부분만을 대상으로 하며 `owner=? AND product_id=?` covering index와 선택 rowid 조회를 보여 준다. **두 계획의 수집 범위가 다르므로 계획 줄 수를 전후 작업량으로 비교하지 않는다.** outcome 결합·status·동시 writer의 모든 계획을 감사한 자료도 아니다.

### 프로세스 메모리

아래는 각 크기에서 첫 번째 export(지정 제품 1개)가 끝났을 때의 `ru_maxrss`다. fixture 생성과 준비 실행·7회 측정을 포함한 프로세스 누적 최고치이며 호출당 추가 메모리가 아니다. 이후 연산은 앞선 최고치를 물려받으므로 cache hit 메모리 감소로 재해석하지 않는다.

| Snapshot 수 | 전 process peak RSS (MiB) | 후 process peak RSS (MiB) |
| ---: | ---: | ---: |
| 1,000 | 59.09 | 51.58 |
| 10,000 | 104.88 | 55.16 |
| 100,000 | 349.84 | 54.84 |

## A06: cache writer 진입과 논리 저장량

| Snapshot 수 | 전 `BEGIN IMMEDIATE` | 후 `BEGIN IMMEDIATE` | 전/후 cache 항목 | 전 논리 바이트 | 후 논리 바이트 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 8 | 0 | 1 / 1 | 87,473 | 87,473 |
| 10,000 | 8 | 0 | 1 / 1 | 87,473 | 87,473 |
| 100,000 | 8 | 0 | 1 / 1 | 87,473 | 87,473 |

SQL trace 구간은 준비용 hit 1회와 측정 hit 7회다. 최초 가짜 fetch/저장은 그 전에 수행한다. 변경 전에는 hit마다 writer transaction에 진입했고 변경 후에는 0회였다. 이는 transaction 진입 횟수이며 실제 디스크 쓰기 바이트·개별 INSERT/UPDATE/DELETE 횟수를 직접 측정한 것은 아니다.

구버전에는 `source_cache_totals`와 `stored_bytes`가 없으므로 `COUNT(*)`와 `length(CAST(result_json AS BLOB))`로 논리 바이트를 재계산했다. 현재 버전은 totals 메타데이터를 읽고 `SUM(stored_bytes)`와 독립 비교한다. 실제 cache 원문 크기와 SQLite DB/WAL 물리 파일 크기는 이 값과 다르다. 양쪽에 항목 하나만 넣었으므로 **만료 청소·크기 quota·eviction·여러 URL 누적의 효과는 이 수치로 입증하지 않는다.**

## A05: 이벤트 루프 차단 비교

실제 등록된 `create_wiki_page`의 `Tool.run`을 호출하되 `get_template_data`를 100ms 동기 sleep으로, session과 validation을 가짜 객체/실패 결과로 바꿨다. validation에서 `saved=false`로 끝나므로 초안 저장·위키 쓰기·인증 조회를 하지 않는다. 5ms heartbeat를 같은 이벤트 루프에서 예약하고 thread ID도 비교했다. 크기마다 1회 준비 후 7회 측정했으며 DB 크기는 이 probe의 독립 변수는 아니다.

| 동반 fixture 크기 | 전 heartbeat p50/p95 (ms) | 후 heartbeat p50/p95 (ms) | 동기 I/O가 loop thread에서 실행: 전→후 |
| ---: | ---: | ---: | --- |
| 1,000 | 104.989 / 105.698 | 5.648 / 5.662 | 7/7 true → 7/7 false |
| 10,000 | 105.171 / 105.698 | 5.650 / 5.696 | 7/7 true → 7/7 false |
| 100,000 | 105.291 / 105.537 | 5.644 / 5.673 | 7/7 true → 7/7 false |

변경 후에도 tool 전체 경과 시간은 약 100ms 이상의 동기 대기를 포함한다. 관측된 변화는 I/O 자체가 빨라진 것이 아니라 heartbeat가 그 대기에 막히지 않는다는 것이다. 이 probe는 대표 tool 경로만 검사하며 OAuth Redis·filter handler·실제 HTTP timeout, threadpool 포화, 취소 시 쓰기 복구의 전후 성능까지 측정하지 않았다.

## Fixture 생성 비용

| Snapshot / outcome 수 | 전 생성 시간 (s) | 후 생성 시간 (s) | 전 DB 파일 (MiB) | 후 DB 파일 (MiB) |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.096 | 0.085 | 2.77 | 2.81 |
| 10,000 | 0.263 | 0.252 | 24.03 | 24.19 |
| 100,000 | 2.242 | 2.094 | 237.03 | 238.55 |

생성 시간은 bulk INSERT를 포함하며 운영 수집의 validation·권한·임대·위키 쓰기 처리량이 아니다. DB 크기 차이는 schema/index 등의 차이도 포함한다. 파일 크기는 측정 시점의 주 DB 파일이며 WAL·SHM·OS 캐시를 합산하지 않는다.

## 재현과 남은 한계

```sh
baseline_dir=$(mktemp -d /tmp/sffwiki-before-c88a1ea.XXXXXX)
git archive c88a1ea backend | tar -x -C "$baseline_dir"
/tmp/sffwiki-collection-venv/bin/python scripts/bench_collection.py \
  --backend-root "$baseline_dir/backend" --sizes 1000 10000 100000 --repeats 7 \
  --output /tmp/performance-before.json
/tmp/sffwiki-collection-venv/bin/python scripts/bench_collection.py \
  --backend-root backend --sizes 1000 10000 100000 --repeats 7 \
  --output /tmp/performance-after.json
```

측정은 warmed 단일 reader, 고정 1,000개 제품·작은 합성 Record, snapshot당 outcome 1개다. 실제 큰 Record/사진 provenance, snapshot당 여러 outcome, 여러 소유자·제품 수 증가, 동시 writer와 잠금 대기, 장기 DB 단편화, cold OS cache, JSONL/XLSX 전체 export, HTML 추출, quota 경계 eviction, 실제 네트워크·pacing·재시도·timeout은 측정하지 않았다. 계측 자체의 overhead와 실행 순서·시스템 상태 영향도 남는다.

이 자료는 동일 조건에서 수행한 소스 전후 비교 근거다. 운영 p95·처리량 상한·일반적인 개선 배수·호출당 메모리 절감량으로 확장할 수 없다. 사진 상태의 단조성·권한 격리·출처 재사용 권한·receipt 일치·취소/timeout 복구는 별도 정확성 회귀 테스트의 검증 대상이다.

