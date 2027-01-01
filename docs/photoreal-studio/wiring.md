# Build Studio 자동 배선

웹 케이블 설정에서 **여분 케이블 정리 (실험)** 를 켜거나 링크에 `cableStudy=1`을 넣으면 기본 전원선 길이에 맞춰 수납을 시도한다. [케이스와 파워별 결과](cable-storage-study.md)를 참고한다. 기본 설정에서는 꺼져 있다.

웹과 Blender 사진 모두 닫힌 케이스에서 먼저 선을 배치한다. 측판을 열거나 촬영 각도를 바꿔도 같은 조립 구성에서 선의 위치가 유지된다. 웹과 사진을 비교할 때는 케이스뿐 아니라 부품, 장착 위치, 스파인, 배선 밀도와 스타일도 맞춘다. 사진 예제의 경량화 GLB와 웹의 원본 GLB는 좁은 틈의 판정이 다를 수 있다.

## 웹에서 확인

새 고화질 빌드는 전체 배선을 표시한다. 모바일·표준 등급은 기본 배선으로 시작한다. 케이블 설정에서 끔, 기본, 전체를 선택한다. 예전 링크의 `showPowerCables`와 저장된 설정은 유지된다. 분해하거나 부품을 이동하는 동안에는 연결선을 숨긴다.

저장소의 `prototypes/build-studio`에서 `npm run dev`를 실행하고 [Terra 내부](http://127.0.0.1:5178/?case=fractal-design-terra&open=1&angle=interior&cableDensity=full&cableStyle=titanium-grey) 또는 [T1 내부](http://127.0.0.1:5178/?case=formd-t1&open=1&angle=interior&cableDensity=full&cableStyle=titanium-grey)를 연다. 케이스 정의에서 배선을 지원하지 않는 모델은 기존 설정을 따른다. 전체 배선은 부품 로딩이 끝나면 동기 계산하므로 조립 변경 시 대기가 생길 수 있다.

## 정적 사진

[모델 준비](README.md#모델-준비)를 완료한 뒤 같은 폴더에서 실행한다. 단일 케이스와 부품의 자체 포함 GLB, 장착 소켓이 필요하다. 단자나 배선 좌표를 따로 입력할 필요는 없다.

```json
{
  "cables": "auto",
  "cableDensity": "full",
  "cableStyle": "titanium-grey"
}
```

위 세 필드를 조립 JSON에 넣는다. 실행할 때 `VITE_CABLE_STUDY=1`을 설정하면 파워 사양에서 목표 길이를 읽는다. 조립 JSON에 `"cableLengthsMm": {"atx24": 350, "eps8": 480}`처럼 원하는 길이를 직접 넣어도 수납 기능이 켜지며, 생략한 항목에는 카탈로그 값이 적용된다. `auto`만 지정하면 전체 배선과 검은 슬리브가 기본이다. `essential`은 주 전원과 라이저 위주이며 `off`는 자동 생성을 건너뛴다. 예전 `points_mm` 배열은 수동 연출용으로 계속 지원된다. `cables`를 생략하면 자동 배선이 실행되지 않는다.

```sh
python3 render_xplat.py --assembly examples/t1-wired.json --view flat-open-studio --pose flat-board --tint neutral --size 1440x810 --samples 40 --preset fast-photo --out ../../../../outputs/wiring/t1-board.png
python3 render_xplat.py --assembly examples/t1.json --view hero-34 --camera examples/gpu-view.json --tint neutral --fstop 0 --size 1280x720 --samples 40 --preset fast-photo --out ../../../../outputs/wiring/gpu-black.png
python3 -m unittest test_route_cables.py test_hw_profile.py test_render_queue.py
```

두 번째 명령에서 회색 확대 사진을 재현하려면 `t1.json`과 같은 디렉터리에 사본을 만들고 `"cableStyle": "titanium-grey"`를 추가한다. `gpu-view.json`은 촬영 위치만 지정한다. 웹의 책상 뒤 AC·디스플레이 케이블은 케이스 단독 사진에 포함되지 않는다.

## 배선 원리

- [Terra 조립 사례](https://www.reddit.com/r/sffpc/comments/1n3vw6e)에서는 파워 뒤와 보드 사이 공간을 활용한다. [T1 사례](https://www.reddit.com/r/FormD/comments/1bszdc1)에서는 수랭 호스와 라이저에 따라 전원선 길이와 고정 위치가 달라진다. 두 사례는 설계 참고용이며 개별 경로를 복사하지 않았다.
- 부품의 단자 마커를 우선 사용한다. 없으면 커넥터 형상, 장착 방향, 보드의 빈 헤더 자리에서 추정한다. 수랭 호스와 라이저를 먼저 고려하고 전원선과 보조선을 차례로 배치한다.
- 넓은 24핀 묶음이 크게 우회하면 6열 4단 후보도 비교한다. 꽂히는 방향은 고정하고, 자유 구간은 파워와 보드 모서리 또는 나란한 선 쪽으로 모은다. 장력과 처짐, 비틀림을 반영하고 여유가 부족하면 변형을 줄이거나 기존 경로를 유지한다. 빗을 놓을 공간이 부족해도 선은 유지한다. 무슬리빙 실리콘은 빗 없이 더 많이 비틀릴 수 있다.
- [웹 배선 엔진](../../prototypes/build-studio/src/engine/assembly/cableAssembly.ts)을 [Node 변환기](../../prototypes/build-studio/scripts/photoreal/route-cables.mjs)에서도 호출한다. Blender는 생성한 GLB를 불러오고 중복 라이저를 교체한다. 사진용 패널 제거와 자세 변경은 그 다음이다.

## 검증과 한계

아래 수치는 이번 정적 사진의 로컬 측정이다. 렌더 로그의 `cable runs (mm)`에서 각 경로 길이를, `omitted`에서 시도했으나 놓지 못한 선을 확인한다. 웹에서는 `cable_assembly.userData`에 `leads`, `terminals`, `omitted`가 있다. 인식되지 않은 단자까지 모두 진단하지는 않는다.

| 조립 예시 | 생성한 경로 | 생략한 경로 |
| --- | --- | --- |
| T1 GPU 측, RTX 5080, 라디에이터 | 라이저, 24핀 119mm, GPU 386mm, EPS 282mm, 라디에이터 팬, 전면 버튼, USB-C | 시도한 7개 모두 생성 |
| T1 보드 측, RTX 5080, AXP90 공랭과 RAM | 라이저, 24핀, GPU, 전면 버튼, USB-C | EPS, CPU 팬 |
| Terra, RTX 5090 FE, AXP90 공랭 | 24핀, GPU, CPU 팬, 하단 팬 | EPS, 전면 버튼 |

T1 두 사진은 부품 구성이 다르다. GPU 측 예제는 라디에이터만 장착해 펌프와 호스가 없다. 웹 LP-P8의 RTX 5090 FE 구성에서는 측판 쪽 GPU 전원선이 생략됐다. 경로가 없다는 결과는 실제 조립 불가능 판정이 아니다.

전원선 길이는 화면의 중심선을 측정한 값이다. 시판 케이블의 고정 길이, 여분을 접어 둔 위치, 규격별 최소 굽힘 반경, 전기적 핀 배열이나 실제 장력은 보증하지 않는다. 촘촘한 구간에서는 가닥끼리 겹치거나 플러그 직후 너무 빨리 꺾일 수 있다. 실제 배선이나 주문 길이를 결정하는 용도로 사용하지 않는다.
