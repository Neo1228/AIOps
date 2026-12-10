"""TOML 파일에서 온톨로지 읽기. 기본 = 패키지 데이터(`standard_ontology`), 시험·검토용으로 임의 파일 지정 가능."""

import tomllib
from collections.abc import Sequence
from pathlib import Path

from incident_intelligence.ontology.domain.model import Ontology

DATA_DIRECTORY = Path(__file__).resolve().parents[1] / "data"


def read_ontology(paths: Sequence[Path]) -> Ontology:
    documents = []
    for path in paths:
        with path.open("rb") as handle:
            documents.append(tomllib.load(handle))
    return Ontology.from_documents(documents)
