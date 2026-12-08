import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "redis_idempotency_smoke.py"
spec = importlib.util.spec_from_file_location("redis_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    calls = 0
    invocation_ids: list[str] = []

    def do_POST(self) -> None:  # noqa: N802
        Handler.calls += 1
        key = self.headers.get("Idempotency-Key", "")
        invocation = Handler.invocation_ids[0] if Handler.invocation_ids else "inv-1"
        Handler.invocation_ids.append(invocation)
        body = json.dumps({"invocation_id": invocation, "output": {"result": "42"}, "key": key}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_smoke_compares_invocation_ids() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        first = module.execute(base_url, "k", 1.0)
        second = module.execute(base_url, "k", 1.0)
    finally:
        server.shutdown()
        server.server_close()

    assert first["invocation_id"] == second["invocation_id"]
    assert Handler.calls == 2
