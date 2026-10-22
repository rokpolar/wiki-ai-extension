# overrides/ — 부품군별 표준화 설정 (직접 편집)

각 파일은 부품군(인포박스 틀) 하나에 대응한다. 파일명은 **틀 이름**과 같아야 한다
(예: `Case.json` → `{{Case}}`, `GPU.json` → `{{GPU}}`). 파일이 없는 부품군은
순수 자동 추론으로 동작한다.

이 파일들이 **표준화의 단일 소스**다. 위키 원본 값(자유 텍스트)을 바꾸지 않고도,
여기서 라벨/단위/위젯/카드 표시를 정해 화면을 정돈할 수 있다.

> 자동 생성: `python3 scripts/gen_override_scaffolds.py` (없는 파일만 생성).
> `--force`로 전부 재생성. 생성값은 **출발점**일 뿐이며 직접 고쳐서 표준화한다.

## 파일 구조

```jsonc
{
  "label": "케이스",                // 부품군 표시 이름(탭/제목)
  "fields": {                       // 필드별 표시/필터 방식
    "부피": { "widget": "range", "unit": "L" },
    "사이즈": { "widget": "dimensions", "unit": "mm", "label": "크기" },
    "메인보드 호환": { "widget": "tags", "multi": true },
    "내부 메모": { "widget": "hidden" }
  },
  "card_tags": ["메인보드 호환"],    // 카드에 배지로 띄울 태그 필드(여러 개 가능)
  "card_metric": "부피",            // 카드에 크게 표시할 핵심 수치 필드
  "spec_bars": [                    // 카드에 막대 그래프로 표시할 수치(0~2개 권장)
    { "field": "CPU 높이", "label": "CPU", "unit": "mm" },
    { "field": "GPU 크기", "label": "GPU", "unit": "mm" }
  ],
  "sort_default": "부피"            // 기본 정렬 필드(수치, 큰 값 우선). null이면 이름순
}
```

`fields`에 적지 않은 필드도 자동 추론으로 패싯이 될 수 있다. 즉 여기 적는 건
"자동 추론을 덮어쓰고 싶은 필드"만이면 된다.

## `fields[*].widget` 종류

| widget        | 화면                         | 용도 / 비고 |
|---------------|------------------------------|-------------|
| `tags`        | 토글 태그 버튼 그룹           | 분류형 값(소켓/폼팩터/제조사…). `"multi": true`면 `,` `/` `·` `;` `、`로 나눠 여러 태그로 |
| `range`       | min/max 숫자 입력 + 범위 힌트 | 수치 비교(TDP, 부피, 클럭…). 값에서 첫 숫자를 뽑아 비교 |
| `dimensions`  | min/max (range와 동일 UI)    | "300 x 130 x 60" 같은 치수. 현재는 첫 치수를 정렬/필터에 사용 |
| `hidden`      | 표시 안 함                    | 패싯·카드·검색에서 완전히 제외 |
| `search`      | 패싯 없음(검색만)             | 자유 텍스트. 사이드바엔 안 뜨지만 상단 검색으로 매칭 |

## `fields[*]` 키

- `widget` (필수): 위 표 참고.
- `unit` (선택): 표시 단위. 예 `"W"`, `"mm"`, `"L"`, `"GB"`, `"원"`, `"Hz"`.
- `label` (선택): 필드 표시 이름(미지정 시 TemplateData 라벨 또는 필드명).
- `multi` (tags 전용, 선택): `true`면 한 칸의 값을 구분자로 쪼개 여러 태그로 만든다.

## 적용 방법

1. 파일 저장(코드는 컨테이너에 볼륨 마운트되어 즉시 반영됨).
2. 캐시를 갱신해야 화면에 보인다:

   ```bash
   curl -X POST https://sffwiki.org/filter-extension/api/group/Case/refresh
   ```

   (또는 `POST /api/refresh`로 전체 갱신. 운영은 1분마다 cron이 자동 실행.)
3. `widget`/`multi`/`hidden` 등 **파싱 로직에 영향을 주는 변경**은
   `sudo docker compose restart filter_api` 후 refresh 하면 확실하다.

## 표준화 팁

- 같은 필드인데 사람마다 표기가 다르면(예: "ITX" vs "Mini-ITX") → 위키 원본을 통일하는 게 최선.
  당장은 `tags`로 두면 화면에서 불일치가 그대로 보여 **무엇을 고쳐야 할지** 드러난다.
- 단위가 값에 섞여 있어도(`"165 W"`) `range`가 첫 숫자를 뽑는다. `unit`은 화면 표기용.
- 카드가 번잡하면 `card_tags`/`spec_bars`는 1~2개로 최소화하는 걸 권장.
