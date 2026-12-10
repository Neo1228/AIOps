"""온톨로지 검증 CLI: 정합하면 종료 코드 0과 집계 한 줄, 어긋나면 1 (ADR-0078)."""

import shutil
from pathlib import Path

from incident_intelligence.ontology.__main__ import main
from incident_intelligence.ontology.adapters.repository_files import (
    COMPOSE,
    INIT_SCRIPT,
    REPOSITORY_ROOT,
    TARGET_DOC,
)


def test_main_returns_zero_and_prints_counts_when_repository_is_consistent(capsys):
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "findings=0" in output
    assert "runbooks=5" in output


def test_main_returns_one_and_lists_findings_when_compose_port_changes(tmp_path: Path, capsys):
    for relative in (COMPOSE, INIT_SCRIPT, TARGET_DOC):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPOSITORY_ROOT / relative, target)
    shutil.copytree(REPOSITORY_ROOT / "intelligence" / "runbooks", tmp_path / "intelligence" / "runbooks")
    compose = tmp_path / COMPOSE
    compose.write_text(
        compose.read_text(encoding="utf-8").replace("127.0.0.1:8083:8083", "127.0.0.1:9083:8083")
    )
    assert main(["--repo-root", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "service:usage-service: 온톨로지 포트 8083 ≠ compose 9083" in captured.err
    assert "findings=1" in captured.out
