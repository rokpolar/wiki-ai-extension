# SFFWiki Build Studio 기획 및 개발 계획

> **문서 목적**: SFFWiki에 포토리얼리스틱 3D 가상 조립 시뮬레이터(**SFFWiki BUILD STUDIO**)를 추가하기 위한 제품 방향, 시스템 아키텍처, `gpt-6.3-astra` 기반 3D 에셋 파이프라인, 단계별 로드맵을 정리합니다.
>
> **작성일**: 2026-12-13

---

## 1. 개요 및 제품 방향

### 1.1 핵심 포지셔닝
- **목표**: 사용자가 SFF PC 부품을 구매·조립하기 전에 **완성된 시스템의 외관, 색상 조합, 내부 구성**을 실제 사진에 가까운 품질로 미리 확인하고 스냅샷을 공유할 수 있는 웹 기반 3D 빌드 스튜디오 구축.
- **비목표 (명확한 범위 제한)**:
  - 1~2mm 공차 수준의 CAD 정밀 간섭/조립 가능 여부 보장 (케이블 굽힘 반경, 라이저 장력, 제조 공차 등 실물 변수로 인한 오차 리스크 회피)
  - CFD 기반 실제 발열·유체 해석
- **호환성 안내 원칙**:
  - 3D 메쉬 간섭 판정 대신, 기존 **SFFWiki DB 스펙 수치 기반 참고 경고**(예: 쿨러 높이 초과, GPU 길이 여유 등)를 병행 표시하고, 3D 화면은 **시각적 참고용**임을 명확히 안내합니다.

### 1.2 기대 효과
- **SFFWiki 대표 차별화 기능 확보**: 텍스트/표 중심 위키에서 직관적인 3D 비주얼 체험으로 확장
- **커뮤니티 바이럴 및 위키 유입**: 스튜디오 스냅샷 + 부품 리스트가 포함된 **빌드 카드 이미지** 및 공유 링크를 위키 게시글·외부 커뮤니티에 손쉽게 공유 가능

---

## 2. 시스템 아키텍처 및 서버 부담 전략

핵심 원칙은 **모든 3D 렌더링과 고해상도 스냅샷 생성을 사용자 브라우저(GPU)에서 처리**하여 서버 GPU 없이 낮은 비용으로 운영하는 것입니다.

```mermaid
flowchart LR
    subgraph Server["SFFWiki 서버 (FastAPI + Redis + DB)"]
        SpecAPI["제품 스펙 / 호환성 규칙 API"]
        BuildAPI["빌드 구성 저장 / 공유 URL API"]
    end

    subgraph CDN["정적 에셋 스토리지 (Cloudflare R2 + CDN)"]
        Assets["최적화 GLB (Meshopt) / KTX2 텍스처 / HDRI"]
    end

    subgraph Client["사용자 브라우저 (React + Three.js / R3F)"]
        Viewer["실시간 PBR 3D 뷰포트"]
        Snap["소켓 기반 부품 장착 및 교체"]
        Studio["촬영 스튜디오 (고품질 스냅샷 / 빌드 카드)"]
        Airflow["에어플로우 시각화 (참고용)"]
    end

    SpecAPI --> Viewer
    BuildAPI <--> Viewer
    Assets -- "immutable 장기 캐시" --> Viewer
    Viewer --> Snap
    Viewer --> Studio
    Viewer --> Airflow
```

### 서버·트래픽 부담 최소화 방안
- **서버 역할 최소화**: JSON 형태의 제품 스펙, 호환성 경고 계산, 사용자 빌드 설정(케이스/부품 ID/카메라/조명 프리셋) 저장만 담당.
- **Zero-Egress CDN 활용**: GLB·KTX2·HDRI 등 대용량 정적 파일은 Cloudflare R2 등 송신 트래픽(Egress) 비용이 없는 오브젝트 스토리지 + CDN으로 배포하고 해시 기반 장기 캐시(`Cache-Control: public, max-age=31536000, immutable`)를 적용.
- **클라이언트 기기별 품질 자동 조절**:
  - **Desktop High**: 고해상도 그림자, AO, Bloom, 촬영 시 고품질 누적 렌더(선택적 패스트레이싱)
  - **Desktop Standard**: 표준 PBR + HDRI + Contact Shadow
  - **Mobile Safe**: 폴리곤/텍스처/해상도 제한(iOS Safari WebGL 메모리 OOM 방지) 및 래스터 스냅샷 폴백

---

## 3. 3D 모델링 및 에셋 파이프라인 (`gpt-6.3-astra` 전담)

모든 3D 모델링은 **`gpt-6.3-astra`가 전담**합니다. 현재 확보된 [LP-P8/model/build.py](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/LP-P8/model/build.py)와 [T1](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/T1) 제작 방식을 확인한 결과, **`bpy` (Blender 4.5.3) + `numpy` + `shapely` 기반 파라메트릭 Python 스크립트**로 매니폴드 메쉬·CNC 베벨·분해 벡터·Cycles 레퍼런스 렌더까지 일괄 생성하는 구조가 이미 정립되어 있습니다.

이 기존 파이프라인을 기반으로 **표준 3D 에셋 규격(Asset Spec)**과 **웹 최적화·자동 검증 단계**만 덧붙이면 여러 부품이 케이스 내부에 자동으로 결합되는 확장 가능한 구조가 완성됩니다.

### 3.1 기존 LP-P8 모델 분석 결과 (실측 기준)

| 항목 | 현재 상태 ([LP-P8.glb](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/LP-P8/model/LP-P8.glb)) | 시뮬레이터 적용 시 포인트 |
| :--- | :--- | :--- |
| 모델링 방식 | `build.py` (201줄, `bpy` + `shapely`, 1:1 mm 정밀 생성) | 파라메트릭 구조라 소켓 추가·경량화·컬러 변경이 매우 쉬움 |
| 부품 구성 | 63개 개별 매니폴드 메쉬 (`P/I/C/S/R/M/B/H` 접두사) | `userData.label`, `part`, `travel`(분해 벡터), `vents` 이미 내장 |
| 좌표계 (Blender) | 폭 `X=170mm`, 깊이 `Y=330mm`(전면 `-Y`, 후면 `+Y`), 높이 `Z=262mm`(바닥 `Z=0`, 창 `-X`) | glTF Export 시 자동으로 Y-up 미터(`*0.001`) 변환됨 |
| 용량/폴리곤 | 181,620 트라이 / 원본 6.2MB (gzip 약 2.1MB) | 302개 통풍구 슬롯 전체에 `BEVEL segments=3` 적용된 것이 주원인 → 웹용 Export에서 내부 슬롯 베벨 `segments=1` + `gltfpack` 적용 시 대폭 절감 가능 |
| 렌더링 격차 | [LP-P8.png](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/LP-P8/model/LP-P8.png) (Cycles AgX + 4 소프트박스 + 바닥)은 제품 사진급 / 기존 [viewer.js](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/LP-P8/model/viewer.js)는 톤매핑·그림자·AO·바닥 없음 | Three.js 스튜디오 렌더러(AgX/ACES 톤매핑, Softbox Lightformer HDRI, ContactShadow, N8AO, 유리 재질)만 제대로 구성해도 사진 품질에 크게 근접 가능 |

#### LP-P8 내부 장착 기준 좌표 (`build.py` 실측값 — 장착면 기준)
이미 `build.py`에 하드웨어 장착 구조가 정확히 모델링되어 있어 Empty 소켓 노드로 바로 노출할 수 있습니다.

| 소켓 ID | 장착면 / 기준점 (Blender mm) | Three.js (m) | 부품 방향축 (Three.js) |
| :--- | :--- | :--- | :--- |
| `socket_mobo_itx` | 스탠드오프 상단 `X=64`, 홀 패턴 중심 `(Y 68.5, Z 152.5)` | `(0.064, 0.1525, -0.0685)` | 보드 앞면 `-X` (창 방향) |
| `socket_psu_sfx` | `S01` 브래킷 하면 중심 `(0, -80, 233)` | `(0, 0.233, 0.080)` | 본체 `-Y` 하향 장착 |
| `socket_gpu_pcie` | `P07` 내면 `Y=157`, 슬롯 개구부 중심 `(2, 42)` (잠금바 `X=-63`) | `(0.002, 0.042, -0.157)` | 카드 전면 `+Z`, 폭 `-X` |
| `socket_fan_top_1` | `S04/S05` 레일 하면 `Z=254`, `(X 0, Y 69)` | `(0, 0.254, -0.069)` | 배기 `+Y` |
| `socket_fan_front_1` | `S06/S07` 레일 후면 `Y=-153`, `(X 0, Z ~152)` | `(0, 0.152, 0.153)` | 흡기 `-Z` |
| `socket_fan_rear_1 / 2` | `P07` 내면 `Y=157`, `(X -26, Z 120 / 212)` | `(-0.026, 0.120 / 0.212, -0.157)` | 배기 `-Z` (상단 92mm은 상판·레일 간섭 참고 경고 대상) |

### 3.2 에셋 2-Tier 전략

| 구분 | 대상 부품 | 제작 방식 (`gpt-6.3-astra`) | 목적 |
| :--- | :--- | :--- | :--- |
| **Tier 1: 정밀 모델** | 주요 SFF 케이스(LP-P8, FormD T1 등), 인기 GPU(RTX FE 등), 인기 공랭/수랭 쿨러, 대표 SFX 파워·시스템 팬 | `bpy` 파라메트릭 스크립트로 실제 제품 형상·비율·재질(아노다이징 알루미늄, 메쉬, 유리 등)을 반영한 고품질 GLB + 컬러/재질 바리에이션 | 스튜디오 촬영 시 포토리얼 품질 확보 |
| **Tier 2: 모듈형 파라미터 템플릿** | 정밀 모델 미등록 GPU, 메인보드, SFX/SFX-L/ATX 파워, RAM, SSD, 팬 | 단순 박스가 아닌 **실제 부품 디테일(팬 블레이드, 방열판, 슈라우드 베벨, I/O 쉴드, 커넥터 등)을 갖춘 가변 치수 템플릿**으로 위키 스펙에 맞춰 자동 생성 | 수천 개 부품 지원 + 스튜디오 샷 이질감 최소화 |

> **컬러·재질 바리에이션 전략**: 동일 지오메트리에 재질 프리셋(`6061 • Obsidian`, 실버/티타늄 아노다이징, 화이트/블랙 팬, 메쉬/스모크 글라스 패널 등)을 분리해 적은 모델링 비용으로 다양한 감성 조합을 제공합니다.

### 3.3 표준 3D 에셋 규격 (Asset Spec)

`gpt-6.3-astra`가 생성하는 모든 모델은 기존 `build.py` 규약을 확장한 아래 표준을 준수합니다.

1. **좌표계 및 단위**:
   - **Blender 제작 기준**: Z-up, mm 단위 설계 후 `* 0.001` 적용 (케이스 전면 `-Y`, 후면 `+Y`, 창 측판 `-X`, 바닥 `Z = 0`).
   - **glTF Export 결과**: glTF 2.0 표준(**Y-up**, **1 unit = 1m**, `export_apply=True, export_extras=True`).
2. **부품별 원점(Pivot) 규칙**:
   - **케이스**: 본체 바닥면 중심 (`Z = 0`, 받침은 `-Z`)
   - **메인보드**: 스탠드오프 장착면 및 기준 마운트 홀 (보드 앞면 방향 통일)
   - **GPU**: PCIe 슬롯 브라켓 장착 기준점
   - **CPU 쿨러**: CPU IHS 접촉면 중앙
   - **파워(PSU)**: 브래킷 체결면 중앙
   - **시스템 팬**: 프레임 장착면 중앙 (`+Z` = 배기 방향 통일)
3. **메타데이터 및 소켓(Empty 노드) 규약**:
   - 기존 `build.py`의 `extras`(`label`, `part`, `travel`, `vents`) 유지 → 분해도/단독 보기/부품 목록 자동 연동.
   - 케이스 GLB 내부에 표준 Empty 소켓 노드(`socket_mobo_itx`, `socket_psu_sfx`, `socket_gpu_pcie`, `socket_fan_*` 등)를 포함하여 웹 뷰어가 하드코딩 없이 부품을 자동 스냅.
   - 스파인 오프셋이 있는 샌드위치 케이스(예: FormD T1 2.0~3.25슬롯 모드)는 메타데이터 JSON으로 오프셋 테이블 정의.
4. **재질 및 웹 경량화 규칙**:
   - PBR Metallic-Roughness 워크플로우 사용, 재질명 규약 통일(런타임 컬러/마감 스왑 지원).
   - **웹용 Dual-Export**: 원본 `.blend`/고해상도 렌더용은 `BEVEL segments=3`을 유지하되, 웹 배포용 `.glb`는 통풍구 내부 베벨을 `segments=1`(또는 외곽 2 / 내부 1)로 낮추고, 미세 타공 메쉬는 알파/노멀맵 또는 인스턴싱으로 처리해 원거리 모아레(Moire)와 폴리곤 폭증을 방지.
5. **폴리곤·용량 목표 예산**:
   - 케이스 (웹용): 30,000 ~ 80,000 트라이 이하 (Meshopt 압축 후 0.8~1.8MB 목표)
   - 주요 대형 부품(GPU/메인보드/쿨러): 각 15,000 ~ 40,000 트라이 이하
   - 전체 조립 씬 합계: 200,000 ~ 300,000 트라이 이내 (모바일 Safari WebGL 메모리 안정성 확보)

### 3.4 자동 후처리 및 QA 파이프라인
`gpt-6.3-astra`의 `build.py` 출력물은 배포 전 자동 스크립트를 통과시킵니다.
1. **규격 검증(Validator)**: 매니폴드 검사(기존 `build.py` 내장), 필수 `socket_*` 노드 존재 여부, 바운딩박스(위키 DB 치수 대조), `extras` 필드 누락 체크
2. **최적화(Optimizer)**: `gltfpack -cc -kn -km -ke` 기반 **Meshopt 압축**(노드·재질명·`extras` 메타데이터 보존 필수) + **KTX2(Basis Universal) 텍스처 압축** + 중복 머티리얼 병합
3. **자동 레퍼런스 렌더**: 기존 Cycles 3종 렌더(`대표`, `Exploded`, `Rear`)를 QA 기준으로 활용

---

## 4. 핵심 기능 명세 및 우선순위

### 4.1 기능 우선순위

| 기능 | 중요도 | 난이도 | 서버 부담 | 비고 |
| :--- | :---: | :---: | :---: | :--- |
| 실제 제품과 유사한 3D 모델링 (`gpt-6.3-astra`) | ★★★★★ | 중~높음 | 없음 | Asset Spec 준수 필수 |
| 재질(PBR) 및 광원(HDRI/그림자) | ★★★★★ | 중간 | 없음 | 알루미늄·메쉬 질감이 핵심 |
| 부품 교체 및 색상 조합 (자동 스냅) | ★★★★★ | 중간 | 매우 낮음 | 소켓 기반 장착 + 재질 스왑 |
| 촬영 스튜디오 & 고품질 스냅샷 | ★★★★★ | 중간 | 없음 | 빌드 카드 이미지 생성 포함 |
| 빌드 저장 및 URL 공유 | ★★★★☆ | 낮음 | 낮음 | JSON 직렬화 + 단축 URL |
| 위키 DB 스펙 기반 참고 호환성 경고 | ★★★★☆ | 낮음 | 낮음 | 기존 SFFWiki DB 수치 재활용 |
| 에어플로우 시각화 (1~2단계) | ★★★☆☆ | 낮음~중간 | 없음 | 참고용 명시, 반투명 모드 연동 |
| 분해도 (Exploded View) | ★★★☆☆ | 낮음 | 없음 | 부품별 분해 벡터 기반 애니메이션 |
| 3D 메쉬 정밀 간섭 검사 | ★☆☆☆☆ | 높음 | 없음 | 본 계획 범위 제외 (장기 검토) |

### 4.2 렌더링 품질 설계
- **실시간 인터랙션 모드**:
  - PBR Material (아노다이징 알루미늄, 브러시드 메탈, 플라스틱, 강화유리, 고무)
  - HDRI/소프트박스 환경광 + AgX Tone Mapping (Blender 레퍼런스 기준)
  - Ambient Occlusion (N8AO/SSAO) + Contact Shadow + 선택적 Bloom(RGB)
- **고품질 촬영 패스 (스냅샷 시점)**:
  - 촬영 버튼 클릭 시 일시적으로 고해상도 렌더링 수행
  - 데스크톱 환경에서는 `three-gpu-pathtracer` 등 클라이언트 GPU 기반 프로그레시브 패스트레이싱 옵션을 검토하여 스튜디오 사진급 반사·간접광·소프트 섀도우 구현 (모바일/저사양은 멀티샘플 래스터 고해상도 렌더로 자동 폴백)

### 4.3 촬영 스튜디오 모드
- **조명/배경 프리셋**: 화이트 스튜디오, 블랙 스튜디오, 자연광 데스크, 따뜻한 원목 데스크, 다크 게이밍 룸, 제품 광고용 림라이트
- **카메라 설정**: 초점거리(35mm / 50mm / 85mm / 135mm), 피사계 심도(DoF), 노출 및 색온도(K), 프리셋 구도(정면/측면/아이소메트릭/내부 클로즈업), 사용자 카메라 위치 저장
- **스냅샷 내보내기**:
  - 해상도: FHD / QHD / 4K
  - 포맷/비율: 투명 배경 PNG, 1:1 / 4:3 / 16:9
  - **SFFWiki 빌드 카드**: 스냅샷 + 선택 부품 목록 + SFFWiki 워터마크/링크 자동 합성

### 4.4 에어플로우 시각화 (단계적 적용)
- **1단계 (우선 구현)**: 팬별 흡기(파란색)/배기(붉은색) 방향 화살표 + 팬 방향 반전 토글 + 케이스 반투명(X-Ray) 보기
- **2단계 (후속 확장)**: 팬 RPM에 연동되는 공기 흐름 파티클/유선 애니메이션
- 화면 내 **“실제 열해석이 아닌 방향 참고용 시각화”** 안내 문구 상시 표기

### 4.5 예상 인터페이스 구성

```text
┌────────────────────────────────────────────────────────┐
│ SFFWiki BUILD STUDIO                    저장  공유  📷 │
├──────────────┬──────────────────────────┬──────────────┤
│ 부품 구성    │                          │ 스튜디오 설정│
│              │                          │              │
│ 케이스       │                          │ 조명 프리셋▾ │
│ LP-P8   [색] │                          │ 밝기 ━━━●━   │
│              │       3D VIEWPORT        │ 색온도 5500K │
│ 메인보드     │   (회전 / 확대 / 스냅)   │ 렌즈   85mm  │
│ B850-I       │                          │ DoF      ON  │
│              │                          │ 그림자   ON  │
│ 그래픽카드   │                          │ RGB      ON  │
│ RTX 5090 FE  │                          │ 투명도  0%   │
│              ├──────────────────────────┤              │
│ 파워 / 쿨러  │ ℹ 스펙 참고: GPU 여유 8mm│ [스냅샷 촬영]│
│ SF1000 / ... │ ⚠ 쿨러 높이 확인 필요    │ [빌드 카드]  │
├──────────────┴──────────────────────────┴──────────────┤
│  조립 모드    │  촬영 모드    │  에어플로우  │  분해도 │
└────────────────────────────────────────────────────────┘
```

---

## 5. 단계별 개발 로드맵

기존 SFFWiki 운영 서비스에는 영향을 주지 않고 **독립 프로토타입 검증 → 위키 통합** 순으로 진행합니다.

### Phase 0: 에셋 표준 및 `gpt-6.3-astra` 파이프라인 구축
- 기존 [LP-P8/model/build.py](file:///Users/rokpolar/Documents/ChatGPT/wiki%20plugin/LP-P8/model/build.py) 규약을 기반으로 3D Asset Spec 확정 (좌표계, 원점, `socket_*` Empty 노드, PBR 재질명, 웹용 베벨/폴리곤 예산)
- `gpt-6.3-astra` 모델링 프롬프트/스크립트 템플릿 정립
- GLB 자동 검증·최적화 파이프라인(`gltfpack` + KTX2) 구축
- 기존 **LP-P8** 및 **T1** 모델에 `socket_*` 노드 추가 및 웹 경량 Export 패스 적용

### Phase 1: LP-P8 독립 스튜디오 프로토타입 ✅ 완료
- 독립 웹 앱(React + TypeScript + Three.js `StudioEngine`)으로 뷰포트 구축 (React 19, AgX 톤매핑, 50mm 기본 렌즈, 5종 3D 스튜디오 룸, 타일드 SSAA 4K 스냅샷, 온디맨드 렌더링 최적화)
- 실물 `gpt-6.3-astra` 5종 GLB 장착 (`B850-I`, `Trident Z5 RGB`, `RTX 5090 FE` 수평 카이랄성 정규화 및 PCIe 직결, `PA120 Mini Black`, `SF1000`), 24핀/12V-2x6 브레이드 케이블 무간섭 배선

### Phase 2: SFFWiki 통합 MVP ✅ 완료 (`prototypes/build-studio/`)
- **에셋 경량화 (`scripts/optimize_t1.py` + `scripts/pack_glb.mjs`)**: FormD T1 (`T1.glb`) 외곽 CNC 프레임을 보존하면서 `P01~P04` 967k 트라이 타공을 2트라이/면 UV 타공 시트(`T1 Perf Top/Bottom/Side`, 절차적 `alphaMap`+베벨 `normalMap`+`roughnessMap`)로 치환 후 Meshopt 압축(**46.9MB → 454KB / 83,944 트라이**), `LP-P8.glb` Meshopt 압축(**6.2MB → 1.33MB**)
- **멀티 케이스 3D 엔진 (`src/engine/caseRegistry.ts`)**: `LP-P8`(다이렉트) 및 `FormD T1 V2.1 TwoTone`(샌드위치, 양측 메쉬 슬라이드 개폐, 2.0~3.25슬롯 동적 스파인 오프셋, 하단 듀얼 120mm 팬, 케이스별 케이블 경로) + Tier 2 가변 치수/컬러 파라메트릭 빌더 (`low-profile` C형/언더팬 쿨러 등 30종 카탈로그)
- **SFFWiki 호환 FastAPI 백엔드 (`prototypes/build-studio/backend/`)**:
  - `GET /api/studio/catalog` (`rokpolar/sffwiki` v3 필터 JSON 어댑터 + 시드 병합)
  - `POST /api/studio/compatibility` (LP-P8 및 FormD T1 스파인 2.0~3.25슬롯 동적 한도 계산, 최적 스파인 제안)
  - `POST /api/studio/builds` & `GET /api/studio/builds/{id}` (SQLite WAL / Redis 공용 저장소, 단축 ID, 속도/용량 제한, 카메라 시점 포함 복원)
- **프론트엔드 통합 (`src/App.tsx`, `src/api/studioApi.ts`)**: 2케이스 전환 UI, FormD T1 2.0~3.25 스파인 슬롯 바, 부품 검색/컬러 커스터마이징, 실시간 API/오프라인 자동 폴백, 빌드 저장 및 `?build=<id>` 공유 URL 복원, 빌드 카드 PNG 내보내기

- **운영 격리 배포 ✅ 완료**: `sffwiki` 서버(`studio_extension_api`, `127.0.0.1:49221`) + Nginx `/build-studio/` 공개(`https://sffwiki.org/build-studio/`), 하드웨어 5종 GLB 추가 경량화 및 CDN 오프로딩 설계 완료 ([build-studio-traffic-optimization.md](file:///Users/rokpolar/wiki-ai-extension/docs/build-studio-traffic-optimization.md))

### Phase 3: 고도화 및 생태계 확장

#### 1순위 (핵심 방향 — 웹 실사 스튜디오 + 무트래픽 아키텍처)
- **Cloudflare R2 에셋/HDRI 오프로딩 (`VITE_MODEL_BASE_URL`) ✅ 운영 전환 완료**:
  - 버킷 `sffwiki-studio-assets` · 커스텀 도메인 `https://models.sffwiki.org/releases/v1` 연결 및 18개 에셋(22.23 MB, `Cache-Control: public, max-age=31536000, immutable`, `https://sffwiki.org` CORS) 배포 완료
  - 실운영 Chrome 네트워크 검증: 3D 모델 요청 **100% Cloudflare R2 직결**, Oracle 서버 3D 송신량 **0 bytes** 확인
- **브라우저 GPU 패스트레이싱 스냅샷 (`three-gpu-pathtracer`) ✅ 완료**:
  - 평소 조작(회전·조립·에어플로우)은 경량 실시간 WebGL2 뷰포트 유지, 초기 번들 증가 0KB (`pathtracerSnapshot-*.js` ~63KB gzip 지연 로드)
  - **[실사 PT]** 모드 선택 시 방문자 GPU에서 Meshopt 정점 자동 디퀀타이즈 + `CENTER` BVH + 스튜디오 HDR Equirectangular 환경맵(천정 극점 MIS NaN 가드) + `ShapedAreaLight` + `PhysicalCamera`(매크로 f/8 DoF) + **건축용 다크 틴트 강화유리 오버라이드** + **1프레임 알파 타공 지원 G-Buffer 기반 3-패스 A-Trous Wavelet GPU 디노이저**(AgX 톤매핑 + sRGB 일괄 출력)로 실사 스냅샷 생성 (`24 / 48 / 96` 샘플 선택)
  - **하드웨어·OS 자동 프로파일러 & 실측 동적 GPU 페이싱 (`gpuProfile.ts`)**: CPU 소프트웨어 렌더러 감지(PT 자동 차단·에어플로우 15fps 절전), Windows/macOS/Linux/iOS/iPadOS/Android 및 외장·Apple Silicon·내장 GPU 자동 판별, `gl.fenceSync` 실측 시간 기반 동적 타일 세분화(Windows 2초 TDR 방어)·고속 외장 GPU 멀티타일 배치·UI `쾌적 모드 / 빠른 모드` 토글 제공

#### 2순위 (병행/후속 고도화)
- **실물 3D 부품 에셋 확장 ✅ 12종 실물 GLB 운영 반영**:
  - 케이스 2종 (`LP-P8`, `FormD T1 V2.1 TwoTone`) + 실물 부품 12종 (`ROG STRIX B850-I`, `Trident Z5 RGB`, `T-CREATE EXPERT DDR5 Black/White`, `RTX 5090 FE`, `Corsair SF1000`, `ASUS ROG Loki SFX-L 1000W`, `PA120 Mini Black`, `AXP90-X47 Full Copper`, `MasterLiquid 240 Atmos Black/White` 펌프+240mm 라디 2분할 GLB, `Noctua NF-A12x25 Classic Brown` 싱글/듀얼 풀링)
- **에어플로우 시각화 (2-Tier 구조) ✅ 1·2단계 완료**:
  - **기본 모드 (팬 역할 기반 진단 + 3D 유선)**: 시스템 팬(정압/부압 추정 CFM), GPU(플로우스루/오픈에어), CPU 쿨러(타워 수평 관통/탑다운 방사 확산/AIO 라디에이터 집중 배기), PSU(독립 루프) 4종 역할을 구분해 기류 충돌·단락·열기 재순환을 실시간 진단하고, GPU 셰이더 1 Draw Call + `AirflowFrameCache`로 초저부하 시각화
  - **고급 모드 (Phase 4 계획 — 선택적 3D Voxel Mini-CFD)**: 데스크톱에서 사용자가 원할 때 `[고급 3D 열유동 시뮬레이션]` 버튼으로 32³~48³ 격자 GPU 솔버를 2~3초 실행해 장애물 회피 와류와 단면 열정체(Hotspot) 히트맵을 상대 비교 (서버 부담 0%)
- **SFFWiki 실서비스 연동 ✅ 완료 (Sonnet 5.5 감사 통과 · 운영 반영)**:
  - `filter_extension_api` 내부 네트워크 실시간 동기화(540+종 SFFWiki DB 부품, `source="sffwiki+seed"`, 위키 문서 바로가기), `MediaWiki:Sidebar` 네비게이션 연결, `?build=<id>` 공유 URL 복원
  - *(운영 빌드 갤러리 운영 계획은 제외)*
- **일체형 수냉(AIO) 지원 ✅ 완료 (Sonnet 5.5 감사 통과 · 운영 반영)**:
  - 4요소 분리 구조: 워터블록(`socket_cooler_cpu`) + 120/240/280/360mm 라디에이터(`socket_fan_top_1` 자동 점유, `radiatorGlbUrl` 실물 GLB 지원) + 라디에이터 팬 + 피팅(`aio_port_block_1/2` ↔ `aio_port_rad_1/2`) 기반 **동적 2가닥 브레이드 수냉 튜브** 자동 라우팅 (FormD T1 스파인 이동 연동, 분해도 자동 숨김, RAM/PSU 무간섭)
  - 2중 호환성 검사(펌프 높이 vs 스파인 한도, 라디에이터 규격 `radSupportMm` + 라디/팬 총 스택 두께 `maxRadiatorStackMm` — T1 46mm 한도 시 15mm 슬림 팬 권장 경고) + SFFWiki DB 수랭 쿨러 동기화 + `coolerRole: 'aio'` 에어플로우 연동
- **커뮤니티 3D 모델 업로드·자동 검수 샌드박스 ✅ 완료 (Sonnet 5.5 감사 통과 · 운영 반영)**:
  - [sffwiki-3d-asset-spec.md](file:///Users/rokpolar/wiki-ai-extension/docs/sffwiki-3d-asset-spec.md) 표준 기반 100% 브라우저 로컬 `.glb` 자동 검수(`?mode=submit` / 상단 **`3D 검수`** 버튼): GLB 매직 헤더·외부 URI 차단·Meshopt/KTX2 디코딩·실측 바운딩 박스(mm) vs SFFWiki DB `±5mm` 대조·음수 스케일/행렬식·필수 `socket_*`/`mate_*`/`port_*`·폴리곤/용량/텍스처 예산·`SFF_*` PBR 재질 검사 + Markdown 리포트 & AI 프롬프트 복사
  - **기준 케이스 임시 장착 프리뷰**: LP-P8 / FormD T1 해당 소켓에 원클릭 임시 장착 + 뷰포트 플로팅 HUD(90° 회전·±5mm 미세 이동)로 육안 검수 지원
- **선택적 Pro 로컬 렌더러 (Phase 4 옵션 — 보류)**: 웹에서 저장한 `?build=<id>` 구성을 그대로 불러와 Tauri 데스크톱 앱 또는 로컬 Blender Cycles CLI로 4K/8K 오프라인 렌더를 출력하는 하드코어/위키 에디터용 동반 툴

### Phase 3.5: 커뮤니티 3D 모델 생태계 · 표준화 · 위키 문서 통합 (확정 아키텍처)

다수 위키 기여자가 새 케이스·부품 3D 모델을 지속적으로 올릴 수 있도록 아래 3단계로 확장합니다. 상세 재질·좌표 규약은 [sffwiki-3d-asset-spec.md](file:///Users/rokpolar/wiki-ai-extension/docs/sffwiki-3d-asset-spec.md)를 기준으로 합니다.

- **Step 1 — 표준화 · 케이스 고유 디테일 · 위키 기반 외관 추출 ✅ 완료**:
  - **재질 정규화 & 고정 파츠 규칙**: `SFF_Case_Primary` / `SFF_Case_Secondary` / `SFF_Case_Fixed_*` (예: FormD T1 측면 블랙 메쉬 전 색상 고정) / `SFF_LED_Fixed_*` / `SFF_LED_ARGB` 규칙과 `StudioEngine` Material Normalizer(순수 검정 클램프, 공통 알루미늄 그레인, LED 계층 분리) 적용
  - **케이스별 공식 출시 색상 (`finishes[]`)**: 전역 5색 팔레트를 폐기하고 케이스별 실제 출시 색상만 선택 가능하도록 전환 (커스텀 도색은 향후 확장으로 분리)
  - **위키 문서 기반 외관 자동 추출 (`case_appearance.py`)**: SFFWiki 케이스 문서/필터 데이터에서 1차 규칙 파싱 + 2차 경량 LLM 1회 분석(SQLite 캐싱)으로 출시 색상·고정 파츠·기본 LED 프로필을 자동 추출
  - **`wikiTitle` 양방향 매핑 레지스트리**: 실물 GLB 에셋과 라이브 SFFWiki DB 문서를 `wikiTitle`로 1:1 매핑해 중복 통합 및 `GET /api/studio/asset-by-page` API 기반 마련
- **Step 2 — 위키 문서 스마트 자동 3D 턴테이블 임베드 ✅ 완료**:
  - 경량 단일 부품/케이스 3D 턴테이블 뷰어(`EmbedEngine.ts` · `EmbedViewer.tsx`, `?embed=part&title=<문서명>` / `?embed=case&case=<id>`) + 코드 스플리팅(`main.tsx`)으로 임베드 시 풀 스튜디오 번들 미로드
  - MediaWiki 자동 임베드 로더(`public/embed-loader.js` → `/build-studio/embed-loader.js`) + `GET /api/studio/asset-by-page` 파일 용량(`fileSizeBytes`)·프리뷰(`previewUrl`)·스튜디오 딥링크(`?part=<id>`) 연동
  - Cloudflare R2 Zero-Egress + `IntersectionObserver` 뷰포트 지연 로드·이탈 시 `postMessage` GPU 0% 정지 + 정적 WebP 프리뷰 폴백 + `saveData`/모바일 2.5MB 초과 클릭 가드 적용
- **Step 3 — 커뮤니티 웹 직접 업로드 + 최소 검수 1클릭 승인 큐 (예정)**:
  - 브라우저 사전 검수(`glbValidator.ts`) 통과 파일 직접 업로드 → 서버 자동 Meshopt 압축·프리뷰 생성·R2 `pending/` 적재 → 관리자 1클릭 승인으로 R2 `releases/` 승격 및 위키·스튜디오 즉시 반영

---

## 6. 검증 체크리스트 (실측 결과)

- [x] **렌더링 품질**: AgX + 소프트박스 PMREM + 50mm 렌즈 3D 스튜디오 룸 + 타공 알파/베벨 노멀맵 + G-Buffer A-Trous 실사 패스트레이싱으로 스튜디오 사진급 질감 확인
- [x] **타공판 시인성**: `T1 Perf Side/Top/Bottom` 512px 심리스 타일 + 이방성 필터링 + 알파 테스트 G-Buffer로 원거리·사선 모아레 및 디노이저 번짐 억제 확인 (`454KB` GLB)
- [x] **최적화 효과**: LP-P8 (`1.33MB`) + FormD T1 (`0.44MB`) + 실물 부품 12종 Meshopt 압축 (평균 0.3~1.4MB)
- [x] **모바일 실기기 확인**: 실기기 테스트 완료 (프론트엔드 모바일 UI 세부 폴리싱은 추후 별도 진행)
- [x] **소켓 및 스파인 일관성**: `caseRegistry.ts` 소켓 추상화 + `computeMoboMateWorldPositions` + `2.0~3.25` 슬롯 스파인 이동 및 `?build=<id>` 복원 검증 완료
