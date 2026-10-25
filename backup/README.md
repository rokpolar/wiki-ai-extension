# 검증된 백업과 독립 수신

`wiki-backup.sh`는 MariaDB SQL, LocalSettings.php·images·extensions를 저장합니다. `ai-extension-backup.sh`는 설정·정적 자산·Redis 및 존재하는 plugin_data·approval_data·기존 draft_data를 저장합니다. 가입 승인이 비활성이고 approval_data가 없는 경우만 해당 볼륨을 생략합니다. SQLite는 기존 `snapshot-data.py`의 backup API로 일관된 복사본을 만듭니다.

각 실행은 advisory lock을 얻고 umask 077의 고유 `.incoming.*` 디렉터리에 작성합니다. 모든 gzip의 CRC와 비어 있지 않은 payload, tar 구조·경로, tar 안 SQLite의 분리된 임시 복사본 `PRAGMA integrity_check`를 검증합니다. `checksums.json`은 모든 실제 파일의 크기와 SHA-256, 고유 backup_id를 기록합니다. 검증 후 디렉터리를 불변 ID로 바꾸고 `latest`를 원자적으로 교체합니다. 실패·종료 신호는 이번 staging만 지우며 이전 성공본을 유지합니다. 보존 기간 정리는 현재와 직전 성공본을 제외합니다. 실행 중 서버 전체 장애의 DB·파일시스템 간 point-in-time 일치를 보장하는 기능은 아닙니다.

생성 중 디렉터리 0700·파일 0600을 사용합니다. `BACKUP_GROUP=backup-sync`처럼 그룹을 지정하면 게시 전에 0750·0640으로 바꾸며, 그룹 부재나 권한 설정 실패는 백업 실패입니다. `BACKUP_GROUP=''`을 명시하면 소유자 전용을 유지합니다. 설치기 없이 직접 실행해도 같은 보호가 적용됩니다.

## 설정과 실행

운영 경로는 [ops/README.md](../ops/README.md)의 `/opt/sffwiki/current`와 `/etc/sffwiki/operations.conf`를 따릅니다.

```bash
cp /opt/sffwiki/current/backup/sffwiki.env.example /home/ubuntu/projects/sffwiki_docker/backup.env
cp /opt/sffwiki/current/backup/ai-extension.env.example /opt/sffwiki/current/backup.env
chmod 600 /home/ubuntu/projects/sffwiki_docker/backup.env /opt/sffwiki/current/backup.env
# 실제 DB 자격 증명·경로·그룹을 먼저 설정합니다.
sudo /opt/sffwiki/current/backup/scripts/daily-backup.sh
```

`WITH_REDIS=1`은 새 BGSAVE의 rdb_saves 증가·완료·성공 상태를 확인한 뒤 RDB를 복사합니다. 저장 거절·실패·시간 초과·컨테이너 중지·파일 누락은 실패입니다. 기본 제한은 30초이며 `REDIS_BACKUP_TIMEOUT_SEC`로 지정합니다. 의도적으로 제외할 때만 `WITH_REDIS=0`을 설정하세요.

기존 `daily-backup.timer`는 매일 05:10, 최대 10분 랜덤 지연을 유지합니다. `install-daily-backup.sh`는 현재 배포 경로에 서비스 파일을 연결합니다. 이미 맞춤화된 timer·cron의 주기는 보존하세요. 이 변경에서 추가 스케줄은 만들지 않습니다. 확인은 `journalctl -u daily-backup.service -n 100 --no-pager`로 합니다.

설치기는 daemon-reload 뒤 **실제로 로드된 ExecStart**가 canonical 경로인지 검사한 다음 timer를 활성화합니다. 기본 service 파일이 올바르더라도 기존 drop-in이 구형 스크립트를 실행할 수 있습니다. 불일치하면 `systemctl show daily-backup.service -p FragmentPath -p DropInPaths -p ExecStart`로 덮어쓰는 파일을 확인하고, 해당 실행 경로만 백업 후 수정하세요. 기존 timer의 주기·활성 상태나 다른 drop-in 설정은 보존합니다. 수정 후 실제 service 실행의 `Result=success`, `ExecMainStatus=0`과 version1 export manifest까지 확인해야 합니다.

## 오프사이트 수신

통합 백업 성공 후 `/var/backups/export/manifest.json`은 각 구성 요소의 실제 불변 디렉터리 경로·ID와 checksums.json의 해시를 고정합니다. `latest`나 서버 절대 symlink만 복사하는 방식은 사용하지 않습니다. 기본 full 프로필은 위키와 AI를 포함하고 wiki-only는 위키만 포함합니다.

수신 PC에 저장소의 아래 Python 스크립트 두 개(`pull-backup.py`, `backup-manifest.py`)와 rsync, SSH 접근을 준비합니다. 수신 계정은 서버 backup-sync 그룹으로 실제 백업 디렉터리를 읽을 수 있어야 합니다.

```bash
python3 /path/to/backup/scripts/pull-backup.py \
  backup-user@your-server /var/backups/export "$HOME/backups/sffwiki"
```

수신기는 먼저 manifest를 받고, 거기에 고정된 실제 디렉터리의 일반 파일을 별도 0700 incoming으로 rsync 합니다. 링크를 보존하지 않습니다. 체크섬·압축·tar·분리 SQLite 검증이 모두 성공한 뒤 `current`를 원자적으로 교체합니다. 네트워크 실패·파일 누락·손상은 이전 current를 유지합니다. 완료된 폴더는 서버 경로와 무관하게 복원할 수 있습니다. 정리 정책은 수신 PC에서 별도로 관리하며 스크립트가 이전 수신 성공본을 자동 삭제하지 않습니다.

격리 로컬 재현도 같은 경로를 사용합니다.

```bash
python3 backup/scripts/pull-backup.py --local /source/export /independent/receiver
```

## 복원

먼저 새 임시 폴더·볼륨에서 복원하여 파일과 SQLite 무결성·Draft ID·원문·행 수를 확인하세요. DB, WAL, SHM을 서로 다른 백업에서 섞지 않습니다. 스냅샷에는 별도 WAL/SHM이 필요하지 않습니다. 실제 대상 덮어쓰기·볼륨 삭제는 이 스크립트가 수행하지 않습니다.

위키 SQL은 별도 검증 DB에 gzip 해제 후 import하고, filesystem.tar.gz는 안전한 새 경로에 풉니다. [sffwiki.md](sffwiki.md)의 MediaWiki 복원 지침도 확인하세요. AI 복원은 모든 소비자(api/plugin/활성 registration_worker·beat)를 멈춘 승인된 절차에서 볼륨별로 적용하고, 기본 복구 기동은 `docker compose up -d redis api plugin`입니다. 현재 비활성인 가입 승인을 자동으로 켜지 마세요.

회귀 테스트는 임시 SQL·tar·WAL SQLite·원문 파일 및 서버 경로를 공유하지 않는 수신 루트를 사용합니다. 운영 Docker 백업이나 실제 DB 복원을 실행한 증거는 아닙니다.
