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
| AI Extension | `/var/backups/ai-extension/` | `config.tar.gz` (.env, docker-compose), `static.tar.gz`, `redis.rdb.gz` |
| 로컬 동기화용 export | `/var/backups/export/` | `mediawiki` → 최신 위키 백업, `ai-extension` → 최신 AI 백업, `manifest.json` |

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
docker compose stop worker api
docker cp /tmp/dump.rdb ai_extension_redis:/data/dump.rdb
docker compose restart redis worker api
```

## 6. 설정 파일

| 파일 | 용도 |
|------|------|
| `/home/ubuntu/projects/sffwiki_docker/backup.env` | 위키 DB 비밀번호, 보존 기간 |
| `/home/ubuntu/projects/wiki_ai_extension/backup.env` | AI Extension 백업 경로, Redis 옵션 |
| `/var/backups/backup.conf` | 통합 백업 스크립트 경로 (install 시 생성) |

## 7. 보존 기간

각 `backup.env` 의 `RETENTION_DAYS` (기본 14일). 서버 디스크에서 오래된 `YYYY-MM-DD_HHMM/` 폴더를 자동 삭제합니다.
`export/` 는 항상 `latest` 심볼릭 링크만 가리키므로 로컬 동기화에는 최신본만 필요합니다.
