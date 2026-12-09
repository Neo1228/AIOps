import importlib.util
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TOOL = Path(__file__).parents[1] / "tools" / "infra_evidence.py"
spec = importlib.util.spec_from_file_location("infra_evidence_tool", TOOL)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_dashboard_url_uses_fixed_range_and_kiosk() -> None:
    url = module.dashboard_url("http://grafana:3000", "aiops-target", 100, 200)
    parsed = urlparse(url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    assert parsed.path == "/d/aiops-target"
    assert query["from"] == ["100"]
    assert query["to"] == ["200"]
    assert query["kiosk"] == [""]


def test_trace_url_contains_tempo_datasource_and_trace_id() -> None:
    url = module.trace_url("http://grafana:3000", "abc123", 100, 200)
    parsed = urlparse(url)
    assert parsed.path == "/explore"
    left = parse_qs(parsed.query)["left"][0]
    assert '"uid":"tempo"' in left
    assert '"query":"abc123"' in left
    assert '"from":"100"' in left
    assert '"to":"200"' in left


def test_dashboard_url_sets_interval() -> None:
    url = module.dashboard_url("http://grafana:3000", "aiops-target", 100, 200, "5m")
    query = parse_qs(urlparse(url).query, keep_blank_values=True)
    assert query["interval"] == ["5m"]
