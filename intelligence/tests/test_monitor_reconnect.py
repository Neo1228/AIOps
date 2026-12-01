"""DB 단절 재연결 (`monitor watch`·`work`) — 재시도·포기·종료 신호."""

import psycopg

from incident_intelligence.monitor_cli import _reconnect


class FakeConnection:
    closed = False

    def close(self) -> None:
        self.closed = True


def test_reconnect_retries_until_success():
    connection, calls = FakeConnection(), []
    good = object()

    def factory():
        calls.append(1)
        if len(calls) < 3:
            raise psycopg.OperationalError("down")
        return good

    assert _reconnect(connection, [], attempts=(0.0, 0.0, 0.0), factory=factory) is good
    assert len(calls) == 3 and connection.closed


def test_reconnect_gives_up_after_attempts():
    calls = []

    def factory():
        calls.append(1)
        raise psycopg.OperationalError("down")

    assert _reconnect(FakeConnection(), [], attempts=(0.0, 0.0), factory=factory) is None
    assert len(calls) == 2


def test_reconnect_does_not_start_after_stop_signal():
    calls = []

    def factory():  # pragma: no cover - 호출되면 실패
        calls.append(1)
        return object()

    assert _reconnect(FakeConnection(), [15], attempts=(0.0,), factory=factory) is None
    assert calls == []
