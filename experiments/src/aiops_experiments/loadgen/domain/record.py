"""요청 1건의 결과 기록 (load.jsonl 한 줄)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

CLIENT_TIMEOUT = "CLIENT_TIMEOUT"
CLIENT_TRANSPORT_ERROR = "CLIENT_TRANSPORT_ERROR"


@dataclass(frozen=True)
class SendResult:
    """송신 결과. 전송 실패(timeout·연결 오류)는 status None + 클라이언트 오류 코드."""

    status: int | None
    error_code: str | None
    request_id: str


@dataclass(frozen=True)
class RequestRecord:
    ts: str  # 실제 발사 시각, UTC ISO 8601
    window: str  # 중립 구간 id (w1..wN)
    status: int | None
    latency_ms: float
    error_code: str | None
    request_id: str
    lag_ms: float  # 예약 발사 시각 대비 실제 발사 지연. 부하 생성기 자체 한계 측정값

    def to_json(self) -> dict[str, object]:
        return asdict(self)
