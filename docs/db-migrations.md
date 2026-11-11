# 플러그인 DB 테이블 정리

앱 시작 시에는 데이터를 삭제하지 않는다. `app.cli.db_migrate`가 승인된 미사용 테이블 목록만 정리한다. 기본 동작은 dry-run이며 SQLite 파일·스키마·행·마이그레이션 기록을 변경하지 않는다.

```sh
cd backend
python -m app.cli.db_migrate --database "$PLUGIN_DB_PATH"
python -m app.cli.db_migrate --database "$PLUGIN_DB_PATH" --apply --backup-dir /backups
```

기본 DB 경로는 `PLUGIN_DB_PATH` 설정을 따른다. 결과에는 대상 테이블과 행 수, 보존 이유가 표시되며 실제 행 내용이나 자격 정보는 출력하지 않는다.

현재 `drop-unread-tables-v1`은 예전 제품·Work·수집·소스 추출·사전 승인·위키 초안의 미사용 테이블 14개를 제거한다. B001 감사가 읽는 `product_preparations`, `product_submissions`, `product_write_locks`와 직접 생성 실패의 업로드를 기록하는 `orphan_uploads`는 보존한다. 예전 불확실 제출 기록은 게시 완료로 바꾸지 않는다.

적용 순서:

1. 전체 운영 백업을 만든다. 같은 SQLite 백업 사본에서 dry-run, apply, 무결성 검사와 새 앱 기동을 확인한다.
2. 정확한 배포 커밋의 CI와 문서·초안 흐름 검증을 완료한다. 이전 코드·이미지를 보존한다.
3. 운영 SQLite를 쓰는 API·MCP 프로세스를 중지한다. 옛 코드를 다시 시작하면 폐기한 테이블이 재생성될 수 있으므로, 중지한 상태에서 새 이미지의 명령으로 적용한다.
4. `--apply`는 쓰기 잠금을 잡고 별도 읽기 연결의 SQLite Backup API로 전체 DB를 복사한다. 백업 파일은 권한 600으로 생성하며 무결성을 검사한다. `/backups`는 영속 디렉터리에 마운트한다.
5. 한 트랜잭션에서 목록의 테이블을 삭제하고 `pipeline_migrations`에 완료 표시를 기록한다. 보존 테이블의 FK·view·trigger가 삭제 대상에 의존하면 적용 전에 거부한다.
6. 새 코드로 서비스를 기동한 뒤 readiness·프로필 계약·보존 데이터·가입 승인 tick을 확인한다.

중간 실패 시 테이블 삭제와 완료 표시는 모두 롤백하며 정상 백업은 유지한다. 적용을 반복해도 데이터를 다시 삭제하거나 백업을 추가 생성하지 않는다. 완료 표시가 있는데 옛 테이블이 다시 생겼다면 오류로 중단한다.

적용 후 되돌리려면 DB를 쓰는 프로세스를 모두 중지한다. 적용 이후 새 기록이 있는지 먼저 확인하고 현재 DB도 보존한 뒤, 이 작업의 백업과 이전 릴리스를 함께 복구한다. 실행 중인 DB 파일 위에 백업 파일을 복사하지 않는다. 이력의 마이그레이션 목록을 바꾸지 말고 추가 정리가 필요하면 새 작업으로 검토한다.
