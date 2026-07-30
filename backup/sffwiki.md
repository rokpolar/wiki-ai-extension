# sffwiki 백업

[MediaWiki: Backing up a wiki](https://www.mediawiki.org/wiki/Manual:Backing_up_a_wiki) 기준으로 Docker 스택(`mariadb` + `sffwiki`) 백업을 구성합니다.

스크립트 위치: `backup/scripts/wiki-backup.sh`

## 백업 대상

| 항목 | 파일 |
|------|------|
| DB (MariaDB) | `database.sql.gz` — `mariadb-dump --no-tablespaces --single-transaction` 등 |
| 파일 시스템 | `filesystem.tar.gz` — `LocalSettings.php`, `images/`, `extensions/` |
| (선택) XML | `wiki.xml.gz` — `dumpBackup.php --full` (`WITH_XML_DUMP=1`) |

저장 위치 기본값: `/var/backups/sffwiki/YYYY-MM-DD_HHMM/`

## 1. 설정

```bash
cd /home/ubuntu/projects/sffwiki_docker
cp /home/ubuntu/projects/wiki_ai_extension/backup/sffwiki.env.example backup.env
chmod 600 backup.env
# backup.env 에서 MYSQL_PASSWORD 등 확인 (docker-compose.yml 과 동일)
```

## 2. 수동 백업

```bash
docker compose up -d
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/wiki-backup.sh
ls -la /var/backups/sffwiki/latest/
```

## 3. 매일 자동 백업

**권장 (MediaWiki + AI Extension 통합):**

```bash
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/install-daily-backup.sh
```

- 타이머: 매일 05:10 (±10분 랜덤 지연)
- 로그: `journalctl -u daily-backup.service`
- 즉시 실행: `sudo systemctl start daily-backup.service`
- 로컬 동기화용 export: `/var/backups/export/`

**위키만 단독 (레거시):**

```bash
sudo /home/ubuntu/projects/wiki_ai_extension/backup/scripts/install-backup-timer.sh
```

## 4. 복원 요약

DB:

```bash
gunzip -c /var/backups/sffwiki/latest/database.sql.gz | \
  docker exec -i mariadb mysql -u sffwikibot -p sffwiki
```

파일:

```bash
tar -C /home/ubuntu/projects/sffwiki_docker -xzf /var/backups/sffwiki/latest/filesystem.tar.gz
```

자세한 절차: [Manual:Restoring a wiki from backup](https://www.mediawiki.org/wiki/Manual:Restoring_a_wiki_from_backup)

## 참고

- 대용량 위키는 `WITH_XML_DUMP=1` 은 시간이 오래 걸릴 수 있습니다.
- 백업 중 일관성이 중요하면 `$wgReadOnly` 를 잠시 켜는 방법도 있습니다 (매뉴얼 참고).
