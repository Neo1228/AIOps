"""온톨로지 검증 CLI (구성 루트): `python -m incident_intelligence.ontology [--repo-root 경로]`.

스키마 불변식 + 구조 규칙 + 저장소 실제 데이터(compose·초기화 스크립트·문서·감지 신호·runbook) 정합을 검사.
위반이 있으면 목록을 출력하고 종료 코드 1.
"""

import argparse
import sys
from pathlib import Path

from incident_intelligence.ontology.adapters.repository_files import REPOSITORY_ROOT, read_repository_facts
from incident_intelligence.ontology.application.check_consistency import consistency_findings
from incident_intelligence.ontology.domain.model import InvalidOntology
from incident_intelligence.ontology.domain.standard import standard_ontology
from incident_intelligence.remediation.adapters.runbook_catalog import load_catalog, runbook_claims


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=REPOSITORY_ROOT)
    args = parser.parse_args(argv)
    try:
        ontology = standard_ontology()
    except InvalidOntology as error:
        print(error, file=sys.stderr)
        return 1
    claims = [
        claim
        for path in sorted((args.repo_root / "intelligence" / "runbooks").glob("*.toml"))
        for claim in runbook_claims(load_catalog(path))
    ]
    findings = consistency_findings(ontology, read_repository_facts(args.repo_root), claims)
    for finding in findings:
        print(f"- {finding}", file=sys.stderr)
    print(
        f"classes={len(ontology.classes)} relations={len(ontology.relation_types)} "
        f"individuals={len(ontology.individuals)} runbooks={len(claims)} findings={len(findings)}"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
