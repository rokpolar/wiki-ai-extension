# 브랜치·이슈·PR 정리 — 2026-10-25

운영 main은 `bbca611e`를 유지했다. 문서 자동화·MediaWiki 구현을 `91bf35c`로 보관하고 새 Draft PR [#24](https://github.com/rokpolar/wiki-ai-extension/pull/24)에 연결했다. 이 정리는 main 병합이나 운영 배포를 포함하지 않는다.

## 남긴 브랜치

| 브랜치 | 용도 |
|---|---|
| main | 원격 최신 기준과 동기화 |
| refactor/automation-mediawiki-native | 이번 구현과 서버 검증 결과 |
| feat/work-seed-automation | 원래 작업 폴더의 미커밋 시드 작업 보존 |

로컬 9개, 원격 15개 브랜치를 삭제했다. 삭제 전 모든 Git ref와 커밋을 bundle로 보관하고 검증했다. 기존 작업 폴더 4개의 index patch·worktree patch·untracked 파일과 파일 해시도 보관했다. 원래 시드 작업 폴더의 변경은 그대로 유지했다.

product-explorer와 infobox-quality 작업 폴더는 같은 커밋에서 detached HEAD로 전환했다. 폴더·미커밋 파일·검증 자료는 삭제하지 않았다. 전환 전후 상태와 변경 파일의 해시가 일치했다.

필터 PR #19에는 main에 없는 고유 커밋 4개가 있었다. 구형 필터 구조를 main에 추가 병합하지 않고 해당 커밋과 보고서·검증 자료를 백업했다. 실험 스냅샷 브랜치의 고유 커밋 3개도 bundle에 보존했다.

## 이슈와 PR

- 열린 PR은 이번 작업의 Draft PR #24 하나다. 기존 #2, #4, #5, #6, #7은 head가 main에 포함된 중첩 PR로 닫았다. #19는 이후 구조와 겹치는 구형 PR로 닫았으며 병합 완료로 표시하지 않았다.
- 열린 이슈는 시드 수정 [#10](https://github.com/rokpolar/wiki-ai-extension/issues/10)과 운영 전환·검증 정책 통합 [#23](https://github.com/rokpolar/wiki-ai-extension/issues/23)이다.
- #14, #15, #16, #18의 미완료 요구는 #23으로 옮기고 개별 이슈를 닫았다. #17의 기존 검증 보호 조건은 유지 확인 후 완료로 닫고 #23의 회귀 기준에 남겼다.
- 기존 본문·대화·검토 기록은 삭제하지 않고 정리 사유를 덧붙였다.

## 복구 자료

이 컴퓨터의 백업 경로:

`/Users/rokpolar/wiki-ai-extension/.git/cleanup-backups/repository-cleanup-20261025-vyw66krq`

`repository-before.bundle`, `refs-before.txt`, `github-before.json`, `manifest.json`, `deletion-plan.json`과 작업 폴더별 patch·untracked archive를 보관했다. 원격 삭제는 예상 head SHA와 일치할 때만 하나의 atomic push로 수행했다. 로컬 main 갱신과 브랜치 삭제도 예상 SHA를 확인한 ref 트랜잭션으로 처리했다.

필요한 커밋은 bundle에서 가져와 별도 복구 브랜치로 열 수 있다.

```sh
git bundle verify /path/to/repository-before.bundle
git fetch /path/to/repository-before.bundle refs/heads/old-branch
git switch -c refactor/recovered-work FETCH_HEAD
```

미커밋 변경은 해당 작업 폴더의 manifest와 기준 HEAD를 확인한 뒤 새 복구 폴더에서 index.patch, worktree.patch, untracked.tar.gz 순서로 복원한다. 기존 폴더에는 원래 파일이 남아 있으므로 그 위에 중복 적용하지 않는다.
