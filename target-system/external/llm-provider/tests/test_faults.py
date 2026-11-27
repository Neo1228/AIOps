from __future__ import annotations

import pytest
from conftest import ManualClock, RecordingUpstream, chat
from fastapi.testclient import TestClient

from llm_provider.faults import FaultState


def test_no_fault_by_default(client: TestClient) -> None:
    assert client.get("/admin/faults").json() == {
        "active": False,
        "latency_ms": 0,
        "error_rate": 0.0,
        "drop_response_rate": 0.0,
        "remaining_seconds": 0.0,
    }


def test_latency_fault_delays_before_upstream_call(
    client: TestClient, slept: list[float], upstream: RecordingUpstream
) -> None:
    client.put("/admin/faults", json={"latency_ms": 3000, "ttl_seconds": 30})
    assert chat(client).status_code == 200
    assert slept == [3.0]
    assert len(upstream.requests) == 1


def test_error_fault_returns_503_without_upstream_call(
    client: TestClient, upstream: RecordingUpstream
) -> None:
    client.put("/admin/faults", json={"error_rate": 1.0, "ttl_seconds": 30})
    response = chat(client)
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["type"] == "server_error"
    assert error["code"] == "service_unavailable"
    assert upstream.requests == []


def test_drop_response_calls_upstream_then_withholds_response(
    client: TestClient, slept: list[float], upstream: RecordingUpstream
) -> None:
    client.put("/admin/faults", json={"drop_response_rate": 1.0, "ttl_seconds": 30})
    response = chat(client)
    assert len(upstream.requests) == 1  # 업스트림 호출(토큰 소비)은 실제 수행
    assert sum(slept) == 5  # drop_hold_seconds 동안 무응답
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "response_dropped"


def test_fault_reports_remaining_ttl(client: TestClient, clock: ManualClock) -> None:
    client.put(
        "/admin/faults",
        json={"latency_ms": 100, "error_rate": 0.5, "drop_response_rate": 0.25, "ttl_seconds": 30},
    )
    clock.now += 10
    assert client.get("/admin/faults").json() == {
        "active": True,
        "latency_ms": 100,
        "error_rate": 0.5,
        "drop_response_rate": 0.25,
        "remaining_seconds": 20.0,
    }


def test_fault_expires_after_ttl(client: TestClient, clock: ManualClock, slept: list[float]) -> None:
    client.put("/admin/faults", json={"latency_ms": 3000, "ttl_seconds": 30})
    clock.now += 30
    assert client.get("/admin/faults").json()["active"] is False
    assert chat(client).status_code == 200
    assert slept == []


def test_delete_clears_fault_immediately(client: TestClient, slept: list[float]) -> None:
    client.put("/admin/faults", json={"latency_ms": 3000, "error_rate": 1.0, "ttl_seconds": 30})
    assert client.delete("/admin/faults").status_code == 204
    assert chat(client).status_code == 200
    assert slept == []


def test_fault_does_not_affect_admin_or_health(client: TestClient, slept: list[float]) -> None:
    client.put("/admin/faults", json={"latency_ms": 3000, "error_rate": 1.0, "ttl_seconds": 30})
    assert client.get("/health").status_code == 200
    assert client.get("/admin/faults").status_code == 200
    assert slept == []


@pytest.mark.parametrize(
    "body",
    [
        {"latency_ms": 1000},  # TTL 누락
        {"latency_ms": 1000, "ttl_seconds": 0},
        {"latency_ms": 1000, "ttl_seconds": 99_999},
        {"latency_ms": 999_999, "ttl_seconds": 10},
        {"error_rate": 1.5, "ttl_seconds": 10},
        {"drop_response_rate": -0.1, "ttl_seconds": 10},
    ],
)
def test_fault_request_must_be_bounded(client: TestClient, body: dict) -> None:
    assert client.put("/admin/faults", json=body).status_code == 422
    assert client.get("/admin/faults").json()["active"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"latency_ms": 0, "error_rate": 0.0, "ttl_seconds": 0},
        {"latency_ms": -1, "error_rate": 0.0, "ttl_seconds": 10},
        {"latency_ms": 0, "error_rate": 0.0, "ttl_seconds": 10, "drop_response_rate": 2.0},
    ],
)
def test_fault_state_rejects_out_of_range_directly(kwargs: dict) -> None:
    state = FaultState(clock=ManualClock())
    with pytest.raises(ValueError):
        state.set(**kwargs)
    assert state.current() is None
