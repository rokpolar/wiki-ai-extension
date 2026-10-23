# HDD 제품 데이터

HDD는 독립 `hdd` 범주이며 `HDD` 인포박스를 사용한다. SSD의 DRAM·NAND·TBW 사양으로 대체하지 않는다. 위키에 틀이 없는 설치에서는 `sffwiki/pages/Template_HDD.wikitext`를 먼저 적용하고 TemplateData를 확인한다. AI 틀 목록 서비스는 HDD를 차단하지 않으며 중앙 스키마로 추출 값·구조화 사실·인포박스 매핑을 공유한다.

| 필드 | 단위 | 인포박스 |
|---|---|---|
| capacity | GB | 용량 |
| form_factor | 텍스트 | 폼팩터 |
| interface | 텍스트 | 인터페이스 |
| rotation_speed | RPM | 회전 속도 |
| cache | MB | 캐시 |
| recording_method | CMR/SMR/HAMR/MAMR | 기록 방식 |
| read_speed | MB/s | 전송 속도 |
| workload | TB/year | 연간 작업 부하 |
| warranty | 년·지역 | 보증기간 |
| release_date | 날짜 | 출시일 |
| price | 통화·지역·시점 | 출시가격 |

용량과 모델번호가 다른 SKU를 혼합하지 않는다. 모델번호는 `model_number`, 제품군 내 차이는 `variant`/`revisions`에 출처와 함께 보관한다. 선택 사양은 미확인 상태로 남길 수 있다. 충돌값은 `source_conflicts`의 출처·대안값으로 보존하고 `severity=optional`은 확정 사양에서 제외한다. 모델을 구분하는 용량·폼팩터·인터페이스 충돌은 `optional`로 우회할 수 없다.
