# SFFWiki 핵심 30문서 · 상용 GLB 32 SKU 표준 매핑

> **현행 확장 메모 (2026-12-17)**: 신규 케이스 9종·GPU 5종·CPU 쿨러 5종이 추가되어 현재 `sffwiki_seed.json` 기준은 **상용 GLB 51 SKU (케이스 13 + 부품 38) / 대표 위키 문서 49개 / 범용 GLB 3종**입니다. 아래 표는 초기 1차 기준선(32 SKU / 30문서) 스냅샷이며, 최신 49문서 전체 목록은 `python scripts/audit_launch_inventory.py`로 즉시 산출할 수 있습니다.

조사일: 2026-12-16. 읽기 전용.
기준 데이터는 `prototypes/build-studio/backend/data/sffwiki_seed.json`의 `wikiTitle`이다.
같은 제목을 공유하는 색상 SKU는 문서 하나에 묶고, 대표 부품은 ID에 `white`가 없는 쪽이다.
재현 명령: `python scripts/audit_launch_inventory.py`

| 구분 | 수량 |
|---|---:|
| 상용 GLB SKU (케이스 4 + 부품 28) | 32 |
| 색상 통합 대표 위키 문서 | 30 |
| 범용 폼팩터 GLB (위키 매핑 제외) | 3 |
| 개발·테스트 간이 부품 | 17 |

SKU 32개 중 28개는 문서 1개와 1:1이다. 나머지 4개(T-CREATE Black/White, Atmos Black/White)는 문서 2개로 묶여 30이 된다.
시드 `adapters` 2종(`/models/ATX-to-SFX-Bracket.glb`, `/models/Vertical-GPU-Riser.glb`)은 제품 문서가 아닌 장착 보조 메시라 이 표에 넣지 않는다.

## 1. 상용 32 SKU ↔ 대표 문서 30

`variantPartIds`가 비어 있으면 그 문서의 SKU는 `primaryPartId` 하나다.
`wikiAliases`는 시드에 들어 있는 별칭이며, 대표 제목 자체는 다시 적지 않는다.

| # | canonicalTitle | 카테고리 | primaryPartId | variantPartIds | wikiAliases | GLB |
|---:|---|---|---|---|---|---|
| 1 | LAOPENG LP-P8 | case | `lp-p8` | — | LP-P8, LAOPENG P8 | `/models/LP-P8.glb` |
| 2 | FormD T1 V2.1 | case | `formd-t1` | — | FormD T1, FormD T1 v2.1, FormD T1 V2.1 TwoTone, NCASE T1 | `/models/T1.glb` |
| 3 | NCASE M2 Round | case | `ncase-m2-round` | — | M2 Round, NCASE M2-Round | `/models/M2-Round.glb` |
| 4 | DAN A4-H2O | case | `dan-a4-h2o` | — | Lian Li A4-H2O | `/models/Dan-A4-H2O.glb` |
| 5 | ASUS ROG STRIX B850-I GAMING WIFI | mobo | `rog-b850i` | — | ROG STRIX B850-I Gaming WiFi, ASUS ROG STRIX B850-I | `/models/B850-I.glb` |
| 6 | G.SKILL Trident Z5 RGB DDR5 | ram | `trident-z5-rgb` | — | Trident Z5 RGB, G.SKILL Trident Z5 RGB | `/models/TridentZ5.glb` |
| 7 | G.SKILL Trident Z5 Royal DDR5 | ram | `trident-z5-royal-silver` | — | — | `/models/Trident-Z5-Royal-Silver.glb` |
| 8 | TeamGroup T-CREATE EXPERT DDR5 | ram | `tcreate-expert-black` | `tcreate-expert-white` | T-CREATE EXPERT DDR5 Black, T-CREATE EXPERT, TeamGroup T-CREATE EXPERT DDR5 Black, T-CREATE EXPERT DDR5 White, TeamGroup T-CREATE EXPERT DDR5 White | `/models/TCreate-Black.glb`, `/models/TCreate-White.glb` |
| 9 | NVIDIA GeForce RTX 5090 Founders Edition | gpu | `rtx-5090-fe` | — | RTX 5090 Founders Edition, RTX 5090 FE, GeForce RTX 5090 FE | `/models/RTX5090FE.glb` |
| 10 | NVIDIA RTX 4000 SFF Ada Generation | gpu | `rtx-4000-sff-ada` | — | RTX 4000 SFF Ada Generation | `/models/RTX-4000-SFF-Ada.glb` |
| 11 | AMD Radeon PRO W7500 | gpu | `radeon-pro-w7500` | — | Radeon PRO W7500 | `/models/Radeon-PRO-W7500.glb` |
| 12 | MSI GeForce RTX5080 16G INSPIRE 3X OC | gpu | `msi-rtx-5080-inspire-3x-oc` | — | MSI GeForce RTX 5080 16G INSPIRE 3X OC, G5080-16I3C | `/models/MSI-RTX-5080-INSPIRE-3X-OC.glb` |
| 13 | ASUS ProArt GeForce RTX 4080 SUPER OC | gpu | `proart-4080s` | — | ProArt RTX 4080 SUPER OC | `/models/ProArt-RTX-4080-SUPER.glb` |
| 14 | ASUS ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition | gpu | `rog-astral-5090` | — | ROG-ASTRAL-RTX5090-O32G-GAMING, ASUS ROG Astral RTX 5090 OC | `/models/ROG-Astral-RTX-5090-OC.glb` |
| 15 | Corsair SF1000 (2024) | psu | `sf1000` | — | Corsair SF1000 Platinum, SF1000 Platinum (2024), Corsair SF1000 | `/models/SF1000.glb` |
| 16 | Enhance ENP-7660L | psu | `enhance-enp-7660l` | — | — | `/models/Enhance-ENP-7660L.glb` |
| 17 | Seasonic FOCUS GX-750 (2024) | psu | `seasonic-focus-gx-750` | — | — | `/models/Seasonic-Focus-GX-750.glb` |
| 18 | Seasonic FOCUS GX-850 (2024) | psu | `seasonic-focus-gx-850` | — | — | `/models/Seasonic-Focus-GX-850.glb` |
| 19 | Seasonic FOCUS GX-1000 (2024) | psu | `seasonic-focus-gx-1000` | — | — | `/models/Seasonic-Focus-GX-1000.glb` |
| 20 | ASUS ROG LOKI SFX-L 1000W Platinum | psu | `loki-1000-sfxl` | — | ASUS ROG Loki 1000W, ROG Loki SFX-L 1000W Platinum, ROG LOKI 1000W | `/models/ROG-Loki-1000W.glb` |
| 21 | Thermalright Peerless Assassin 120 MINI | cooler | `pa120-mini` | — | Peerless Assassin 120 Mini, PA120 Mini, PA120 Mini Black | `/models/PA120.glb` |
| 22 | Noctua NH-L9a-AM5 chromax.black | cooler | `nh-l9a-am5` | — | NH-L9a-AM5 chromax.black | `/models/NH-L9a-AM5-chromax-black.glb` |
| 23 | Thermalright AXP90-X47 FULL | cooler | `axp90-x47-cu` | — | AXP90-X47 Full Copper, Thermalright AXP90-X47 Full Copper, AXP90-X47 FULL | `/models/AXP90-X47.glb` |
| 24 | Thermalright AXP90-X53 Black | cooler | `axp90-x53-black` | — | AXP90-X53 Black | `/models/AXP90-X53-Black.glb` |
| 25 | Noctua NH-D12L chromax.black | cooler | `nh-d12l` | — | — | `/models/NH-D12L-chromax-black.glb` |
| 26 | Cooler Master MasterLiquid 240 Atmos | cooler | `cm-atmos-240` | `cm-atmos-240-white` | MasterLiquid 240 Atmos, MasterLiquid 240 Atmos Black, Cooler Master MasterLiquid 240 Atmos Black, MasterLiquid 240 Atmos White, Cooler Master MasterLiquid 240 Atmos White | `/models/Atmos240-Black-Block.glb`, `/models/Atmos240-Black-Rad.glb`, `/models/Atmos240-White-Block.glb`, `/models/Atmos240-White-Rad.glb` |
| 27 | Noctua NF-A12x25 PWM | fan_top | `nf-a12x25-brown` | — | NF-A12x25 PWM, NF-A12x25 | `/models/NF-A12x25.glb` |
| 28 | Noctua NF-A12x15 PWM chromax.black | fan_top | `nf-a12x15-slim` | — | NF-A12x15 PWM chromax.black | `/models/NF-A12x15-chromax-black.glb` |
| 29 | Phanteks T30-120 | fan_top | `phanteks-t30` | — | T30-120 | `/models/Phanteks-T30-120.glb` |
| 30 | Noctua NF-A14x25 G2 | fan_top | `nf-a14x25` | — | NF-A14x25 G2 | `/models/NF-A14x25-G2.glb` |

색상 딥링크는 `variantPartIds`의 부품 ID를 고르고, 위키 문서는 `canonicalTitle` 하나만 연다.
Atmos는 펌프 블록 GLB와 라디에이터 GLB가 색마다 하나씩이다.
상단 팬의 상용 GLB는 `nf-a12x25-brown`이다. `nf-a12x25-black`은 아래 간이 부품이다.
실물 `fan_rear` GLB는 없다. `presets.ts`의 `DEFAULT_BUILD_SELECTION.fan_rear`는 `null`이고, `fan_top`은 `nf-a12x25-brown`이다.

## 2. 범용 폼팩터 GLB 3종 (위키 매핑 제외)

| ID | 카테고리 | GLB | 시드 표시 |
|---|---|---|---|
| `matx-b850m` | mobo | `/models/MATX-B850M.glb` | `isGeneric: true`, `wikiTitle: null` |
| `atx-x870e` | mobo | `/models/ATX-X870E.glb` | `isGeneric: true`, `wikiTitle: null` |
| `tfx-500w` | psu | `/models/TFX-500W.glb` | `isGeneric: true`, `wikiTitle: null` |

제외 근거:

- 세 모델은 특정 상용 제품이 아니라 Micro-ATX 보드, ATX 보드, TFX 파워의 폼팩터 자리표시자다. 브랜드 표기도 `SFF Wiki`다.
- 대표 문서 30종과 상용 SKU 32종 어디에도 들어가지 않는다. 공개 위키 재구축 목록에서 뺀다.
- `wikiTitle`이 없으므로 `byWikiTitle` 1:1이나 NS 0 실존 검증의 대상이 아니다. 3D 목록에 올릴지는 3단계 공개 모델 계약에서 상용 32종과 따로 결정한다.
- 스튜디오 치수·소켓 확인용 GLB로는 남긴다. 라이브 위키 병합으로 제품 문서를 만들어 붙이지 않는다.

## 3. 개발·테스트 간이 부품 17종

공개 시드와 `HARDWARE_CATALOG`에는 없다.
백엔드 테스트는 `prototypes/build-studio/backend/tests/fixtures_dev_parts.py`의 `DEV_PARTS`를 `conftest.py`가 테스트 시드에만 붙인다.
`test_launch_rehearsal.py`는 공개 카탈로그 응답에 이 ID가 없는지 확인한다.
프론트 픽스처 `prototypes/build-studio/tests/frontend/fixtures_dev_parts.ts`는 그중 3개(`asrock-b850i`, `nf-a9x14-black`, `dual-nf-a9x25`)만 `setRuntimeCatalog()`로 주입한다.

| ID | 카테고리 | 이름 | 코드·프리셋·테스트 참조 |
|---|---|---|---|
| `asrock-b850i` | mobo | B850I Lightning WiFi (간이) | `fixtures_dev_parts.py`, `fixtures_dev_parts.ts` |
| `msi-b650i-edge` | mobo | MPG B650I Edge WiFi (간이) | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `gigabyte-b850i-aorus` | mobo | B850I AORUS Pro (간이) | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `ripjaws-s5-lp` | ram | Ripjaws S5 DDR5 (32GB×2) 로우프로파일 | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `vengeance-ddr5-white` | ram | Vengeance DDR5 White (32GB×2) | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `rtx-5080-fe` | gpu | GeForce RTX 5080 Founders Edition | `fixtures_dev_parts.py`, `test_studio_api.py`, `test_model_submissions.py`, `proceduralHardware.ts` |
| `inno3d-5070ti-x3` | gpu | RTX 5070 Ti X3 (간이) | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `custom-5080-320` | gpu | RTX 5080 Gaming OC (320mm 경고 테스트) | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `sf850` | psu | SF850 Platinum (간이) | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `sf750-silver` | psu | SF750 Platinum Special (간이) | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `nh-l12s` | cooler | NH-L12S | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `phanteks-glacier-240` | cooler | Glacier One 240M25 (초저상 펌프 AIO) | `fixtures_dev_parts.py` (`dev_client` 시드) |
| `arctic-lf3-240` | cooler | Liquid Freezer III 240 (38mm 두꺼운 라디 테스트) | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `ek-nucleus-120` | cooler | EK-Nucleus AIO CR120 (120mm AIO) | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `nf-a12x25-black` | fan_top | NF-A12x25 PWM chromax.black | `fixtures_dev_parts.py`, `test_studio_api.py` |
| `nf-a9x14-black` | fan_rear | NF-A9x14 HS-PWM chromax.black | `fixtures_dev_parts.py`, `fixtures_dev_parts.ts`, `case-clearance.test.ts`, `variable-mounting.test.ts`, `test_studio_api.py` |
| `dual-nf-a9x25` | fan_rear | Dual NF-A9x25 PWM (92×25mm ×2) | `fixtures_dev_parts.py`, `fixtures_dev_parts.ts`, `hardwareCatalog.ts` 후면 팬 경고, `proceduralHardware.ts`, `compatibility.py`, `test_studio_api.py` |

`fan_rear` 카테고리의 현재 부품은 이 17종 안의 두 ID뿐이다. 공개 기본값은 `null`을 유지한다.
저장 빌드가 이 ID를 참조하면 카탈로그 삭제 뒤 슬롯이 빈다. 집계는 `scripts/audit_launch_inventory.py`가 `studio_builds.payload`의 `selection`과 `partFinishes`를 읽는다.

## 4. 시드와 폴백 카탈로그

`hardwareCatalog.ts`의 `HARDWARE_CATALOG`는 시드 `parts` 전체를 `map`한다.
이번 조사의 부품 ID·`wikiTitle` 불일치는 **0건**이다 (시드 부품 31 = 상용 28 + 범용 3, 폴백도 31).

케이스 4종(`lp-p8`, `formd-t1`, `ncase-m2-round`, `dan-a4-h2o`)은 부품 폴백 배열 밖에 있다. 케이스 정의는 시드 `cases`와 `caseRegistry.ts`가 가진다.

## 5. 컷오버(5~7단계) 전 NS 0 삭제·보존 기준

라이브 목록의 권위는 컷오버 당일 `--mediawiki-api`로 읽은 `title`, `pageid`, `revid`, `is_redirect`다.
이 저장소 조사는 API를 호출하지 않았다. 아래는 승인 전 분류 규칙이다.
[wiki-page-delete.md](wiki-page-delete.md)대로 `dry_run`으로 `page_id`·`revision_id`를 맞춘 뒤에만 삭제한다. 불확정 결과면 중단한다.

### 보존

- NS 0 밖은 기본 보존: `틀:`, `MediaWiki:`(`Common.js`, CSS), `토론:`, `분류:`, `모듈:`, 검증된 `File:`.
- NS 0 안에서 보존: `대문`, 안내·정책, 동음이의, 목록, 도움말, 유효 리다이렉트.
- 사용자 작성 문서로 보이거나 제목이 애매하면 보존 목록에 두고 사람이 승인하기 전에는 삭제 후보로 넘기지 않는다.
- 위 표의 `canonicalTitle` 30개와 `wikiAliases`는 재게시·리다이렉트 대상이다. 기존 문서가 있으면 삭제 대신 이동·병합을 먼저 검토한다.
- 삭제 대상 문서의 역링크와 고아 리다이렉트는 삭제 전에 따로 본다. 리다이렉트 삭제 시 연결 대상 문서는 따라가지 않는다.
- `delete_wiki_page`는 `plugin_data` SQLite의 Canonical ID, 별칭, 드래프트, 게시 영수증을 지우지 않는다. 그 행을 위키 문서가 아직 있다는 증거로 쓰지 않는다.

### 삭제 후보

- NS 0이고, 대표 제목 30·별칭·대소문자만 다른 기존 제목·보존 휴리스틱에 해당하지 않는 문서.
- 각 항목에 제목, `pageid`, `revid`, 사유를 남긴다.
- 로컬 RAG에만 있는 비슷한 제목(아래 8절)은 자동 일치도 자동 삭제도 아니다. 수동으로 이동·리다이렉트·삭제를 고른다.

`scripts/audit_launch_inventory.py --mediawiki-api URL`은 `action=query&list=allpages&apnamespace=0`로 NS 0을 읽고, `prop=info`로 `lastrevid`와 리다이렉트 여부를 보탠 뒤 같은 규칙으로 후보를 나눈다. 쓰기는 하지 않는다.

## 6. 백업 대상 체크리스트 (5단계, 동일 시점)

쓰기(편집, 이동, MCP 게시, 이미지 업로드 큐, 제출 승인)를 멈춘 뒤 같은 시각에 떠서 복원 리허설을 통과한 다음 삭제 목록을 승인한다.

| 영역 | 대상 | 이번 작업 트리에서 확인한 위치 |
|---|---|---|
| MediaWiki | `dumpBackup.php --full` XML, MariaDB/MySQL 덤프, `images/`, 대문·틀 최신 본문 | 운영 호스트 `/opt/sffwiki/site`. 이 저장소에는 덤프가 없다 |
| 문서 서비스 | `plugin_data` SQLite. 드래프트, 게시, 제품 레코드, Canonical ID·별칭, 이미지 큐·영수증, `dataset_snapshots`, `dataset_outcomes` | Compose 볼륨 `plugin_data`, 컨테이너 경로 `/data/plugin/plugin.sqlite3` (`PLUGIN_DB_PATH`). 작업 트리에는 파일이 없다 |
| Build Studio DB | `STUDIO_DB_PATH`의 `studio_builds` | 로컬 `prototypes/build-studio/backend/data/studio_builds.db`에는 `studio_builds` 테이블이 없다 |
| Build Studio Redis | `STUDIO_STORAGE_BACKEND=redis`일 때의 빌드 키 덤프 | 이 스크립트는 Redis에 접속하지 않는다. 운영이 Redis면 백업 시점에 읽기 전용 덤프가 필요하다 |
| 제출물 | `STUDIO_SUBMISSIONS_DIR`의 `pending/`, `approved/` | 로컬 `prototypes/build-studio/backend/data/submissions` 디렉터리는 없다 |
| R2 | `STUDIO_R2_BUCKET` 객체 목록, 버전, 프리뷰 | 로컬 `studio_objects`는 0행. 버킷 목록은 운영 자격으로 읽기 전용 스냅샷 |
| RAG | 운영에서 실제로 서빙 중인 인덱스와 코퍼스 | 로컬 `outputs/rag` (아래 8절). 앱 코드가 이 경로를 읽지는 않는다 |

## 7. 로컬 사전 조사 요약

명령: `python scripts/audit_launch_inventory.py` (MediaWiki API 미지정).

### 저장 빌드

- DB 파일은 있다. `studio_builds` 테이블은 없다. 저장 빌드 0건, 삭제 예정 17종 참조 0건.
- 같은 파일의 다른 테이블: `studio_model_submissions` 0, `studio_objects` 0, `studio_versions` 0, `studio_render_submissions` 0, `case_appearance_cache` 0.
- `studio_catalog` 48행은 현재 백엔드 코드가 읽지 않는 옛 스냅샷이다. 간이 17종이 모두 남아 있고, 시드 기준으로 `dan-a4-h2o`, `matx-b850m`, `atx-x870e`, `tfx-500w`가 빠져 있다. 컷오버 기준 데이터로 쓰지 않는다.

### 커뮤니티 제출물

- `studio_model_submissions` 0행. 승인 0, 대기 0, 격리 후보 0.
- `submissions/` 디렉터리 없음. 로컬 GLB·R2 URL 연결 0건.
- 운영 승인분이 다른 호스트에 있으면 5단계 백업의 DB·`submissions/`·R2 목록으로 같은 스크립트를 다시 돌린다.

### 시드 · 폴백

- 불일치 0건. 폴백 모드 `full-seed-parts`.
- 범용 3종은 양쪽 모두 `wikiTitle`이 비어 있다.

### 로컬 `outputs/rag`

앱 코드(`backend/`, `prototypes/`)는 `outputs/rag`를 참조하지 않는다. 로컬 스냅샷일 뿐이며 라이브 NS 0 목록을 대신하지 않는다.

| 파일 | 내용 |
|---|---|
| `outputs/rag/live/control.sqlite` | `visibility` 1238행, 상태 `public`, 제목 1238개 |
| `outputs/rag/index.sqlite` | `evidence` 5671행, `catalog` 1216행 |
| `outputs/rag/vectors.sqlite` | 벡터 5671행 |
| `outputs/rag/snapshot.json` | MediaWiki 응답 조각 6페이지 (A4000, Z5i, NH-L9i-17xx, LIAN LI A4-H2O, T30-120, Meshlicious) |

대표 제목 정확 일치 14건:

`ASUS ROG STRIX B850-I GAMING WIFI`, `G.SKILL Trident Z5 RGB DDR5`, `G.SKILL Trident Z5 Royal DDR5`, `NVIDIA GeForce RTX 5090 Founders Edition`, `NVIDIA RTX 4000 SFF Ada Generation`, `AMD Radeon PRO W7500`, `MSI GeForce RTX5080 16G INSPIRE 3X OC`, `Seasonic FOCUS GX-750 (2024)`, `Seasonic FOCUS GX-850 (2024)`, `Seasonic FOCUS GX-1000 (2024)`, `Thermalright AXP90-X47 FULL`, `Cooler Master MasterLiquid 240 Atmos`, `Noctua NF-A12x25 PWM`, `Phanteks T30-120`.

대소문자만 다른 기존 제목 3건. MediaWiki에서는 다른 문서이므로 이동 또는 리다이렉트가 필요하다.

| canonicalTitle | 로컬 RAG 제목 |
|---|---|
| TeamGroup T-CREATE EXPERT DDR5 | TEAMGROUP T-CREATE EXPERT DDR5 |
| ASUS ROG LOKI SFX-L 1000W Platinum | ASUS ROG Loki SFX-L 1000W Platinum |
| Thermalright Peerless Assassin 120 MINI | Thermalright Peerless Assassin 120 Mini |

정확 일치·대소문자 일치가 없는 13건과, 인덱스 안에서 눈으로 확인한 가까운 제목:

| canonicalTitle | 가까운 기존 제목 |
|---|---|
| LAOPENG LP-P8 | 없음 |
| FormD T1 V2.1 | 없음 |
| NCASE M2 Round | NCASE M2 |
| DAN A4-H2O | LIAN LI A4-H2O (시드 별칭 `Lian Li A4-H2O`와 대소문자도 다름) |
| ASUS ProArt GeForce RTX 4080 SUPER OC | 없음 |
| ASUS ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition | 없음 |
| Corsair SF1000 (2024) | CORSAIR SF1000 Platinum ATX 3.1, CORSAIR SF1000L |
| Enhance ENP-7660L | 없음 |
| Noctua NH-L9a-AM5 chromax.black | Noctua NH-L9a-AM5 |
| Thermalright AXP90-X53 Black | Thermalright AXP90-X53, Thermalright AXP90-X53 FULL |
| Noctua NH-D12L chromax.black | Noctua NH-D12L |
| Noctua NF-A12x15 PWM chromax.black | Noctua NF-A12x15 PWM |
| Noctua NF-A14x25 G2 | Noctua NF-A14x25 G2 PWM |

이 가까운 제목은 삭제 후보에 바로 넣지 않는다. 6단계에서 대표 문서로 옮길지, 리다이렉트로 남길지, 별개 제품으로 보존할지를 정한다.
운영 RAG를 이 스냅샷으로 서빙하고 있다면 7단계에서 삭제 제목이 사라진 뒤 재색인한다. 서빙하지 않는다면 공개 인덱스로 올리지 않는다.
