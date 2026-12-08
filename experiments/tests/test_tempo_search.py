import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "tempo_search.py"
spec = importlib.util.spec_from_file_location("tempo_search_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        assert self.path.startswith("/api/search?")
        body = json.dumps({"traces": [{"traceID": "abc123", "rootServiceName": "chat-api"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_searches_tempo_with_service_filter() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        result = module.search(base_url, "chat-api", 1, 2, 5)
    finally:
        server.shutdown()

    assert result["traces"][0]["traceID"] == "abc123"


class CapturingHandler(BaseHTTPRequestHandler):
    paths: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        CapturingHandler.paths.append(self.path)
        body = b'{"traces": []}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_search_encodes_service_time_and_limit() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), CapturingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        module.search(base_url, "chat api", 10, 20, 5)
    finally:
        server.shutdown()

    path = CapturingHandler.paths[-1]
    assert "tags=service.name%3Dchat+api" in path
    assert "start=10" in path
    assert "end=20" in path
    assert "limit=5" in path
