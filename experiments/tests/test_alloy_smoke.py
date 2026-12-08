import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "alloy_smoke.py"
spec = importlib.util.spec_from_file_location("alloy_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    posts = 0

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/-/ready":
            self._send(b"")
            return
        body = json.dumps(
            {
                "data": {
                    "result": [
                        {
                            "stream": {"service": "tool-runtime"},
                            "values": [["1", "line"]],
                        }
                    ]
                }
            }
        ).encode()
        self._send(body)

    def do_POST(self) -> None:  # noqa: N802
        Handler.posts += 1
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self._send(b"{}")

    def _send(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_execute_and_wait_for_log() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        module._execute(base, "run-1", 1.0)
        entry, elapsed = module._wait_for_log(base, "run-1", 2.0, 1.0)
    finally:
        server.shutdown()
        server.server_close()

    assert Handler.posts == 1
    assert entry is not None
    assert entry["stream"]["service"] == "tool-runtime"
    assert elapsed >= 0
