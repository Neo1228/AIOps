import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[1] / "tools" / "tempo_trace.py"
spec = importlib.util.spec_from_file_location("tempo_trace_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
fetch_trace = module.fetch_trace
summarize = module.summarize


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/api/traces/abc123":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(
            {
                "batches": [
                    {
                        "resource": {
                            "attributes": [{"key": "service.name", "value": {"stringValue": "chat-api"}}]
                        },
                        "scopeSpans": [{"spans": [{"spanId": "1"}, {"spanId": "2"}]}],
                    }
                ],
                "traceID": "abc123",
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_empty_trace_id_is_rejected() -> None:
    try:
        fetch_trace("  ", "http://127.0.0.1:1")
    except ValueError as error:
        assert "trace_id" in str(error)
    else:
        raise AssertionError("empty trace id must raise")


def test_fetch_and_summarize_tempo_trace() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        trace = fetch_trace("abc123", base_url)
        summary = summarize(trace, "abc123")
    finally:
        server.shutdown()

    assert summary["trace_id"] == "abc123"
    assert summary["spans"] == 2
    assert summary["services"] == ["chat-api"]
