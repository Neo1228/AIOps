"""이상 → Phase 5 알림 변환 (P7-01).

| 항목 | 규칙 |
| --- | --- |
| 멱등 키 | `Anomaly.alert_key` = 신호 + 서비스 + onset 시각 |
| Event | event_id = UUIDv5(멱등 키) (재감지 시 같은 행), observed_at = onset, error_code `ANOMALY_<계열>`, 메시지 `<계열> anomaly on <서비스>` |
| 그룹 키 | Phase 5 `group_key` = a2 지문(오류 코드 + 메시지 = 계열 + 서비스) + onset 고정 시간 창 |
"""

from datetime import datetime
from uuid import UUID, uuid5

from incident_intelligence.alert_processing.domain.alert import Alert
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event
from incident_intelligence.monitoring.domain.detection import Anomaly, SignalFamily

EVENT_NAMESPACE = UUID("6f0d7a52-6c1e-4d0b-9a59-0d7e5f3c2b11")
WATCH_LOGGER = "monitoring.watch"
ERROR_CODE_PREFIX = "ANOMALY_"


def anomaly_alert(anomaly: Anomaly, run_id: str, sent_at: datetime) -> Alert:
    family = anomaly.family
    event = Event(
        event_id=uuid5(EVENT_NAMESPACE, anomaly.alert_key),
        run_id=run_id,
        source=f"watch/{anomaly.alert_key}",
        observed_at=anomaly.onset,
        service=anomaly.service,
        message=f"{family.value.lower()} anomaly on {anomaly.service}",
        level="WARN",
        logger=WATCH_LOGGER,
        error_code=f"{ERROR_CODE_PREFIX}{family.value}",
        category=ErrorCategory.SYSTEM_FAILURE,
    )
    return Alert(anomaly.alert_key, event, first_sent_at=sent_at)


def family_of(event: Event) -> SignalFamily | None:
    code = event.error_code or ""
    if event.logger != WATCH_LOGGER or not code.startswith(ERROR_CODE_PREFIX):
        return None
    try:
        return SignalFamily(code.removeprefix(ERROR_CODE_PREFIX))
    except ValueError:
        return None
