# 전원선 길이와 여분 수납

웹에서 케이블을 **기본** 또는 **전체**로 설정하고 **여분 케이블 정리 (실험)** 를 켠다. CPU 보조 전원선은 전체에서만 보인다. [배선 설정 안내](wiring.md)

## 같은 케이스에서 파워를 바꾸면

Z20에 Loki 1000W와 RTX 5080을 장착했다. 닫힌 조립에서 배선을 계산한 다음 파워와 전원선 세 개만 분리해 Blender로 렌더링했다. 선 끝의 메인보드와 GPU는 숨겼다. 왼쪽부터 CPU, 메인보드 24핀, GPU 단자다. 긴 U자 구간은 여유 공간에 넣은 24핀이다.

| 기존 경로 | 기본 케이블 길이를 반영한 경로 |
| --- | --- |
| 24핀 226mm · GPU 289mm · CPU 483mm | 24핀 450mm · GPU 451mm · CPU 549mm |

목표 길이는 [부품 카탈로그](../../prototypes/build-studio/backend/data/sffwiki_seed.json)의 `specs.cableLengthsMm`에 넣는다. 다른 파워도 모델 ID나 케이스별 경유지를 추가할 필요 없이 확인한 항목만 기록하면 된다. 실측한 커스텀 케이블은 배선 컨텍스트 또는 사진 조립 JSON의 `cableLengthsMm`으로 덮어쓴다. 사양이 없는 선은 길이를 추측하지 않는다.

| 제조사 자료 | ATX 24핀 `atx24` | GPU `12v2x6` | CPU `eps8` | GPU `pcie8` |
| --- | ---: | ---: | ---: | ---: |
| [Corsair SF1000 2024](https://www.corsair.com/ww/en/explorer/diy-builder/power-supply-units/sf750sf850sf1000-platinum-atx-31-everything-you-need-to-know/) | 300 | 400 | 400 | 400 |
| [ASUS ROG Loki SFX-L 1000W](https://rog.asus.com/us/power-supply-units/rog-loki/rog-loki-1000p-sfx-l-gaming-model/spec/?config=90YE00N1-BTAA00) | 450 | 450 | 550 | 450 |
| [Seasonic FOCUS GX 2024 ATX 3.1 750·850·1000W](https://seasonic.com/wp-content/uploads/2024/07/ATX3.1-FOCUS-GX.pdf) | 610 | 700 | 700 | 750 |

## 경로 선택

[배선 엔진](../../prototypes/build-studio/src/engine/assembly/powerCables.ts)은 전원선을 먼저 모두 배치한다. 기존 경로가 길면 가닥을 모아 더 좁은 통로를 다시 찾는다. 여분이 있으면 [수납 계산](../../prototypes/build-studio/src/engine/assembly/cableStorage.ts)에서 파워 뒤, 단자면의 S자와 가장자리 경로를 검토한다. 파워 근처에서 해결되지 않으면 선 중간의 직선 구간에서 완만하게 부풀리거나 U자로 되접는다. 측판과 이웃 선을 고려하고 두 단자를 고정한다. 수납 후보가 막히면 통과 가능한 경로를 남긴다.

웹의 `cable_assembly.userData.cableLengths`와 사진 변환기의 `cableLengths`는 생성된 전원선 중 목표가 있는 선만 보고한다. `targetMm`과 mm 단위로 반올림한 최종 중심선 `routedMm`을 비교한다. 차이가 3mm 이내면 `matched`, 경로가 길면 `overrun`, 여분을 다 넣지 못하면 `unstored`다. 3mm는 시각화용 판정 기준이다. `omitted`는 배치하지 못한 선을 별도로 기록한다.

## 원본 GLB 시험

기본 부품 구성에서 GPU는 MSI RTX 5080 Inspire 3X OC로 고정했다. 스파인 지원 시 3슬롯, 전체 배선, 티타늄 회색이며 수랭 호스를 먼저 배치하지 않았다. 모든 숫자는 mm 단위다. 굵게 표시한 값은 목표에서 3mm 넘게 벗어났다.

| 케이스 | 파워 | 24핀 | GPU | CPU | 생성한 선 유지 |
| --- | --- | ---: | ---: | ---: | ---: |
| FormD T1 | SF1000 | 300 | 400 | 생략 | 7/7 |
| DAN A4-H2O | SF1000 | 300 | 400 | 400 | 6/6 |
| LP-P8 | SF1000 | 300 | 399 | 400 | 7/7 |
| NCASE M2 Round | SF1000 | 300 | 400 | **420** | 6/6 |
| Fractal Terra | SF1000 | 300 | **184** | 생략 | 4/4 |
| Jonsplus Z20 | SF1000 | 300 | 401 | **461** | 4/4 |
| DeepCool CH170 | SF1000 | 300 | 400 | **244** | 5/5 |
| Jonsplus Z20 | Loki SFX-L | 450 | 451 | 549 | 4/4 |
| Jonsplus Z20 | FOCUS GX-850 | 609 | **168** | 699 | 4/4 |

로컬 측정에서 목표 길이에 맞은 전원선은 25개 중 20개다. 24핀 9/9, GPU 7/9, CPU 4/7이다. 생성하지 못한 두 CPU 선은 분모에서 제외했다. 기존의 라이저와 보조선을 포함한 47개 경로 이름은 모두 유지했다. [회귀 검사](../../prototypes/build-studio/tests/frontend/cable-storage.test.ts)에서 케이스 교차와 단자 위치, Z20의 다른 파워 두 구성에서는 전원선 간 메시 교차도 확인한다.

실제 재료의 강성, 타이 장력, 가닥끼리의 마찰, 커넥터 규격별 굽힘 한계와 지지 여부는 검증하지 않는다. 길이를 맞춘 U자가 과하게 도드라질 수 있다. 실물 조립 가능 여부나 주문 길이의 근거로 사용하지 않는다.

## T1 수납과 타이 세부 비교

Blender의 `examples/t1.json`은 B850-I, RTX 5080, SF1000과 상단 라디에이터를 사용한다. RAM, 펌프와 수랭 호스는 빠져 있다. 닫힌 조립에서 선 7개를 배치한 뒤 파워와 24핀만 분리해 같은 카메라로 촬영했다. 화면에서 비어 보이는 커넥터는 숨긴 메인보드 쪽이다.

기존 119mm 경로에서 평행한 U자 중간 시안을 거쳐 두 구간을 묶은 300mm 경로로 조정했다.

1. [수납 경로](../../prototypes/build-studio/src/engine/assembly/cableStorage.ts)는 기존 단자와 양 끝의 진입 방향을 유지한다. 최소 45mm가 남을 때 파워의 짧은 축, 단자 방향, 케이스 중심으로 수납 면을 추정한다. 파워 표면과의 거리, 접을 위치, 두 줄 간격을 바꾸며 U자 길이를 역산한다.
2. 24가닥을 6열 4단으로 모으고, 직선 구간이 30mm보다 길면 중간에서 양쪽을 각각 최대 4mm 끌어당긴다. 그만큼 길어진 경로를 보정한다. 양 끝에서 변형이 부드럽게 사라져 접힌 끝은 둥글게 남는다. 자체 교차, 곡률, 주변 공간, 목표 길이를 확인한다. 맞는 후보가 없으면 기존 경로를 유지한다.
3. [타이](../../prototypes/build-studio/src/engine/assembly/cableTie.ts)는 폭 3.6mm, 두께 0.65mm의 닫힌 띠와 잠금부로 만들었다. 두 구간을 묶을 수 있으면 함께 감고, 그렇지 않으면 기존 케이블 빗 위치에서 한 묶음을 감아 본다. 공간이 부족하면 빗을 유지한다. 타이 중심에서 양쪽 13mm에 걸쳐 각 가닥의 위치와 표면을 함께 변형하고 표면 법선도 보정한다. 중심에서 폭과 높이를 6.5% 줄인 값은 연출용 가정이다.
4. [WebGL용 기하 생성](../../prototypes/build-studio/src/engine/assembly/powerCables.ts)과 [Blender 변환기](../../prototypes/build-studio/scripts/photoreal/route-cables.mjs)는 같은 함수를 사용한다. 모델이나 장착 부품이 다르면 결과도 달라진다. `folded`와 `tied`는 각각 수납한 선과 타이를 적용한 선을 나타낸다.

## 재현하기

웹은 `prototypes/build-studio`에서 `npm run dev`를 실행한 뒤 [실험을 켠 T1 내부](http://127.0.0.1:5178/?case=formd-t1&open=1&angle=interior&preset=white-studio&tier=high&cableDensity=full&cableStyle=titanium-grey&cableStudy=1&part=msi-rtx-5080-inspire-3x-oc)를 연다. 실험 스위치를 끄면 같은 구성에서 비교할 수 있다.

사진은 `prototypes/build-studio/scripts/photoreal`에서 다음 명령으로 Z20 원본 모델을 사용한다. `--inspect-power`는 전체 배선 계산 후 파워와 전원선만 추출한다. 기존 경로는 환경 변수를 0으로 바꿔 새 파일명으로 출력한다.

```sh
out=../../../../outputs/cable-study/next
mkdir -p "$out"
node -e 'const a=require("./examples/z20-loki.json");a.base=["../../public/"+a.base];for(const m of a.mounts)m.glb="../../public/"+m.glb;console.log(JSON.stringify(a))' |
  VITE_CABLE_STUDY=1 node route-cables.mjs "$out/loki.glb" --inspect-power
python3 render_xplat.py "$out/loki.glb" --view rear-34 --pose flat --elevation 28 --fstop 0 --tint neutral --preset fast-photo --samples 28 --size 1200x800 --out "$out/loki.png"
```

Blender는 [모델 준비](README.md#모델-준비)를 마친 뒤 `prototypes/build-studio/scripts/photoreal`에서 실행한다. 첫 명령은 전체 조립, 두 번째는 파워와 24핀만 추출하는 절차다.

```sh
out=../../../../outputs/cable-study
mkdir -p "$out"
VITE_CABLE_STUDY=1 python3 render_xplat.py --assembly examples/t1.json --view flat-open-studio --tint reference --size 1200x720 --preset fast-photo --out "$out/t1-complete.png"

node -e 'const a=require("./examples/t1.json");a.base=["examples/"+a.base];for(const m of a.mounts)m.glb="examples/"+m.glb;a.cableStyle="titanium-grey";console.log(JSON.stringify(a))' |
  VITE_CABLE_STUDY=1 node route-cables.mjs "$out/secured.glb" --inspect-atx
python3 render_xplat.py "$out/secured.glb" --view hero-34 --pose flat --camera examples/psu-view.json --fstop 0 --tint neutral --preset fast-photo --samples 32 --size 1200x720 --out "$out/secured.png"
```

GPU 타이 확대는 `examples/t1.json`과 같은 폴더에 사본을 만들고 `"cableStyle": "titanium-grey"`를 넣는다. 전체 조립에서 `--view hero-34 --camera examples/tie-view.json --fstop 0 --tint neutral --samples 32`를 적용한다.
