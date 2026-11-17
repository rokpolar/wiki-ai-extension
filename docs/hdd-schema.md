# HDD product data

HDD is a separate `hdd` category and uses the `HDD` infobox. Do not substitute SSD DRAM, NAND or TBW fields. For an installation without the template, an authorized operator must apply `infra/sffwiki/pages/Template_HDD.wikitext` from the private sffwiki repo and check its TemplateData first. The template-list service does not block HDD. Extraction values, structured facts and infobox mappings use the central schema.

The Korean infobox names below are interface identifiers.

| Field | Unit or value | Infobox parameter |
|---|---|---|
| capacity | GB | 용량 |
| form_factor | text | 폼팩터 |
| interface | text | 인터페이스 |
| rotation_speed | RPM | 회전 속도 |
| cache | MB | 캐시 |
| recording_method | CMR/SMR/HAMR/MAMR | 기록 방식 |
| read_speed | MB/s | 전송 속도 |
| workload | TB/year | 연간 작업 부하 |
| warranty | years and region | 보증기간 |
| release_date | date | 출시일 |
| price | currency, region and date | 출시가격 |

Do not mix SKUs with different capacities or model numbers. Store the model number in `model_number`; preserve differences within a family in `variant` or `revisions`, with sources. Optional facts can remain unverified. Keep conflicting sources and alternative values in `source_conflicts`, and exclude `severity=optional` conflicts from asserted specifications. Do not use `optional` to bypass capacity, form-factor or interface conflicts that distinguish models.
