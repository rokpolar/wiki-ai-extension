# 보관 소스와 기준본

`manifest.json`의 `baseline_commit`과 `baseline_sha256`는 최초 보관 기준을 나타낸다.
`archive_sha256`는 현재 보관 파일의 내용이며, 두 값의 동일 여부가 `same_source`다.

기준본과 달라진 파일은 변경 이유를 `change_note`에 기록하고, 최초 내용을
`baseline_copy_path`에 별도로 보존한다. 검사에서는 현재 파일과 기준본의 체크섬을
모두 확인한다. 기준본의 체크섬을 현재 파일에 맞춰 덮어쓰지 않는다.

현재 차이는 갤러리 실행 프롬프트의 비공개 초안 절차 갱신과, 구형 웹 문서 수정
경로의 추가 갤러리 이미지 업로드 제거 및 그 회귀 검사다. 보관 코드는 활성 서비스의
검사·배포 대상으로 다시 포함되지 않는다.

## 일회성 운영 스크립트 (`archive/tools/`)

위키 틀·페이지를 한 번 만들거나 점검하던 스크립트다. 활성 코드·CI·테스트에서 참조하지 않으며 `manifest.json` 검사 대상도 아니다. 실행 위치가 `tools/`에서 바뀌었으므로 필요하면 `backend`에서 `.venv/bin/python ../archive/tools/<스크립트>`로 실행한다. 이전 설명은 `web-ai/README.original.md`를 참고한다.

## Work·Excel seed·Codex 자동화 (`archive/work-automation/`)

GPT Work 원격 MCP 도구(`work_*`, `get_work_run_workflow`, `work_*_seed_*`), Excel seed 큐(`seed_work`·`seed_contract`), Mac Chat/Codex 병렬 실행기(`mac-chat-runner/`), `automation/run.py`, 운영자 큐 CLI(`app.cli.work_queue`), `chatgpt-plugin/` 패키지와 관련 문서·테스트를 한꺼번에 보관했다. 웹에서 "N개 생성"을 요청하면 모델이 문서를 나눠 처리하므로 별도 실행기가 필요 없다.

활성 서비스는 이 디렉터리를 참조하지 않으며 검사·배포 대상도 아니다. 내부 경로는 원래 저장소 루트 기준이라 그대로는 동작하지 않을 수 있다(예: `ROOT / "mac-chat-runner"`). 되살리려면 원래 위치로 되돌린다. DB의 `work_items`·seed 컬럼은 기록 보존을 위해 그대로 둔다. `prepare_product`/`submit_product`가 쓰는 Work 큐 원장(`app/collection/work·queue.py`)은 활성 코드에 남아 있다.
