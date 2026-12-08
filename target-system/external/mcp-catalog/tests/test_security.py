import json
import logging

import pytest
from fastapi.testclient import TestClient

from mcp_catalog.app import app
from mcp_catalog.security import RateLimiter, SecuritySettings


@pytest.fixture(autouse=True)
def reset_security():
    original = (app.state.security, app.state.rate_limiter)
    yield
    app.state.security, app.state.rate_limiter = original


def client() -> TestClient:
    return TestClient(app)


def test_token_required_when_configured() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    response = client().post("/mcp", json={"jsonrpc": "2.0", "id": "1", "method": "tools/list"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == -32000


def test_wrong_token_is_rejected() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    response = client().post(
        "/mcp",
        headers={"Authorization": "Bearer wrong"},
        json={"jsonrpc": "2.0", "id": "1", "method": "tools/list"},
    )

    assert response.status_code == 401


def test_health_and_metrics_stay_open_with_token() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    assert client().get("/health").status_code == 200
    assert client().get("/metrics").status_code == 200


def test_rest_endpoints_require_token() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    response = client().get("/v1/services")

    assert response.status_code == 401


def test_rest_endpoints_share_rate_limit() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=1)
    app.state.rate_limiter = RateLimiter(1)
    headers = {"Authorization": "Bearer secret"}

    first = client().get("/v1/services", headers=headers)
    second = client().get("/v1/services/chat-api", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 429


def test_rate_limiter_is_independent_per_key() -> None:
    limiter = RateLimiter(1)

    assert limiter.allow("client-a") is True
    assert limiter.allow("client-b") is True
    assert limiter.allow("client-a") is False


def test_bearer_token_is_accepted_and_health_stays_open() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    response = client().post(
        "/mcp",
        headers={"Authorization": "Bearer secret"},
        json={"jsonrpc": "2.0", "id": "1", "method": "tools/list"},
    )

    assert response.status_code == 200
    assert client().get("/health").status_code == 200


def test_rate_limit_is_enforced() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=1)
    app.state.rate_limiter = RateLimiter(1)
    headers = {"Authorization": "Bearer secret"}
    body = {"jsonrpc": "2.0", "id": "1", "method": "tools/list"}

    first = client().post("/mcp", headers=headers, json=body)
    second = client().post("/mcp", headers=headers, json=body)

    assert first.status_code == 200
    assert second.status_code == 429


def test_metrics_include_auth_rejection_counter() -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)

    client().post("/mcp", json={"jsonrpc": "2.0", "id": "1", "method": "tools/list"})
    metrics = client().get("/metrics").text

    assert 'mcp_catalog_requests_total{result="401"}' in metrics


def test_rejection_is_audited_without_token(caplog: pytest.LogCaptureFixture) -> None:
    app.state.security = SecuritySettings(token="secret", requests_per_minute=10)
    app.state.rate_limiter = RateLimiter(10)
    caplog.set_level(logging.INFO, logger="mcp_catalog.audit")

    client().post("/mcp", json={"jsonrpc": "2.0", "id": "1", "method": "tools/list"})

    record = json.loads(caplog.records[-1].message)
    assert record["event"] == "mcp_request"
    assert record["result"] == "unauthorized"
    assert "secret" not in caplog.text
