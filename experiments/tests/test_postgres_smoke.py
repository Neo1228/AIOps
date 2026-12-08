import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "postgres_smoke.py"
spec = importlib.util.spec_from_file_location("postgres_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/metrics":
            body = b'pg_up 1\npg_stat_database_numbackends{datname="chat"} 10\n'
        else:
            body = json.dumps({"data": {"result": [{"value": [0, "1"]}]}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_metrics_and_prometheus() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        metrics = module._text(base + "/metrics", 1.0)
        value = module._value(metrics, "pg_up")
        up = module._prometheus_up(base, 1.0)
    finally:
        server.shutdown()
        server.server_close()

    assert value == 1
    assert up == 1
    assert metrics.count("pg_") == 2
