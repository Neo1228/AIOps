"""온톨로지 적재·질의·근거 등급 호출 비용 측정 (EXP-0104). 표준 출력에 JSON 한 줄.

사용 (저장소 루트): uv run --project intelligence python docs/evidence/2026-12-11/ontology/microbench.py
"""

import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "intelligence" / "src"))

import tomllib  # noqa: E402

from incident_intelligence.monitoring.domain.fault_correlation import (  # noqa: E402
    AlertRef,
    evidence_class,
    parse_root_cause,
)
from incident_intelligence.ontology.adapters.toml_ontology import DATA_DIRECTORY  # noqa: E402
from incident_intelligence.ontology.domain.model import Ontology  # noqa: E402
from incident_intelligence.ontology.domain.standard import DATA_FILES  # noqa: E402
from incident_intelligence.ontology.domain.topology import request_path, upstream_services  # noqa: E402

REPEAT = 200
CALLS = 200_000


def timed(function, repeat):  # type: ignore[no-untyped-def]
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        function()
        samples.append(time.perf_counter() - start)
    return samples


def reference(signal: str, root_cause: str | None) -> int:
    parsed = parse_root_cause(root_cause)
    if parsed is None:
        return -1
    if signal in {"POOL_PENDING", "POOL_TIMEOUT"}:
        return 2
    return 0 if parsed[2] == "latency" else 1


def per_call_ns(function) -> float:  # type: ignore[no-untyped-def]
    start = time.perf_counter()
    for _ in range(CALLS):
        function()
    return (time.perf_counter() - start) / CALLS * 1e9


documents = [tomllib.loads((DATA_DIRECTORY / name).read_text(encoding="utf-8")) for name in DATA_FILES]
load = timed(lambda: Ontology.from_documents(documents), REPEAT)
ontology = Ontology.from_documents(documents)
alert = AlertRef(
    "TIMEOUT:usage-service@1",
    "TIMEOUT",
    "usage-service",
    datetime(2026, 12, 11, tzinfo=UTC),
    1.0,
    "usage-service POST /v1/quota-reservations timeout",
)
result = {
    "data_bytes": sum((DATA_DIRECTORY / name).stat().st_size for name in DATA_FILES),
    "classes": len(ontology.classes),
    "relation_types": len(ontology.relation_types),
    "individuals": len(ontology.individuals),
    "parse_and_validate_ms_median": round(statistics.median(load) * 1000, 3),
    "parse_and_validate_ms_p95": round(sorted(load)[int(REPEAT * 0.95)] * 1000, 3),
    "request_path_us_median": round(
        statistics.median(timed(lambda: request_path(ontology, "llm-provider"), 2000)) * 1e6, 2
    ),
    "upstream_services_us_median": round(
        statistics.median(timed(lambda: upstream_services(ontology, "usage-service"), 2000)) * 1e6, 2
    ),
    "evidence_class_ns_per_call_ontology": round(per_call_ns(lambda: evidence_class(alert)), 1),
    "evidence_class_ns_per_call_reference_including_alertref_access": round(
        per_call_ns(lambda: reference(alert.signal, alert.root_cause)), 1
    ),
    "calls_per_measure": CALLS,
}
print(json.dumps(result, ensure_ascii=False))
