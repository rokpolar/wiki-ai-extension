"""Monitor consecutive DC parser failures; log, notify a webhook and open the circuit at the
threshold.
"""

from __future__ import annotations

import redis
import requests

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.admin_logs import append_admin_log


class ParseFailureMonitor:
    def __init__(self, redis_client: redis.Redis | None = None):
        self.redis = redis_client or get_redis()

    def _notify(self, message: str, *, recovery: bool = False) -> None:
        append_admin_log(
            message,
            level="info" if recovery else "error",
            step="parser_recovery" if recovery else "parser_failure",
            source="auto_approval",
        )
        webhook = settings.AUTO_APPROVAL_ALERT_WEBHOOK_URL.strip()
        if not webhook:
            return
        try:
            requests.post(
                webhook, json={"content": message, "text": message}, timeout=10
            ).raise_for_status()
        except requests.RequestException as exc:
            append_admin_log(
                f"자동가입 관리자 webhook 전송 실패: {exc}",
                level="error",
                step="alert_webhook",
                source="auto_approval",
            )

    def record_failure(self, parser_name: str, detail: str) -> int:
        key = keys.registration_parse_failures(parser_name)
        count = self.redis.incr(key)
        self.redis.expire(key, settings.AUTO_APPROVAL_ALERT_COOLDOWN_SEC * 2)
        threshold = settings.AUTO_APPROVAL_PARSE_FAILURE_ALERT_THRESHOLD
        if count >= threshold and self.redis.set(
            keys.registration_parse_incident(parser_name),
            "1",
            nx=True,
            ex=settings.AUTO_APPROVAL_ALERT_COOLDOWN_SEC,
        ):
            self._notify(
                f"자동가입 {parser_name} 파서가 {count}회 연속 실패했습니다. "
                f"HTML 구조 변경 또는 DC 차단 여부를 확인하세요. 오류: {detail[:500]}"
            )
        return count

    def record_success(self, parser_name: str) -> None:
        counter_key = keys.registration_parse_failures(parser_name)
        incident_key = keys.registration_parse_incident(parser_name)
        previous = int(self.redis.get(counter_key) or 0)
        incident = bool(self.redis.exists(incident_key))
        self.redis.delete(counter_key, incident_key)
        if incident and previous >= settings.AUTO_APPROVAL_PARSE_FAILURE_ALERT_THRESHOLD:
            self._notify(
                f"자동가입 {parser_name} 파서가 정상 상태로 복구되었습니다.", recovery=True
            )

    def circuit_open(self, parser_name: str) -> bool:
        return bool(self.redis.exists(keys.registration_parse_incident(parser_name)))
