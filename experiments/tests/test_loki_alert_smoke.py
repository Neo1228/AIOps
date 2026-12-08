import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "loki_alert_smoke.py"
spec = importlib.util.spec_from_file_location("loki_alert_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps(
            {
                "alerts": [
                    {
                        "labels": {
                            "alertname": "ChatApiOutcomeUnknown",
                            "source": "loki",
                            "job": "loki-alert-smoke-test",
                        }
                    }
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_push_and_wait_for_alert() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        status = module._post(base + "/loki/api/v1/push", {"streams": []}, 1.0)
        args = type(
            "Args",
            (),
            {
                "sink_url": base,
                "timeout": 1.0,
                "alertname": "ChatApiOutcomeUnknown",
            },
        )()
        record, elapsed = module._wait_for_alert(args, "loki-alert-smoke-test", 2.0)
    finally:
        server.shutdown()
        server.server_close()

    assert status == 204
    assert record is not None
    assert record["labels"]["source"] == "loki"
    assert elapsed >= 0
