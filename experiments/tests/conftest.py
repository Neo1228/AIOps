from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

PROVIDER_DEFAULTS = {"latency_ms": 0, "error_rate": 0.0, "drop_response_rate": 0.0}
CONNECTION_HOLD_DEFAULTS = {"connections": 0, "max_connections": 10}


class FaultAdminServer:
    """장애 주입 관리 API 테스트 대역(로컬 HTTP 서버). 요청·경로 기록, TTL 만료 반영.

    기본값: llm-provider `/admin/faults` 형식. `defaults`로 usage-service `/admin/faults/db-connection-hold` 형식 지정.
    """

    def __init__(self, defaults: dict[str, Any] | None = None) -> None:
        self.defaults = dict(PROVIDER_DEFAULTS if defaults is None else defaults)
        self.requests: list[tuple[str, dict[str, Any] | None]] = []
        self.paths: list[str] = []
        self.fault: dict[str, Any] | None = None
        self.expires_at = 0.0
        self.ignore_delete = False
        self.failing_deletes = 0  # 앞선 DELETE N회 500 응답 (해제 요청 일시 실패 재현)
        self.fail_put = False
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def methods(self) -> list[str]:
        return [method for method, _ in self.requests]

    def active(self) -> bool:
        with self._lock:
            if self.fault is not None and time.monotonic() >= self.expires_at:
                self.fault = None
            return self.fault is not None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _state(self) -> dict[str, Any]:
        if not self.active():
            return {"active": False, **self.defaults}
        return {"active": True, **self.fault, "remaining_seconds": self.expires_at - time.monotonic()}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        admin = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return None

            def _reply(self, status: int, body: dict[str, Any] | None = None) -> None:
                payload = json.dumps(body).encode() if body is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                admin.paths.append(self.path)
                admin.requests.append(("GET", None))
                self._reply(200, admin._state())

            def do_PUT(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                admin.paths.append(self.path)
                admin.requests.append(("PUT", body))
                if admin.fail_put:
                    self._reply(500, {"detail": "boom"})
                    return
                fault = dict(admin.defaults)
                fault.update({k: v for k, v in body.items() if k != "ttl_seconds"})
                with admin._lock:
                    admin.fault = fault
                    admin.expires_at = time.monotonic() + body["ttl_seconds"]
                self._reply(200, admin._state())

            def do_DELETE(self) -> None:
                admin.paths.append(self.path)
                admin.requests.append(("DELETE", None))
                if admin.failing_deletes > 0:
                    admin.failing_deletes -= 1
                    self._reply(500, {"error": "busy"})
                    return
                if not admin.ignore_delete:
                    with admin._lock:
                        admin.fault = None
                self._reply(204)

        return Handler


@pytest.fixture
def fault_admin() -> Iterator[FaultAdminServer]:
    server = FaultAdminServer()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def connection_hold_admin() -> Iterator[FaultAdminServer]:
    server = FaultAdminServer(CONNECTION_HOLD_DEFAULTS)
    server.start()
    yield server
    server.stop()
