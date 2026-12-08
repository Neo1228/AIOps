import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "loki_smoke.py"
spec = importlib.util.spec_from_file_location("loki_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/ready":
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/loki/api/v1/labels"):
            body = json.dumps({"data": ["service", "container"]}).encode()
        else:
            body = json.dumps({"data": {"result": [{"stream": {"service": "x"}, "values": []}]}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_ready_labels_and_query() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        ready = module._status(base_url + "/ready", 1.0)
        labels = module._json(base_url + "/loki/api/v1/labels", 1.0)
    finally:
        server.shutdown()

    assert ready == 200
    assert labels["data"] == ["service", "container"]
