# 케이스·공랭 쿨러 높이 판정 20문항

2026-12-03 KST. 현재 서버 구현으로 신규 20문항을 각각 한 번씩 실행했다. 20개 답변이 고정 기준을 충족했다. 19개는 구조화 치수 검사 경로였고, 1개는 근거 기반 서술형이었다. 양쪽 제품을 비교하는 문항을 포함해 높이 판정 25개를 확인했다.

[질문](questions.json) · [사전 기준](gold.json) · [전체 원응답](responses.json) · [수동 채점](grades.json) · [구조화 검사](structural.json) · [검색 집계](metrics.json) · [동결 기록](seal.json) · [실행 기록](run.json)

## 어떻게 만들고 판정했나

- 케이스 8개와 공랭 쿨러 7개를 사용했다. 기록된 이전 평가 JSON 100개에서 확인한 414개 판본과 이번 제품군 11개의 교집합은 0개였다. 색인에는 평가에 쓰인 공개 문서가 포함된다. 공개 제품을 모델이 이전에 학습했는지는 이 확인으로 알 수 없다. [기록된 제품군 겹침 조사](history.json)
- 케이스의 표시 인포박스에 있는 허용 높이와 쿨러 인포박스의 실제 높이를 읽었다. 사용자 실측 문항은 입력한 수치와 단위를 그대로 기준으로 삼았다. 독립된 `Decimal` 연산으로 차이와 등호 판정을 계산했다. 생성기는 서비스의 호환 계산 함수를 호출하지 않는다. [문항 생성 코드](make_cases.py)
- 질문과 정답 기준을 첫 요청 전에 저장했다. API에는 질문만 전송했다. 실패한 문항을 교체하거나 다시 실행하지 않았다. 실행 전후 서비스 패키지, 색인, 질문과 기준 파일의 해시가 일치했다.
- 구조화 답변은 추적의 케이스 ID, 높이 축, 실제값 출처, 한도, 차이, 판정까지 자동 대조했다. 최종 문장과 인용은 20개 모두 작성자가 원응답과 대조했다. 서술형 1개는 문장과 인용을 기준으로 채점했다. [구조화 감사 코드](audit.py)

## 20문항 결과

|번호|질문|관찰|
|---:|---|---|
|1|InWin Chopin MAX에 Be quiet! Pure Rock LP를 넣을 거야. 쿨러 높이와 케이스 허용치, 여유를 비교해서 높이만 판정해 줘.|45/54 mm, 9 mm 여유.|
|2|ID-COOLING IS-50X V3 그대로 InWin Chopin MAX 측판을 닫을 수 있어? 높이 기준으로 각각 몇 mm이고 차이는 얼마야?|56/54 mm, 2 mm 초과.|
|3|InWin Chopin MAX 기본형에서 실측 쿨러 높이가 5.4 cm야. 높이 한계와 딱 맞는지, 여유가 있는지 알려 줘.|5.4 cm를 54 mm로 환산해 여유 0 mm.|
|4|46 mm 높이의 공랭 쿨러 하나를 InWin Chopin Pro와 InWin Chopin MAX에 각각 써 보려고 해. 두 케이스의 허용 높이와 남거나 넘치는 양을 따로 적어 줘.|Pro 3 mm 초과, MAX 8 mm 여유.|
|5|Fractal Design Mood 기본 공랭 구성에서 ID-COOLING IS-50X V3를 그대로 쓰면 높이가 남아? 양쪽 사양과 차이를 알려 줘.|56/114 mm, 58 mm 여유.|
|6|Fractal Design Mood 기본 공랭에 Be quiet! Dark Rock TF 2를 넣는다고 가정해. 위키 수치 기준으로 쿨러 높이가 몇 mm 남거나 초과해?|134/114 mm, 20 mm 초과.|
|7|공랭 쿨러 끝까지 재니 높이가 11.4 cm였어. Fractal Design Mood 기본 공랭의 상한을 mm로 알려 주고 높이만 판정해 줘.|11.4 cm를 114 mm로 환산해 여유 0 mm.|
|8|Fractal Design Mood 공랭 구성에 115 mm 높이 쿨러를 달려 해. 여유 높이와 비교해서 몇 mm 차이인지 알려 줘.|115/114 mm, 1 mm 초과.|
|9|ARCTIC Freezer 34 eSports DUO가 Cooler Master Q300L V2 기본 공랭 구성에 높이 기준으로 들어가? 두 높이와 남는 공간을 같이 알려 줘.|157/159 mm, 2 mm 여유.|
|10|Cooler Master Q300L V2 기본 공랭에 DeepCool AK620 기본형을 쓰면 높이가 몇 mm 남아 또는 넘어? 장착 한도도 같이 알려 줘.|AK620 기본형 160/159 mm, 1 mm 초과.|
|11|쿨러를 재 보니 높이가 15.9 cm야. Cooler Master Q300L V2 기본 공랭에서 허용 높이와 비교해 몇 mm 차이고 높이상 맞는지 알려 줘.|15.9 cm를 159 mm로 환산해 여유 0 mm.|
|12|Cooler Master Q300L V2에 넣을 쿨러 높이는 158이고 단위는 mm야. 기본 공랭 높이 한도와 여유를 몇 mm인지 적어 줘.|별도로 지정한 mm를 적용해 158/159 mm, 1 mm 여유.|
|13|InWin A1 Prime에 DeepCool AK620 기본형을 넣을 거야. 두 높이 사양을 근거로 딱 맞는지 몇 mm 차이인지 알려 줘.|같은 AK620 기본형 160/160 mm, 여유 0 mm.|
|14|DeepCool AK620 DIGITAL을 InWin A1 Prime에 넣는다면 기본형과 혼동하지 말고, DIGITAL의 높이와 케이스 허용치 때문에 들어가는지 계산해 줘. 차이도 알려 줘.|AK620 DIGITAL의 162 mm를 구분해 2 mm 초과.|
|15|InWin A1 Prime 기본 구성에서 높이가 16.1 cm인 쿨러만 비교해 줘. 최대 높이는 몇 mm이고 내 쿨러는 얼마만큼 남거나 넘쳐?|16.1 cm를 161 mm로 환산해 1 mm 초과.|
|16|InWin A1 Plus 기본형에 설치할 쿨러의 높이 값은 159야. 단위는 밀리미터고, 케이스 상한과 높이 여유를 알려 줘.|서술형에서 159/160 mm와 1 mm 여유를 답했다.|
|17|Fractal Design Epoch와 Fractal Design Epoch XL에 170 mm 높이 쿨러를 각각 달려고 해. 두 케이스의 기본 한도와 높이 여유를 따로 알려 줘.|Epoch 여유 0 mm, Epoch XL 여유 6 mm.|
|18|공랭 쿨러 높이는 17.1 cm야. Fractal Design Epoch XL, Fractal Design Epoch 순서로 높이만 보면 각각 몇 mm 남거나 초과하는지 허용치와 함께 알려 줘.|Epoch XL 여유 5 mm, Epoch 1 mm 초과.|
|19|17.61 cm 높이 쿨러를 Fractal Design Epoch나 Fractal Design Epoch XL 중 하나에 넣어야 해. 반올림으로 들어간다고 결론 내리지 말고 두 기본 사양에서 차이를 mm로 알려 줘.|176.1 mm 기준 Epoch 6.1 mm 초과, Epoch XL 0.1 mm 초과.|
|20|Be quiet! Dark Rock Pro 5를 Fractal Design Epoch와 Fractal Design Epoch XL 중 어디에 달면 높이 여유가 얼마나 달라져? 두 케이스의 허용치와 여유를 각각 적어 줘.|Dark Rock Pro 5의 168 mm 기준 Epoch 여유 2 mm, Epoch XL 여유 8 mm.|

## 검색과 호출

|검색 단계|필요한 원문 그룹을 모두 확보한 문항|
|---|---:|
|같은 색인의 BM25 상위 5개|9/20|
|서비스 첫 검색 상위 5개|12/20|
|서비스 첫 검색 전체|20/20|
|최종 답변 본문 인용|20/20|

서비스의 전체 첫 검색은 다섯 개보다 많은 근거를 담을 수 있다. 34개 기준 근거 그룹을 모두 확보했고 추가 검색은 발생하지 않았다. 최종 답변의 인용 행과 고정 색인의 ID·판본·본문이 일치했다.

모델은 `gpt-6-luna`였다. 생성 20회와 검토 20회에서 보고된 85,537토큰이 응답 추적과 실행용 원장에 일치했다. 19개 구조화 응답에서는 모델이 사용할 치수 항목을 선택하고 코드가 판정했다. 같은 AK620은 Q300L V2에서 1 mm 초과였고 A1 Prime에서는 여유 0 mm였다. Epoch XL의 0.1 mm 초과도 그대로 표시했다. [사용량 원장](usage.json)

이번 표본은 높이 한계가 명시된 경우만 다룬다. 높이 계산 성공은 소켓, 메모리나 패널 간섭, 전체 조립과 사용 가능성을 판정한 결과까지 보여주지 않는다. 질문과 판정을 같은 작성자가 확인했다. 반복 실행 변동, 여러 축이 동시에 필요한 조합과 실사용 정확도는 별도 평가가 필요하다.

## 재현

고정 색인에서 질문과 기준을 다시 만들 수 있다. 이미 보관한 자료를 다시 실행할 때는 새 출력 경로를 사용한다.

```sh
case_output=$(mktemp -d /tmp/sff-rag-fit.XXXXXX)
.venv/bin/python docs/rag/fit-eval/make_cases.py outputs/rag/index.sqlite "$case_output"
PYTHONPATH=backend:. .venv/bin/python docs/rag/sealed-eval/evaluate.py \
  --dataset docs/rag/fit-eval --output outputs/rag/fit-eval-replay
.venv/bin/python docs/rag/fit-eval/audit.py \
  docs/rag/fit-eval/gold.json outputs/rag/fit-eval-replay/responses.json
```
