import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "loki_query.py"
spec = importlib.util.spec_from_file_location("loki_query_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Handler(BaseHTTPRequestHandler):
    paths: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        Handler.paths.append(self.path)
        body = json.dumps(
            {
                "status": "success",
                "data": {
                    "resultType": "streams",
                    "result": [
                        {
                            "stream": {"service": "chat-api"},
                            "values": [["1700000000000000000", '{"message":"hello"}']],
                        }
                    ],
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_queries_loki_and_flattens_entries() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        result = module.query(base_url, '{service="chat-api"}', minutes=5, limit=3)
        items = module.entries(result)
    finally:
        server.shutdown()

    assert items[0]["line"] == '{"message":"hello"}'
    assert items[0]["labels"]["service"] == "chat-api"
    assert "query=..." in Handler.paths[-1] or "query=%7Bservice%3D%22chat-api%22%7D" in Handler.paths[-1]
    assert "limit=3" in Handler.paths[-1]


def test_entries_flattens_multiple_streams() -> None:
    result = {
        "data": {
            "result": [
                {"stream": {"service": "a"}, "values": [["1", "x"], ["2", "y"]]},
                {"stream": {"service": "b"}, "values": [["3", "z"]]},
            ]
        }
    }

    items = module.entries(result)

    assert len(items) == 3
    assert items[0]["labels"]["service"] == "a"
    assert items[2]["line"] == "z"


def test_query_uses_minutes_window_and_limit() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        module.query(base_url, '{service="chat-api"}', minutes=5, limit=3)
    finally:
        server.shutdown()

    path = Handler.paths[-1]
    assert "limit=3" in path
    assert "start=" in path
    assert "end=" in path


def test_entries_handles_empty_result() -> None:
    assert module.entries({"data": {"result": []}}) == []


def test_entries_handles_missing_values() -> None:
    assert module.entries({"data": {"result": [{"stream": {"service": "x"}}]}}) == []


def test_query_raises_on_http_error() -> None:
    class ErrorHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), ErrorHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            module.query(base_url, '{service="x"}')
        except Exception as error:  # noqa: BLE001 - HTTPError 계열
            assert "500" in str(error)
        else:
            raise AssertionError("HTTP 500 must raise")
    finally:
        server.shutdown()
