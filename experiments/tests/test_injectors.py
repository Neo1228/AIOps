from __future__ import annotations

import asyncio

import httpx
import pytest
from conftest import FaultAdminServer

from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.adapters.injectors import (
    CONNECTION_HOLD_PATH,
    PROVIDER_FAULT_PATH,
    AdminFaultInjector,
    InvalidPayloadInjector,
    LowQuotaWorkspaceInjector,
    MechanismUnavailableError,
    build_injectors,
    check_mechanisms,
    uses_low_quota_workspace,
)
from aiops_experiments.runner.application.experiment import InjectionError
from aiops_experiments.runner.domain.scenario import Injection


def _with_client(server: FaultAdminServer, action):
    async def run():
        async with httpx.AsyncClient(base_url=server.url) as client:
            return await action(client)

    return asyncio.run(run())


def test_apply_puts_fields_with_ttl_and_remove_deletes(fault_admin: FaultAdminServer) -> None:
    async def action(client: httpx.AsyncClient) -> None:
        injector = AdminFaultInjector(client, PROVIDER_FAULT_PATH, {"latency_ms": 15000}, "provider.latency")
        await injector.apply(ttl_seconds=95)
        assert (await injector.verify_active())["latency_ms"] == 15000
        await injector.remove()
        assert (await injector.verify_removed())["active"] is False

    _with_client(fault_admin, action)

    assert fault_admin.requests[0] == ("PUT", {"latency_ms": 15000, "ttl_seconds": 95})
    assert fault_admin.methods() == ["PUT", "GET", "DELETE", "GET"]
    assert not fault_admin.active()


def test_verify_removed_raises_when_fault_stays_active(fault_admin: FaultAdminServer) -> None:
    fault_admin.ignore_delete = True

    async def action(client: httpx.AsyncClient) -> None:
        injector = AdminFaultInjector(
            client, PROVIDER_FAULT_PATH, {"error_rate": 0.5}, "provider.error-rate", 2, 0.01
        )
        await injector.apply(ttl_seconds=60)
        await injector.remove()
        with pytest.raises(InjectionError):
            await injector.verify_removed()

    _with_client(fault_admin, action)


def test_apply_raises_when_admin_api_rejects(fault_admin: FaultAdminServer) -> None:
    fault_admin.fail_put = True

    async def action(client: httpx.AsyncClient) -> None:
        with pytest.raises(InjectionError):
            await AdminFaultInjector(
                client, PROVIDER_FAULT_PATH, {"latency_ms": 1}, "provider.latency"
            ).apply(10)

    _with_client(fault_admin, action)


def test_build_injectors_merges_provider_mechanisms_into_one_put(fault_admin: FaultAdminServer) -> None:
    injections = [
        Injection("provider.latency", {"latency_ms": 3000}),
        Injection("provider.error-rate", {"error_rate": 0.25}),
    ]

    async def action(client: httpx.AsyncClient) -> None:
        injectors = build_injectors(injections, MessageMix(1), provider_admin=client, usage_admin=client)
        assert len(injectors) == 1
        await injectors[0].apply(40)

    _with_client(fault_admin, action)

    assert fault_admin.requests == [("PUT", {"latency_ms": 3000, "error_rate": 0.25, "ttl_seconds": 40})]


def test_check_mechanisms_refuses_unavailable_mechanism_with_reason() -> None:
    with pytest.raises(MechanismUnavailableError, match="config.parameter not available.*Phase 0"):
        check_mechanisms([Injection("config.parameter", {"name": "x"})])


def test_connection_hold_injector_puts_connections_with_ttl_and_deletes(
    connection_hold_admin: FaultAdminServer,
) -> None:
    async def action(client: httpx.AsyncClient) -> None:
        (injector,) = build_injectors(
            [Injection("db.connection-hold", {"connections": 10})],
            MessageMix(1),
            provider_admin=client,
            usage_admin=client,
        )
        assert injector.mechanism == "db.connection-hold"
        await injector.apply(ttl_seconds=121)
        assert (await injector.verify_active())["connections"] == 10
        await injector.remove()
        assert (await injector.verify_removed())["active"] is False

    _with_client(connection_hold_admin, action)

    assert connection_hold_admin.requests[0] == ("PUT", {"connections": 10, "ttl_seconds": 121})
    assert connection_hold_admin.methods() == ["PUT", "GET", "DELETE", "GET"]
    assert set(connection_hold_admin.paths) == {CONNECTION_HOLD_PATH}
    assert not connection_hold_admin.active()


def test_build_injectors_routes_connection_hold_to_usage_service(
    fault_admin: FaultAdminServer, connection_hold_admin: FaultAdminServer
) -> None:
    injections = [
        Injection("provider.latency", {"latency_ms": 3000}),
        Injection("db.connection-hold", {"connections": 4}),
    ]

    async def action() -> None:
        async with (
            httpx.AsyncClient(base_url=fault_admin.url) as provider,
            httpx.AsyncClient(base_url=connection_hold_admin.url) as usage,
        ):
            for injector in build_injectors(
                injections, MessageMix(1), provider_admin=provider, usage_admin=usage
            ):
                await injector.apply(40)

    asyncio.run(action())

    assert fault_admin.requests == [("PUT", {"latency_ms": 3000, "ttl_seconds": 40})]
    assert fault_admin.paths == [PROVIDER_FAULT_PATH]
    assert connection_hold_admin.requests == [("PUT", {"connections": 4, "ttl_seconds": 40})]
    assert connection_hold_admin.paths == [CONNECTION_HOLD_PATH]


def test_connection_hold_verify_active_raises_when_connection_count_differs(
    connection_hold_admin: FaultAdminServer,
) -> None:
    async def action(client: httpx.AsyncClient) -> None:
        injector = AdminFaultInjector(client, CONNECTION_HOLD_PATH, {"connections": 10}, "db.connection-hold")
        await client.put(CONNECTION_HOLD_PATH, json={"connections": 3, "ttl_seconds": 30})
        with pytest.raises(InjectionError):
            await injector.verify_active()

    _with_client(connection_hold_admin, action)


def test_connection_hold_verify_removed_raises_when_hold_stays_active(
    connection_hold_admin: FaultAdminServer,
) -> None:
    connection_hold_admin.ignore_delete = True

    async def action(client: httpx.AsyncClient) -> None:
        injector = AdminFaultInjector(
            client, CONNECTION_HOLD_PATH, {"connections": 2}, "db.connection-hold", 2, 0.01
        )
        await injector.apply(ttl_seconds=60)
        await injector.remove()
        with pytest.raises(InjectionError):
            await injector.verify_removed()

    _with_client(connection_hold_admin, action)


@pytest.mark.parametrize(
    "injection",
    [
        Injection("provider.cpu-burn", {"x": 1}),
        Injection("provider.latency", {}),
        Injection("provider.latency", {"latency_ms": 1, "error_rate": 0.1}),
        Injection("db.connection-hold", {}),
        Injection("db.connection-hold", {"connections": 0}),
        Injection("db.connection-hold", {"connections": 2.5}),
        Injection("db.connection-hold", {"connections": True}),
        Injection("db.connection-hold", {"connections": 1, "ttl_seconds": 10}),
    ],
)
def test_check_mechanisms_refuses_unknown_mechanism_or_params(injection: Injection) -> None:
    with pytest.raises(MechanismUnavailableError):
        check_mechanisms([injection])


def test_check_mechanisms_refuses_two_connection_hold_injections() -> None:
    hold = Injection("db.connection-hold", {"connections": 1})

    with pytest.raises(MechanismUnavailableError, match="one injection"):
        check_mechanisms([hold, hold])


def test_invalid_payload_injector_restores_baseline_ratio_on_remove() -> None:
    mix = MessageMix(1, invalid_ratio=0.1)
    injector = InvalidPayloadInjector(mix, 0.5)

    async def scenario() -> None:
        await injector.apply(30)
        assert mix.invalid_ratio == 0.5
        await injector.verify_active()
        await injector.remove()
        await injector.verify_removed()

    asyncio.run(scenario())

    assert mix.invalid_ratio == 0.1


def test_low_quota_workspace_injector_restores_baseline_ratio_on_remove() -> None:
    mix = MessageMix(1, low_quota_ratio=0.0)
    injector = LowQuotaWorkspaceInjector(mix, 0.5)

    async def scenario() -> None:
        await injector.apply(30)
        assert mix.low_quota_ratio == 0.5
        await injector.verify_active()
        await injector.remove()
        await injector.verify_removed()

    asyncio.run(scenario())

    assert mix.low_quota_ratio == 0.0


def test_low_quota_workspace_injector_fails_when_ratio_sum_exceeds_one() -> None:
    injector = LowQuotaWorkspaceInjector(MessageMix(1, invalid_ratio=0.8), 0.5)

    with pytest.raises(InjectionError):
        asyncio.run(injector.apply(30))


def test_build_injectors_creates_low_quota_injector_without_admin_calls() -> None:
    injection = Injection("request.low-quota-workspace", {"ratio": 0.4})

    async def build() -> list:
        async with httpx.AsyncClient() as provider, httpx.AsyncClient() as usage:
            return build_injectors([injection], MessageMix(1), provider_admin=provider, usage_admin=usage)

    (injector,) = asyncio.run(build())

    assert isinstance(injector, LowQuotaWorkspaceInjector)
    assert uses_low_quota_workspace([injection])
    assert not uses_low_quota_workspace([Injection("request.invalid-payload", {"ratio": 0.4})])


@pytest.mark.parametrize("mechanism", ["request.invalid-payload", "request.low-quota-workspace"])
@pytest.mark.parametrize("ratio", [-0.1, 1.5])
def test_check_mechanisms_refuses_ratio_out_of_range(mechanism: str, ratio: float) -> None:
    with pytest.raises(MechanismUnavailableError, match="ratio"):
        check_mechanisms([Injection(mechanism, {"ratio": ratio})])
