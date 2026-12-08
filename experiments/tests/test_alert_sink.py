import importlib.util
import json
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).parents[2] / "infra" / "alert-sink" / "alert_sink.py"
spec = importlib.util.spec_from_file_location("alert_sink", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_post_alert_persists_and_reads() -> None:
    module.ALERTS.clear()
    with tempfile.TemporaryDirectory() as directory:
        module.Handler.data_path = Path(directory) / "alerts.jsonl"
        server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            payload = {
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "X", "severity": "warning"},
                        "annotations": {"summary": "s"},
                    }
                ]
            }
            request = urllib.request.Request(
                base + "/alerts",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                assert response.status == 202
            with urllib.request.urlopen(base + "/alerts?limit=5", timeout=2) as response:
                body = json.loads(response.read())
            assert body["count"] == 1
            assert body["alerts"][0]["labels"]["alertname"] == "X"
            assert (Path(directory) / "alerts.jsonl").read_text().count("\n") == 1
        finally:
            server.shutdown()
        module.Handler.data_path = None


def test_invalid_json_returns_400() -> None:
    module.ALERTS.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/alerts",
            data=b"{",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(request, timeout=2)
        except urllib.error.HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError("invalid JSON must fail")
    finally:
        server.shutdown()


def test_health_endpoint() -> None:
    module.ALERTS.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{server.server_address[1]}/healthz", timeout=2
        ) as response:
            assert response.status == 200
    finally:
        server.shutdown()
