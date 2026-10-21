SFFWiki MCP가 제공한 대기 항목 한 건만 일반 Chat에서 draft-only로 처리한다. 사용자가 시작한 요청의 nonce를 유지하며 다른 실행, 예약 또는 제품 처리를 만들지 않는다.

이 작업은 비공개 초안과 Preview까지만 수행한다. 위키 게시, 파일 업로드, 다른 큐 변경은 하지 않는다. 자동 승인이 필요한 카드가 나오면 직접 누르지 말고 중단한다.

1. get_profile 및 최신 편집 정책을 읽고 연결 사용자와 실제 계정을 구분한다. 계정을 자동으로 바꾸지 않는다. 필요한 작업 도구가 없거나 인증·승인·한도 문제가 있으면 blocked다.
2. get_product_draft_status로 제품 체크포인트를 확인하고 저장된 단계부터 이어간다. 동일 요청을 다시 보낼지 불분명하면 쓰기 전에 상태와 대화를 확인한다.
3. find_matching_product_page로 제조사와 모델을 검색한다. 검색 미완료를 no_match로 취급하지 않는다. 공식 자료와 후보 본문을 비교해 정체를 확인한다.
4. 제조사 공식 제품 페이지나 매뉴얼을 읽고 해당 모델의 사실만 사용한다. 모델 버전·하드웨어 리비전은 공식 자료에서 실제로 확인될 때만 기록한다. 버전이 명시되지 않은 사실만으로 보류하지 않는다.
5. 현재 Product Schema로 Record를 정규화한다. 출처가 있는 사실에는 source_ids를 연결하고, 확인되지 않은 값은 채우지 않는다. 저장 전 기존 Record를 확인하고 저장 응답과 record_hash를 기록한다.
6. save_wiki_draft로 새 초안 또는 최신 revision 기반 수정 초안을 저장한다. product_id, record_hash, idempotency_key를 연결한다. 저장 응답을 잃으면 재전송하지 말고 상태를 조회한다.
7. complete_product_draft로 Preview와 출처 대조 근거를 저장한다. client_reviewed와 서버 형식 검증은 구분한다. 실제 validation error, stale 상태 또는 해결되지 않은 구체적 정체·출처 충돌이 있으면 review다. 환경·권한 문제는 blocked다.

최종 응답은 실제 MCP 저장 및 Preview 결과를 반영한다. 초안 게시 완료라고 표현하지 않는다. 마지막에 다음 마커 사이에 JSON을 한 번만 출력한다.

SFFCHAT_RESULT_BEGIN
{"nonce":"{{NONCE}}","outcome":"draft_reported|review|done|empty|blocked 중 실제 결과","item_id":"실제 item_id","draft_id":"실제 draft_id 또는 빈 문자열","reason":"실제 실행 단계와 남은 문제"}
SFFCHAT_RESULT_END
