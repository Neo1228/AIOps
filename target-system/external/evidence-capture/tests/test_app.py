from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from evidence_capture import app as module


def test_panel_url_includes_range_and_interval() -> None:
    url = module.panel_url(100, 200, "5m", "aiops-target-system", 4)
    assert "from=100" in url
    assert "to=200" in url
    assert "interval=5m" in url
    assert "panelId=4" in url
    assert "kiosk" in url


def test_trace_url_contains_tempo_datasource() -> None:
    url = module.trace_url("cd782b1e7ebbd15a03fe3adfd306bb42", 100, 200)
    assert "uid%22%3A%20%22tempo" in url or "tempo" in url
    assert "cd782b1e7ebbd15a03fe3adfd306bb42" in url


def test_capture_request_requires_offset() -> None:
    with pytest.raises(ValidationError):
        module.CaptureRequest(
            trace_id="cd782b1e7ebbd15a03fe3adfd306bb42",
            **{"from": "2026-12-08T22:00:00", "to": "2026-12-08T22:30:00"},
        )


def test_capture_request_accepts_seoul_offset() -> None:
    request = module.CaptureRequest(
        trace_id="cd782b1e7ebbd15a03fe3adfd306bb42",
        **{"from": "2026-12-08T22:00:00+09:00", "to": "2026-12-08T22:30:00+09:00"},
    )
    assert module.parse_instant(request.from_time).astimezone(UTC).hour == 13


def test_parse_instant_z() -> None:
    assert module.parse_instant("2026-12-08T13:00:00Z") == datetime(2026, 12, 8, 13, tzinfo=UTC)
