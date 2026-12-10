"""온톨로지 경로 기반 구성원 서비스 집합 절제 재생 (EXP-0104, 통합하지 않은 탐색 실험).

`lead_replay.py`는 내보내기에 trace 경로가 없어 모든 Incident 구성원의 경로를 진입 서비스(`chat-api`) 하나로 가정한다.
이 스크립트는 같은 재생에서 그 가정만 바꾼다: 경로 = 온톨로지 `depends_on` 최단 호출 경로(진입 서비스 → 알림 원인 서비스).
나머지(알림·판정·분류·조치 계획 규칙)는 `lead_replay` 그대로. 재생 코드·분석 코드는 수정하지 않음 (monkeypatch는 이 프로세스 한정).

두 팔:
  기본 = 경로 전체 (진입 서비스 포함)
  --exclude-entry = 진입 서비스(`EntryService`)를 경로에서 제외: 모든 경로에 공통인 서비스로는 Incident를 묶지 않음

사용 (저장소 루트): uv run --project intelligence python docs/evidence/2026-12-11/ontology/path_replay.py [--exclude-entry] --out <replay.json>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "experiments" / "tools"))

import lead_replay  # noqa: E402
from incident_intelligence.monitoring.domain.fault_correlation import JudgedAlert, root_service_of  # noqa: E402
from incident_intelligence.ontology.domain.standard import standard_ontology  # noqa: E402
from incident_intelligence.ontology.domain.topology import entry_services, request_path  # noqa: E402

ONTOLOGY = standard_ontology()
EXCLUDE_ENTRY = "--exclude-entry" in sys.argv
ORIGINAL = lead_replay.judged_rows


def ontology_path_rows(trial):  # type: ignore[no-untyped-def]
    rows = []
    for judged_at, row in ORIGINAL(trial):
        if row.incident_id is None:
            rows.append((judged_at, row))
            continue
        service = root_service_of(row.alert.root_cause) or row.alert.service
        path = request_path(ONTOLOGY, service) or (lead_replay.ENTRY_SERVICE,)
        if EXCLUDE_ENTRY:
            path = tuple(name for name in path if name not in entry_services(ONTOLOGY))
        rows.append((judged_at, JudgedAlert(**{**row.__dict__, "path_services": frozenset(path)})))
    return rows


if __name__ == "__main__":
    lead_replay.judged_rows = ontology_path_rows
    label = "ontology-path-exclude-entry" if EXCLUDE_ENTRY else "ontology-path"
    raise SystemExit(
        lead_replay.main(["--label", label, *(arg for arg in sys.argv[1:] if arg != "--exclude-entry")])
    )
