import asyncio

import httpx

from mcp_catalog.health import StatusProbe


def run(probe: StatusProbe, service: str) -> dict:
    return asyncio.run(probe.status(service))


def test_reads_actuator_status_and_caches() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"status": "UP"})

    probe = StatusProbe(
        targets={"chat-api": "http://chat-api:8080"},
        cache_seconds=60,
        transport=httpx.MockTransport(handler),
    )

    first = run(probe, "chat-api")
    second = run(probe, "chat-api")

    assert first["status"] == "UP"
    assert first["source"] == "live"
    assert second == first
    assert calls == 1


def test_history_records_samples_and_uptime() -> None:
    statuses = iter([200, 503])

    def handler(request: httpx.Request) -> httpx.Response:
        status = next(statuses)
        return httpx.Response(status, json={"status": "UP" if status == 200 else "DOWN"})

    probe = StatusProbe(
        targets={"chat-api": "http://chat-api:8080"},
        cache_seconds=0,
        history_size=10,
        transport=httpx.MockTransport(handler),
    )

    run(probe, "chat-api")
    run(probe, "chat-api")
    history = asyncio.run(probe.history("chat-api", 10))

    assert history["samples_total"] == 2
    assert [sample["status"] for sample in history["samples"]] == ["UP", "DOWN"]
    assert history["uptime"] == 0.5
    assert history["last_status"] == "DOWN"


def test_cache_expires_after_ttl() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"status": "UP"})

    probe = StatusProbe(
        targets={"chat-api": "http://chat-api:8080"},
        cache_seconds=0,
        transport=httpx.MockTransport(handler),
    )

    run(probe, "chat-api")
    run(probe, "chat-api")

    assert calls == 2


def test_maps_server_error_to_down() -> None:
    probe = StatusProbe(
        targets={"chat-api": "http://chat-api:8080"},
        transport=httpx.MockTransport(lambda request: httpx.Response(503, json={"status": "DOWN"})),
    )

    assert run(probe, "chat-api")["status"] == "DOWN"


def test_connection_failure_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    probe = StatusProbe(
        targets={"chat-api": "http://chat-api:8080"},
        transport=httpx.MockTransport(handler),
    )

    assert run(probe, "chat-api")["status"] == "UNREACHABLE"


def test_unknown_service_history_is_empty_without_network() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("unknown service history must not call network")

    probe = StatusProbe(targets={"chat-api": "http://chat-api:8080"}, transport=httpx.MockTransport(handler))
    history = asyncio.run(probe.history("missing", 10))

    assert history["samples"] == []
    assert history["samples_total"] == 0
    assert history["uptime"] == 0.0
    assert history["last_status"] == "UNKNOWN"


def test_unknown_service_is_catalog_unknown_without_network() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("unknown service must not call network")

    probe = StatusProbe(targets={"chat-api": "http://chat-api:8080"}, transport=httpx.MockTransport(handler))

    assert run(probe, "missing")["status"] == "UNKNOWN"
