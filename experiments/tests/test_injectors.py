from __future__ import annotations

import asyncio

import httpx
import pytest
from conftest import FaultAdminServer

from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.adapters.injectors import (
    InvalidPayloadInjector,
    LlmProviderFaultInjector,
    MechanismUnavailableError,
    build_injectors,
    check_mechanisms,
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
        injector = LlmProviderFaultInjector(client, {"latency_ms": 15000}, "provider.latency")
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
        injector = LlmProviderFaultInjector(client, {"error_rate": 0.5}, "provider.error-rate", 2, 0.01)
        await injector.apply(ttl_seconds=60)
        await injector.remove()
        with pytest.raises(InjectionError):
            await injector.verify_removed()

    _with_client(fault_admin, action)


def test_apply_raises_when_admin_api_rejects(fault_admin: FaultAdminServer) -> None:
    fault_admin.fail_put = True

    async def action(client: httpx.AsyncClient) -> None:
        with pytest.raises(InjectionError):
            await LlmProviderFaultInjector(client, {"latency_ms": 1}, "provider.latency").apply(10)

    _with_client(fault_admin, action)


def test_build_injectors_merges_provider_mechanisms_into_one_put(fault_admin: FaultAdminServer) -> None:
    injections = [
        Injection("provider.latency", {"latency_ms": 3000}),
        Injection("provider.error-rate", {"error_rate": 0.25}),
    ]

    async def action(client: httpx.AsyncClient) -> None:
        injectors = build_injectors(injections, client, MessageMix(1))
        assert len(injectors) == 1
        await injectors[0].apply(40)

    _with_client(fault_admin, action)

    assert fault_admin.requests == [("PUT", {"latency_ms": 3000, "error_rate": 0.25, "ttl_seconds": 40})]


def test_check_mechanisms_refuses_unavailable_mechanism_with_reason() -> None:
    with pytest.raises(MechanismUnavailableError, match="db.connection-hold not available.*P0-15"):
        check_mechanisms([Injection("db.connection-hold")])


@pytest.mark.parametrize(
    "injection",
    [
        Injection("provider.cpu-burn", {"x": 1}),
        Injection("provider.latency", {}),
        Injection("provider.latency", {"latency_ms": 1, "error_rate": 0.1}),
    ],
)
def test_check_mechanisms_refuses_unknown_mechanism_or_params(injection: Injection) -> None:
    with pytest.raises(MechanismUnavailableError):
        check_mechanisms([injection])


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
