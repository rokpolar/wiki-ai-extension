# 서버 백업 (MediaWiki + AI Extension)

프로덕션 서버에서 Docker 스택을 매일 백업하고, 로컬 PC가 `rsync`로 가져갈 수 있도록 `/var/backups/export/` 에 최신본을 노출합니다.

백업 스크립트·systemd 유닛·환경 변수 예시는 이 `backup/` 디렉터리에 모여 있습니다.

## 디렉터리 구조

```
backup/
  README.md                  이 문서 (통합 백업)
  sffwiki.md                 MediaWiki 백업 상세
  ai-extension.env.example   AI Extension 백업 설정 예시 → repo 루트 backup.env
  sffwiki.env.example        MediaWiki 백업 설정 예시 → sffwiki_docker/backup.env
  scripts/
    daily-backup.sh          통합 일일 백업
    ai-extension-backup.sh   AI Extension 단독
    wiki-backup.sh           MediaWiki 단독
    install-daily-backup.sh  systemd 타이머 설치 (권장)
    install-backup-timer.sh  위키만 단독 (레거시)
  systemd/
    daily-backup.service
    daily-backup.timer
    wiki-backup.service
    wiki-backup.timer
```

## 백업 대상

| 스택 | 저장 위치 | 내용 |
|------|-----------|------|
| MediaWiki (`sffwiki_docker`) | `/var/backups/sffwiki/` | `database.sql.gz`, `filesystem.tar.gz` |
| AI Extension | `/var/backups/ai-extension/` | `config.tar.gz`, `static.tar.gz`, `redis.rdb.gz`, `plugin_data.tar.gz`, `approval_data.tar.gz`, 기존 `draft_data.tar.gz` |
| 로컬 동기화용 export | `/var/backups/export/` | `mediawiki` → 최신 위키 백업, `ai-extension` → 최신 AI 백업, `manifest.json` |

AI Extension 백업은 작성 중 소유자에게만 접근을 허용하고, 완료 후 `BACKUP_GROUP`(기본 `backup-sync`)에 읽기 권한을 부여합니다. 디렉터리는 `750`, 압축 파일·manifest·`latest.txt`는 `640`입니다. 그룹이 없으면 소유자 전용으로 유지하며 경고합니다. 권한 설정에 실패하면 `latest` 링크를 갱신하지 않습니다. 원본 `.env` 권한은 변경하지 않습니다.

Redis 8의 `rdb_saves` 증가, `rdb_bgsave_in_progress=0`, `rdb_last_bgsave_status=ok`를 확인한 뒤 새 RDB를 복사합니다. `REDIS_BACKUP_TIMEOUT_SEC`는 기본 30초이며 필요하면 `backup.env`에서 늘립니다. 저장 거절·실패·시간 초과·컨테이너 중지·RDB 누락은 백업 실패로 처리하고 이전 `latest`를 유지합니다. Redis를 의도적으로 제외할 때만 `WITH_REDIS=0`을 사용합니다. 매 실행은 고유 디렉터리에 저장하므로 같은 시각의 재실행도 이전 백업을 덮어쓰지 않습니다.

`latest`에 게시하기 전에 오류나 종료 신호로 실행이 끝나면, 이번 실행에서 만든 목적지와 임시 최신본 메타데이터를 정리합니다. 실패한 시도의 `.env` 압축본을 보존 기간 동안 쌓아 두지 않습니다. 이전 성공본과 이미 게시된 최신 백업은 정리 대상에서 제외합니다.

## 1. 최초 설정

### MediaWiki

```bash
cd /home/ubuntu/projects/sffwiki_docker
cp /home/ubuntu/projects/wiki_ai_extension/backup/sffwiki.env.example backup.env
chmod 600 backup.env
# MYSQL_PASSWORD 를 docker-compose .env 와 동일하게 설정
```

### AI Extension

```bash
cd /home/ubuntu/projects/wiki_ai_extension
cp backup/ai-extension.env.example backup.env
chmod 600 backup.env
```

### systemd 타이머 설치 (한 번만)

```bash
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/install-daily-backup.sh
```

- 매일 **05:10** (±10분 랜덤 지연) 실행
- 기존 `wiki-backup.timer` 가 있으면 자동으로 비활성화하고 `daily-backup.timer` 로 대체

## 2. 수동 백업

```bash
# 통합 (권장)
sudo systemctl start daily-backup.service

# 개별
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/wiki-backup.sh
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/ai-extension-backup.sh
```

확인:

```bash
ls -la /var/backups/export/
ls -la /var/backups/sffwiki/latest/
ls -la /var/backups/ai-extension/latest/
cat /var/backups/export/manifest.json
```

## 3. 로그

```bash
journalctl -u daily-backup.service -n 100 --no-pager
```

## 4. 로컬 PC 동기화 (참고)

서버 쪽 export 디렉터리를 기준으로 로컬에서 `rsync` 합니다. 로컬 스크립트는 별도 구성.

```bash
# 예시 (로컬 PC에서 실행)
rsync -avz --delete \
  user@your-server:/var/backups/export/ \
  ~/backups/incoming/
```

로컬에서 `incoming` 수신이 성공한 뒤 `current` 와 교체하는 절차는 로컬 스크립트에서 처리합니다.

## 5. 복원 요약

### MediaWiki

자세한 내용: [sffwiki.md](sffwiki.md)

```bash
gunzip -c /var/backups/sffwiki/latest/database.sql.gz | \
  docker exec -i mariadb mariadb -u sffwikibot -p sffwiki

tar -C /home/ubuntu/projects/sffwiki_docker -xzf /var/backups/sffwiki/latest/filesystem.tar.gz
```

### AI Extension

```bash
cd /home/ubuntu/projects/wiki_ai_extension
tar -xzf /var/backups/ai-extension/latest/config.tar.gz
tar -xzf /var/backups/ai-extension/latest/static.tar.gz -C backend/

# Redis (선택)
gunzip -c /var/backups/ai-extension/latest/redis.rdb.gz > /tmp/dump.rdb
docker compose -p wiki_ai_extension stop api plugin registration_worker beat redis
docker cp /tmp/dump.rdb ai_extension_redis:/data/dump.rdb
docker compose -p wiki_ai_extension up -d redis api plugin registration_worker beat
```

## 6. 설정 파일

### SQLite와 기존 Draft 파일 복원

`plugin_data`(Record·Draft·승인·게시), `approval_data`(가입 승인), 존재하는 기존 `draft_data`를 함께 백업합니다. Compose 프로젝트 이름은 `COMPOSE_PROJECT_NAME`(기본 `wiki_ai_extension`)으로 지정합니다. 볼륨 이름은 Compose label로 조회하고, SQLite는 backup API로 일관된 사본을 만든 뒤 무결성을 확인합니다. 중간 생성물이나 실패한 실행은 완전한 백업으로 취급하지 않습니다.

복원은 승인된 별도 작업입니다. 먼저 새 임시 폴더/볼륨에 각 tar를 풀고 SQLite `PRAGMA integrity_check`, Draft ID·원문·행 수·파일을 확인하세요. 검증된 실제 대상 볼륨과 백업을 지정하고 모든 소비자(api/plugin/registration_worker/beat)를 중지한 뒤 적용합니다. 기존 볼륨을 삭제하거나 임의 경로에 덮어쓰지 않습니다. DB, WAL, SHM을 서로 다른 백업에서 섞지 않습니다. 복원한 스냅샷에는 별도 WAL/SHM이 필요하지 않습니다.

`backend/tests/test_backup_snapshot.py`는 임시 WAL DB·원문·파일로 분리 경로 복원을 검사합니다. 운영 Docker 백업·복원을 실행한 증거는 아닙니다.

WAL 모드 DB라도 마지막 연결이 닫히면 WAL/SHM 파일이 없을 수 있습니다. 이 경우 읽기 전용 볼륨에 SQLite 보조 파일을 만들지 않도록, 변경이 없는 DB를 임시 쓰기 가능 경로에 복사한 뒤 backup API를 사용합니다. 복사 중 DB 변경이나 WAL/journal 생성이 감지되면 백업을 실패 처리합니다. 기존 WAL/journal이 있는 DB는 원본의 SQLite 잠금·backup API 경로를 유지합니다.

### 설정 경로

| 파일 | 용도 |
|------|------|
| `/home/ubuntu/projects/sffwiki_docker/backup.env` | 위키 DB 비밀번호, 보존 기간 |
| `/home/ubuntu/projects/wiki_ai_extension/backup.env` | AI Extension 백업 경로, Redis 옵션 |
| `/var/backups/backup.conf` | 통합 백업 스크립트 경로 (install 시 생성) |

## 7. 보존 기간

각 `backup.env` 의 `RETENTION_DAYS` (기본 14일). 서버 디스크에서 오래된 `YYYY-MM-DD_HHMM/` 폴더를 자동 삭제합니다.
`export/` 는 항상 `latest` 심볼릭 링크만 가리키므로 로컬 동기화에는 최신본만 필요합니다.
