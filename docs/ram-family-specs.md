# 메모리 제품군과 SKU 사양

메모리 제품군은 숫자 배열로 저장하고, 인포박스에는 `/`로 구분하여 표시한다.
기존 `fields.capacity`, `fields.speed`의 단일 수치 객체도 계속 받는다.

```json
{
  "fields": {
    "capacity_gb": {"items": [16, 32], "source_ids": ["s1"]},
    "speed_mts": {"items": [4800, 5600, 6000], "source_ids": ["s1"]}
  },
  "skus": [
    {"sku": "MODEL-16-6000", "capacity_gb": 16, "speed_mts": [4800, 6000], "timings": "CL30", "source_ids": ["s1"]},
    {"sku": "MODEL-32-5600", "capacity_gb": 32, "speed_mts": [4800, 5600], "timings": "CL36", "source_ids": ["s1"]}
  ]
}
```

위 값은 형식 설명을 위한 가상 예시다. 주요 사실은 기존처럼 출처를 요구하며,
SKU별 variant/color/option/hardware_revision과 출처의 적용 범위를 검증한다.
용량은 키트 전체 GB, 전송률은 MT/s다. MHz를 MT/s로 추정 변환하지 않는다.
서로 다른 속도에서 타이밍이 다르면 한 SKU의 `timings`에 독립된 목록을 넣지 않는다.
각 `speed_mts` 배열과 `timings`는 해당 SKU에서 함께 확인된 조합만 기록한다.

정규화 결과는 `용량=16 / 32 GB`, `동작 클럭=4800 / 5600 / 6000 MT/s`와 함께
`SKU 사양`에 평면 JSON 배열을 생성한다. 원래 Record의 출처 ID는 그대로 보존한다.
문서 저장·게시 시 SKU 메타데이터가 Record와 다르거나 빠지면 `memory_sku_mismatch`로
중단한다. 인포박스 요약만으로 임의의 용량×속도 조합을 생성하지 않는다.

필터의 활성 소스는 별도 비공개 저장소 [wiki-filter-extension](https://github.com/rokpolar/wiki-filter-extension)에서 관리한다.
공개 URL은 `/filter-extension/?g=DRAM`이며, 숫자 선택 필터는 각 배열의 실제 값에
일치하고 복수 사양 필터는 `skus.some(모든 조건 일치)`로 평가한다.
범위 필터가 저장된 기존 URL도 지원하되 배열의 실제 수치만 평가한다.
16 GB·6000과 32 GB·5600 두 SKU에서 32 GB·6000을 검색하면 일치하지 않는다.

SKU 정보가 없는 기존 문서는 단일값 사양의 조합 또는 하나의 다중값 조건으로 검색할 수
있다. 여러 조건을 골랐는데 해당 문서가 다중값이고 SKU 조합이 없으면 결과에서 제외한다.
기존 원문을 덮어쓰거나 목록의 순서로 조합을 추정하지 않는다. `32GB (16GB×2)`는
산술적으로 일치할 때 총 32 GB로 해석한다. 깨진 JSON이나 잘못된 단위는 조합 근거로 쓰지 않는다.

검사:

```sh
python -m pytest -q backend/tests/products/test_memory_specs.py

# 별도 필터 checkout에서 실행
cd ../wiki-filter-extension
python -m pytest -q backend/tests
cd frontend
npm ci
npm run check
npm test
npm run build
```

별도 필터 저장소는 빌드 산출물 `backend/static`을 추적한다. 운영 캐시는 v2 키를 사용해
기존 인덱스와 구분한다. DB 스키마 변경이나 기존 제품 데이터 일괄 변환은 필요 없다.
위키 틀·대문의 배포 원문은 `sffwiki/pages/`에 있으며, 적용 시 최신 revision과 비교하고
이전 원문을 백업한다. 개인 초안·승인·게시 원장은 그대로 보존한다.
