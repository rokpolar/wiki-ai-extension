# Build Studio 정적 실사 렌더링

Blender Cycles에서 조립 구성을 PNG로 출력한다. [기존 Apple M2 측정 기록](cross-platform-verification.md)과 [자동 배선 설정](wiring.md)을 참고한다. 원본 GLB와 자동 배선 설정에 따라 출력과 소요 시간이 달라질 수 있다.

## 모델 준비

저장소 루트에서 실행한다. Blender 5.3 계열과 Python 3, Node.js 및 npm을 사용한다. Windows에서는 Python 명령을 `py -3`으로 바꿀 수 있다.

```sh
cd prototypes/build-studio
npm ci
cd scripts/photoreal
npm ci
npm run models
python3 render_xplat.py --print-profile
```

다섯 조립 예시가 사용하는 GLB를 `public/models`에서 읽어 `examples/models`에 최적화한 복사본을 만든다. 원본 모델이나 조립 목록을 바꾸면 `npm run models`를 다시 실행한다. 복사본과 렌더 출력은 버전 관리에서 제외한다.

## 대표 사진 출력

위와 같은 디렉터리에서 실행한다. PNG는 저장소 루트의 `outputs/photoreal-stills`에 생성된다. 같은 이름으로 다시 실행하면 기존 결과를 덮어쓴다.

### Terra Jade

```sh
python3 render_xplat.py --device auto --assembly examples/terra.json --view hero-34 --azimuth -40 --elevation 17 --lens 58 --fstop 7.1 --fill 0.80 --tint neutral --exposure 0.25 --led 0 --size 1920x1080 --preset fast-photo --out ../../../../outputs/photoreal-stills/terra-jade.png
```

### T1 Lavender

```sh
python3 render_xplat.py --device auto --assembly examples/t1.json --view flat-open-studio --tint reference --size 1700x956 --preset fast-photo --out ../../../../outputs/photoreal-stills/t1-lavender.png
```

## 품질과 재사용

| 용도 | 옵션 | 최대 샘플 |
| --- | --- | ---: |
| 구도와 조립 확인 | `--preset preview` | 32 |
| 일반 제품 사진 | `--preset fast-photo` | 64 |
| 반사와 그림자 세부 확인 | `--preset studio-photo` | 112 |
| 최종 고품질 출력 | `--preset ultra` | 224 |

- 구도와 부품 색상은 [Terra](../../prototypes/build-studio/scripts/photoreal/examples/terra.json)와 [T1](../../prototypes/build-studio/scripts/photoreal/examples/t1.json)의 조립 목록 및 위 명령의 카메라 옵션에서 조절한다. GLB 경로는 JSON 파일 기준이다.
- 같은 케이스를 반복 출력할 때 `--cache-dir ../../../../outputs/photoreal-stills/cache`를 추가하면 타공 계산을 재사용한다.
- 노출이나 색감을 나중에 조절하려면 첫 출력에 `--save-exr`를 추가한다. 이후 `python3 render_xplat.py --regrade ../../../../outputs/photoreal-stills/terra-jade.exr --tint neutral --exposure 0.15 --out ../../../../outputs/photoreal-stills/terra-alt.png`로 다시 현상할 수 있다.
- [도구 구성과 테스트](../../prototypes/build-studio/scripts/photoreal/README.md) · [장치별 설정](cross-platform-matrix.md) · [M2 성능 비교](m2-optimization-benchmarks.md)
