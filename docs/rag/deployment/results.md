# RAG 배포와 복원 검증

RAG의 API와 공개 위키 색인 작업자는 같은 이미지로 실행한다. API는 색인 볼륨을 읽기 전용으로 연결한다. 세션은 세션 볼륨에 저장한다. 모델 사용량과 요청 횟수는 사용량 볼륨의 별도 SQLite 파일에 저장한다. 작업자만 색인 볼륨을 변경한다. 두 프로세스 모두 UID 10001과 읽기 전용 루트 파일 시스템으로 실행한다. API는 기본적으로 로컬 포트 8768에 연결한다. [Compose 설정](../../../deploy/rag/compose.yaml) · [이미지 빌드](../../../deploy/rag/Dockerfile)

ARM64 이미지 빌드와 컨테이너 실행을 확인했다. 아래 명령은 저장소 루트에서 실행한다.

```sh
docker compose -f deploy/rag/compose.yaml up -d --build
curl -sS http://127.0.0.1:8768/health
```

초기 색인 구축 동안 준비 상태는 503이다. 기존 공개 스냅샷을 초기 본문 캐시로 쓰려면 아래 순서를 사용한다. 작업자가 시작한 뒤에는 다음 스냅샷을 자동으로 대사한다. 시험에서는 공개 페이지 1,238개의 제목·판본·해시가 기존 원문과 일치해 본문 재다운로드가 0건이었다.

```sh
docker compose -f deploy/rag/compose.yaml up -d --build api
docker compose -f deploy/rag/compose.yaml run --rm -T --no-deps indexer \
  sh -ec 'cat >/tmp/seed.json; python -m sffwiki_rag.sync /srv/rag/index --seed /tmp/seed.json' \
  < outputs/rag/eval20-snapshot.json
docker compose -f deploy/rag/compose.yaml up -d indexer
```

OpenAI를 쓰는 실행에는 자격 JSON의 경로를 환경 변수에 지정하고, `-f deploy/rag/compose.openai.yaml`을 함께 전달한다. 컨테이너의 10001 사용자가 그 마운트를 읽을 수 있어야 한다. 합성 자격 파일로 비루트 사용자에서 읽는 것을 확인했다. 프로덕션 키는 별도 권한이 설정된 경로에 보관한다. [OpenAI 설정](../../../deploy/rag/compose.openai.yaml)

## 부하와 과부하 처리

명시적 슬롯 예제 경로에서 요청별 성공 본문, 세대 ID, 모델 호출 0건을 확인했다. 수치는 같은 Mac의 Docker Desktop에서 측정했다.

|실행|요청 수|200|429|성공 p95|429 p95|
|---|---:|---:|---:|---:|---:|
|5개 작업자, 약 60초, 응답 뒤 250 ms 대기|1,008|987|21|102.18 ms|6.73 ms|
|16개 작업자, 약 15초, 대기 없이 반복|8,671|481|8,190|224.90 ms|68.78 ms|

두 실행에서 다른 오류 응답이나 전송 실패는 없었다. 성공 응답은 같은 색인 세대를 가리켰다. 429는 실행 동시 한도 4에서 반환했다. 16개 작업자 시험은 과부하를 재현하기 위해 즉시 요청을 반복했다. 이 측정 뒤에 [클라이언트별 요청 한도](../request-limits/results.md)를 추가했다. 모델 포함 질의와 최신 배포 환경의 처리량은 별도 측정이 필요하다. [60초 원본](load-steady.json) · [급증 원본](load-burst.json)

```sh
.venv/bin/python deploy/rag/load_probe.py --workers 5 --duration 60
.venv/bin/python deploy/rag/load_probe.py --workers 16 --duration 15 --pause 0
```

## 백업과 복원

백업은 활성 색인 세대와 공개 상태 SQLite를 함께 복사하며 해시를 기록한다. 세션 DB는 별도 볼륨에 유지한다. 복원은 빈 목적지로만 진행하고 공개 확인 시각을 초기화한다. 새 작업자가 위키를 대사하기 전에는 복원 API가 503 `source_stale`을 반환한다. 아래는 실행 중인 기본 작업자에서 백업을 만들고 tar 스트림으로 내보내는 방식이다. 백업 파일에는 공개 원문과 과거 공개 상태가 포함되므로 접근을 통제한다.

```sh
docker compose -f deploy/rag/compose.yaml exec -T indexer \
  python -m sffwiki_rag.backup create /srv/rag/index /tmp/rag-lifecycle-backup
docker compose -f deploy/rag/compose.yaml exec -T indexer \
  tar -C /tmp -cf - rag-lifecycle-backup > rag-backup.tar
```

다음은 독립 Compose 프로젝트에 검증용 복원본을 띄우는 명령이다. 신뢰할 수 있는 백업만 사용한다.

```sh
export RAG_HOST_PORT=8769 RAG_CONTAINER_INDEX_DIR=/srv/rag/index/restored
docker compose -p sffwiki-rag-restore -f deploy/rag/compose.yaml run --rm -T --no-deps indexer \
  sh -ec 'tar -xf - -C /tmp; python -m sffwiki_rag.backup restore /tmp/rag-lifecycle-backup /srv/rag/index/restored' \
  < rag-backup.tar
docker compose -p sffwiki-rag-restore -f deploy/rag/compose.yaml up -d api
curl -sS http://127.0.0.1:8769/health
docker compose -p sffwiki-rag-restore -f deploy/rag/compose.yaml up -d indexer
```

빈 저장소에서는 503 `source_unavailable`, 복원 직후에는 503 `source_stale`을 확인했다. 공개 상태 대사 후 같은 색인 버전으로 준비됐고, API 컨테이너를 교체한 뒤 같은 세션 요청이 이전 턴을 재전송했다. 교체 명령 실행부터 준비까지 1.456초였다. 임시 파일 시스템은 `docker compose cp`로 내보낼 수 없어 위 tar 스트림을 사용했다. 회귀 테스트에서 손상된 백업을 거부하며, 복원 후 삭제된 문서가 다시 나타나지 않는 것도 확인했다. [복원·교체 기록](restore-restart.json) · [백업 회귀](../../../backend/tests/rag/test_backup.py)

전체 백엔드 테스트 2,114개가 통과했다. 컨테이너에서 OpenAI 실호출을 포함하는 장시간 부하와 공개 배포는 후속 검증 범위다.
