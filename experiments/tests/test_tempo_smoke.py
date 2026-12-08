import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "tempo_smoke.py"
spec = importlib.util.spec_from_file_location("tempo_smoke_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FlakyHandler(BaseHTTPRequestHandler):
    attempts = 0

    def do_GET(self) -> None:  # noqa: N802
        FlakyHandler.attempts += 1
        if FlakyHandler.attempts == 1:
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps({"batches": []}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_retry_waits_for_tempo_ingestion() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FlakyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/api/traces/x"
        result = module._get_with_retry(url, {"Accept": "application/json"}, 1.0)
    finally:
        server.shutdown()

    assert result == {"batches": []}
    assert FlakyHandler.attempts == 2
