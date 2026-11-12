# sffwiki 설정 (백업용)

프로덕션 위키 Docker 스택 설정 파일입니다. **DB·업로드 이미지·extensions/** 는 Git에 포함하지 않습니다.

## 포함 항목

| 경로 | 설명 |
|------|------|
| `docker-compose.yml` | MariaDB + MediaWiki 1.45 |
| `.env.example` | DB 비밀번호 placeholder |
| `LocalSettings.php.example` | 위키 설정 템플릿 (비밀값은 placeholder) |
| `images/assets/` | 테마 CSS, 폰트 |
| `BACKUP.md` | 백업 문서 (`backup/` 디렉터리 안내) |

## 서버에 배치

설치 경로 예시는 `/srv/mediawiki`입니다. 실제 경로는 비공개 운영 설정에 지정합니다. 설정을 복원할 때:

```bash
rsync -av \
  --exclude '.env' \
  --exclude 'LocalSettings.php' \
  --exclude 'images/' \
  --exclude 'extensions/' \
  ./sffwiki/ ~/sffwiki_docker/

cp ~/sffwiki_docker/.env.example ~/sffwiki_docker/.env   # 최초 1회
cp ~/sffwiki_docker/LocalSettings.php.example ~/sffwiki_docker/LocalSettings.php  # 최초 1회, 값 채우기
```

## extensions

`extensions/Cargo`, `extensions/PageForms` 등은 [MediaWiki extensions](https://www.mediawiki.org/wiki/Special:MyLanguage/Category:Extensions)에서 별도 설치합니다.

## 로고 파일

`LocalSettings.php.example` 에서 참조하는 로고 PNG는 서버 `images/assets/` 에만 두고, 필요 시 별도 백업하세요.
